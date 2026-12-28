"""Deterministic small-account compounding for frozen XAUUSD trade ledgers.

This module is intentionally independent of broker clients. It consumes normalized
per-lot trade/leg records and applies explicit lot, margin, cost, and depletion
rules. It does not generate entries or exits.
"""
from __future__ import annotations

import calendar
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_FLOOR
from typing import Any, Iterable

STARTING_BALANCE_USD = 50.0
CONTRACT_SIZE_OZ_PER_LOT = Decimal("100")


@dataclass(frozen=True)
class BrokerSpec:
    name: str
    contract_size: Decimal = CONTRACT_SIZE_OZ_PER_LOT
    volume_min: Decimal = Decimal("0.01")
    volume_max: Decimal = Decimal("10")
    volume_step: Decimal = Decimal("0.01")
    leverage: Decimal | None = None
    margin_call_ratio: Decimal | None = None
    stop_out_ratio: Decimal | None = None

    def __post_init__(self) -> None:
        if self.contract_size <= 0 or self.volume_min <= 0 or self.volume_step <= 0:
            raise ValueError("contract size, minimum lot, and lot step must be positive")
        if self.volume_max < self.volume_min:
            raise ValueError("volume_max cannot be below volume_min")
        if self.leverage is not None and self.leverage <= 0:
            raise ValueError("leverage must be positive when supplied")


@dataclass(frozen=True)
class TradeLeg:
    exit_ts: str
    original_lots: float
    gross_usd: float
    cost_usd: float
    net_usd: float


@dataclass(frozen=True)
class FrozenTrade:
    experiment: str
    variant: str
    label: str
    entry_ts: str
    exit_ts: str
    entry_px: float
    side: str
    stop_distance_price: float
    risk_per_lot: float
    cohort: str
    legs: tuple[TradeLeg, ...]
    original_net_per_lot: float
    exit_reason: str = ""
    entry_date: str = ""


@dataclass(frozen=True)
class AccountScenario:
    risk_mode: str
    risk_value: float
    cost_multiplier: float = 1.0
    winner_removal: int = 0
    broker_name: str = "stored_snapshot"

    def __post_init__(self) -> None:
        if self.risk_mode not in {"percent", "fixed"}:
            raise ValueError("risk_mode must be percent or fixed")
        if self.risk_value <= 0 or self.cost_multiplier <= 0 or self.winner_removal < 0:
            raise ValueError("invalid account scenario")

    @property
    def scenario_id(self) -> str:
        risk = f"{self.risk_value:g}"
        return (f"{self.risk_mode}|risk={risk}|cost={self.cost_multiplier:g}|"
                f"remove={self.winner_removal}|broker={self.broker_name}")


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _floor_lots(value: Any, step: Decimal) -> Decimal:
    value = _decimal(value)
    if not math.isfinite(float(value)) or value <= 0:
        return Decimal("0")
    return (value / step).to_integral_value(rounding=ROUND_FLOOR) * step


def _number(value: Any, digits: int = 10) -> float | None:
    if value is None:
        return None
    value = float(value)
    if not math.isfinite(value):
        return None
    return round(value, digits)


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _month_end(month: str) -> datetime:
    year, mon = (int(part) for part in month.split("-"))
    day = calendar.monthrange(year, mon)[1]
    return datetime(year, mon, day, 23, 59, 59, tzinfo=timezone.utc)


def _months_between(start: str, end: str) -> list[str]:
    first = _timestamp(start)
    last = _timestamp(end)
    months = []
    year, mon = first.year, first.month
    while (year, mon) <= (last.year, last.month):
        months.append(f"{year:04d}-{mon:02d}")
        mon += 1
        if mon == 13:
            year, mon = year + 1, 1
    return months


def plan_position(trade: FrozenTrade, equity: float, scenario: AccountScenario,
                  spec: BrokerSpec) -> dict[str, Any]:
    """Calculate a risk-sized position without rounding above the risk budget."""
    requested = equity * scenario.risk_value if scenario.risk_mode == "percent" else scenario.risk_value
    base = {
        "requested_risk_usd": _number(requested),
        "risk_exceeds_equity": bool(scenario.risk_mode == "fixed" and requested > equity),
        "calculated_lot_size": None,
        "rounded_lot_size": 0.0,
        "actual_executable_lot_size": 0.0,
        "actual_risk_usd": 0.0,
        "margin_required_usd": None,
        "executable": False,
        "reason": "",
        "margin_failure": False,
        "margin_call": False,
    }
    if equity <= 0:
        return {**base, "reason": "account_depleted", "margin_failure": True}
    if not math.isfinite(requested) or requested <= 0 or trade.risk_per_lot <= 0:
        return {**base, "reason": "invalid_risk_or_stop"}
    raw = requested / trade.risk_per_lot
    base["calculated_lot_size"] = _number(raw)
    step = spec.volume_step
    raw_floor = _floor_lots(raw, step)
    if raw_floor < spec.volume_min:
        return {**base, "reason": "below_minimum_lot"}
    volume_cap = _floor_lots(spec.volume_max, step)
    margin_cap = None
    margin_per_lot = None
    if spec.leverage is not None:
        margin_per_lot = spec.contract_size * _decimal(trade.entry_px) / spec.leverage
        margin_cap = _floor_lots(_decimal(equity) / margin_per_lot, step)
        if margin_cap < spec.volume_min:
            return {**base, "reason": "margin_failure", "margin_failure": True}
    actual = min(raw_floor, volume_cap)
    if margin_cap is not None:
        actual = min(actual, margin_cap)
    if actual < spec.volume_min:
        return {**base, "reason": "below_minimum_lot"}
    margin_required = actual * margin_per_lot if margin_per_lot is not None else None
    if (spec.margin_call_ratio is not None and margin_required is not None
            and _decimal(equity) < margin_required * spec.margin_call_ratio):
        return {**base, "reason": "margin_call", "margin_call": True,
                "margin_required_usd": _number(margin_required)}
    base.update({
        "rounded_lot_size": _number(actual),
        "actual_executable_lot_size": _number(actual),
        "actual_risk_usd": _number(actual * _decimal(trade.risk_per_lot)),
        "margin_required_usd": _number(margin_required),
        "executable": True,
    })
    return base


def allocate_legs(trade: FrozenTrade, total_lots: Decimal, spec: BrokerSpec) -> tuple[list[tuple[TradeLeg, Decimal]], str]:
    """Floor target legs and carry their residual to the final exit leg."""
    legs = sorted(trade.legs, key=lambda leg: _timestamp(leg.exit_ts))
    if not legs:
        return [], "no_exit_legs"
    if len(legs) == 1:
        if total_lots < spec.volume_min:
            return [], "below_minimum_lot"
        return [(legs[0], total_lots)], "full_position"
    actuals: list[Decimal] = []
    remaining = total_lots
    for index, leg in enumerate(legs):
        if index == len(legs) - 1:
            actual = remaining
        else:
            fraction = _decimal(leg.original_lots) / _decimal(trade_initial_lots(trade))
            desired = total_lots * fraction
            actual = _floor_lots(desired, spec.volume_step)
            if actual < spec.volume_min:
                return [], "partial_target_below_minimum_lot"
            actual = min(actual, remaining)
        if actual < spec.volume_min:
            return [], "final_leg_below_minimum_lot"
        actuals.append(actual)
        remaining -= actual
    if remaining != 0:
        return [], "partial_leg_volume_residual"
    return list(zip(legs, actuals)), "partial_floor_residual_to_final"


def trade_initial_lots(trade: FrozenTrade) -> float:
    # Normalized source legs are expressed per initial 1.00 lot. Keeping this
    # helper explicit prevents accidental use of a leg fraction as a lot size.
    return sum(leg.original_lots for leg in trade.legs) or 1.0


def _new_row(trade: FrozenTrade, scenario: AccountScenario, index: int,
             balance: float, peak: float) -> dict[str, Any]:
    return {
        "scenario_id": scenario.scenario_id,
        "experiment": trade.experiment,
        "variant": trade.variant,
        "label": trade.label,
        "source_index": index,
        "entry_ts": trade.entry_ts,
        "exit_ts": trade.exit_ts,
        "entry_month": trade.entry_ts[:7],
        "cohort": trade.cohort,
        "side": trade.side,
        "exit_reason": trade.exit_reason,
        "risk_mode": scenario.risk_mode,
        "risk_percentage": scenario.risk_value if scenario.risk_mode == "percent" else None,
        "fixed_risk_usd": scenario.risk_value if scenario.risk_mode == "fixed" else None,
        "cost_multiplier": scenario.cost_multiplier,
        "winner_removal": scenario.winner_removal,
        "broker_scenario": scenario.broker_name,
        "starting_balance": _number(balance),
        "ending_balance": _number(balance),
        "requested_risk_usd": None,
        "actual_risk_usd": 0.0,
        "original_stop_distance": _number(trade.stop_distance_price),
        "calculated_lot_size": None,
        "rounded_lot_size": 0.0,
        "actual_executable_lot_size": 0.0,
        "gross_profit_or_loss": 0.0,
        "transaction_costs": 0.0,
        "net_profit_or_loss": 0.0,
        "account_net_profit_or_loss": 0.0,
        "percentage_account_change": 0.0 if balance > 0 else None,
        "uncapped_ending_balance": _number(balance),
        "executable": False,
        "untradeable": False,
        "removed_winner": False,
        "skipped_after_halt": False,
        "trade_completed": False,
        "margin_failure": False,
        "margin_call": False,
        "stop_out": False,
        "blow_up": False,
        "skip_reason": "",
        "allocation_note": "",
        "margin_required_usd": None,
        "risk_exceeds_equity": False,
        "peak_balance": _number(peak),
        "drawdown_usd": _number(max(0.0, peak - balance)),
        "drawdown_pct": _number(100.0 * max(0.0, peak - balance) / peak) if peak > 0 else None,
    }


def _update_row(row: dict[str, Any], plan: dict[str, Any]) -> None:
    for key in ("requested_risk_usd", "calculated_lot_size", "rounded_lot_size",
                "actual_executable_lot_size", "actual_risk_usd", "margin_required_usd",
                "risk_exceeds_equity"):
        row[key] = plan.get(key)


def _equity_point(ts: str, balance: float, peak: float) -> dict[str, Any]:
    peak = max(peak, balance)
    drawdown = max(0.0, peak - balance)
    return {
        "ts": ts, "balance": _number(balance), "peak_balance": _number(peak),
        "drawdown_usd": _number(drawdown),
        "drawdown_pct": _number(100.0 * drawdown / peak) if peak > 0 else None,
    }


def _longest_losing_streak(rows: list[dict[str, Any]]) -> int:
    longest = current = 0
    for row in rows:
        if not row["executable"]:
            continue
        pnl = row["account_net_profit_or_loss"]
        if pnl < -1e-9:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def _monthly_rows(rows: list[dict[str, Any]], points: list[dict[str, Any]],
                  months: list[str], starting_balance: float) -> list[dict[str, Any]]:
    output = []
    previous = starting_balance
    point_times = [_timestamp(point["ts"]) for point in points]
    for month in months:
        end = _month_end(month)
        eligible = [point for point, ts in zip(points, point_times) if ts <= end]
        balance = eligible[-1]["balance"] if eligible else starting_balance
        executed = sum(1 for row in rows if row["entry_month"] == month and row["executable"])
        untradeable = sum(1 for row in rows if row["entry_month"] == month and row["untradeable"])
        removed = sum(1 for row in rows if row["entry_month"] == month and row["removed_winner"])
        output.append({
            "month": month, "ending_balance": _number(balance),
            "monthly_net_change": _number(balance - previous),
            "monthly_return_pct": _number(100.0 * (balance - previous) / previous) if previous > 0 else None,
            "executed_trades": executed, "untradeable_signals": untradeable,
            "removed_winners": removed,
        })
        previous = balance
    return output


def simulate_account(trades: Iterable[FrozenTrade], spec: BrokerSpec, scenario: AccountScenario,
                     starting_balance: float = STARTING_BALANCE_USD,
                     months: list[str] | None = None,
                     start_ts: str | None = None) -> dict[str, Any]:
    """Replay one frozen variant under one account scenario."""
    ordered = sorted(enumerate(trades), key=lambda pair: (_timestamp(pair[1].entry_ts), pair[0]))
    if not ordered:
        raise ValueError("cannot simulate an empty trade ledger")
    # Use an explicit index map rather than relying on dataclass hashing.
    by_index = dict(ordered)
    ranked = sorted(
        [index for index, trade in ordered if trade.original_net_per_lot > 0],
        key=lambda index: (-by_index[index].original_net_per_lot,
                           _timestamp(by_index[index].entry_ts), index),
    )
    removal_ranks = {trade_index: rank + 1 for rank, trade_index in enumerate(ranked)}
    balance = float(starting_balance)
    peak = balance
    first_ts = start_ts or ordered[0][1].entry_ts
    points = [_equity_point(first_ts, balance, peak)]
    rows: list[dict[str, Any]] = []
    leg_rows: list[dict[str, Any]] = []
    planned_allocations: dict[int, list[tuple[TradeLeg, Decimal]]] = {}
    halt_reason: str | None = None

    for original_index, trade in ordered:
        row = _new_row(trade, scenario, original_index, balance, peak)
        rank = removal_ranks.get(original_index)
        if rank is not None and rank <= scenario.winner_removal:
            row.update({"removed_winner": True, "skip_reason": "removed_winner"})
            rows.append(row)
            continue
        if halt_reason is not None:
            row.update({"skipped_after_halt": True, "skip_reason": halt_reason})
            rows.append(row)
            continue
        plan = plan_position(trade, balance, scenario, spec)
        _update_row(row, plan)
        if not plan["executable"]:
            row.update({
                "untradeable": True, "skip_reason": plan["reason"],
                "margin_failure": plan["margin_failure"], "margin_call": plan["margin_call"],
            })
            if plan["reason"] in {"margin_failure", "margin_call", "account_depleted"}:
                halt_reason = plan["reason"]
                row["skipped_after_halt"] = False
            rows.append(row)
            continue
        try:
            allocated, allocation_note = allocate_legs(
                trade, _decimal(plan["actual_executable_lot_size"]), spec)
        except Exception as exc:
            row.update({"untradeable": True, "skip_reason": f"leg_allocation_error: {exc}"})
            rows.append(row)
            continue
        if not allocated:
            row.update({"untradeable": True, "skip_reason": allocation_note})
            rows.append(row)
            continue
        planned_allocations[original_index] = allocated
        row.update({
            "executable": True, "skip_reason": "", "allocation_note": allocation_note,
            "trade_completed": True,
        })
        trade_start = balance
        gross_total = cost_total = net_total = 0.0
        completed = True
        for leg, actual_lots in allocated:
            if leg.original_lots <= 0:
                raise ValueError("leg original_lots must be positive")
            scale = float(actual_lots / _decimal(leg.original_lots))
            gross = leg.gross_usd * scale
            cost = leg.cost_usd * scale * scenario.cost_multiplier
            net = gross - cost
            leg_start = balance
            uncapped = leg_start + net
            depleted = uncapped <= 0
            balance = max(0.0, uncapped) if depleted else uncapped
            peak = max(peak, balance)
            account_net = balance - leg_start
            leg_row = {
                "scenario_id": scenario.scenario_id, "experiment": trade.experiment,
                "variant": trade.variant, "source_index": original_index,
                "entry_ts": trade.entry_ts, "exit_ts": leg.exit_ts,
                "leg_original_lots": _number(leg.original_lots),
                "leg_actual_lots": _number(actual_lots),
                "trade_actual_lots": plan["actual_executable_lot_size"],
                "starting_balance": _number(leg_start), "ending_balance": _number(balance),
                "uncapped_ending_balance": _number(uncapped),
                "gross_profit_or_loss": _number(gross),
                "transaction_costs": _number(cost), "net_profit_or_loss": _number(net),
                "account_net_profit_or_loss": _number(account_net),
                "cost_multiplier": scenario.cost_multiplier,
                "depleted": depleted,
            }
            leg_rows.append(leg_row)
            points.append(_equity_point(leg.exit_ts, balance, peak))
            gross_total += gross
            cost_total += cost
            net_total += net
            if depleted:
                completed = False
                halt_reason = "depleted"
                row["blow_up"] = True
                break
            if (spec.stop_out_ratio is not None and plan["margin_required_usd"] is not None
                    and balance <= float(plan["margin_required_usd"]) * float(spec.stop_out_ratio)):
                completed = False
                halt_reason = "stop_out"
                row["stop_out"] = True
                break
            if (spec.margin_call_ratio is not None and plan["margin_required_usd"] is not None
                    and balance < float(plan["margin_required_usd"]) * float(spec.margin_call_ratio)):
                completed = False
                halt_reason = "margin_call"
                row["margin_call"] = True
                break
        row.update({
            "ending_balance": _number(balance),
            "gross_profit_or_loss": _number(gross_total),
            "transaction_costs": _number(cost_total),
            "net_profit_or_loss": _number(net_total),
            "account_net_profit_or_loss": _number(balance - trade_start),
            "percentage_account_change": _number(100.0 * (balance - trade_start) / trade_start) if trade_start > 0 else None,
            "uncapped_ending_balance": _number(trade_start + net_total),
            "trade_completed": completed,
            "peak_balance": _number(peak),
            "drawdown_usd": _number(max(0.0, peak - balance)),
            "drawdown_pct": _number(100.0 * max(0.0, peak - balance) / peak) if peak > 0 else None,
        })
        rows.append(row)

    final_balance = balance
    max_dd = max((point["drawdown_usd"] or 0.0 for point in points), default=0.0)
    max_dd_pct = max((point["drawdown_pct"] or 0.0 for point in points), default=0.0)
    balances = [point["balance"] for point in points] + [final_balance]
    executed_rows = [row for row in rows if row["executable"]]
    summary = {
        "scenario_id": scenario.scenario_id,
        "risk_mode": scenario.risk_mode,
        "risk_percentage": scenario.risk_value if scenario.risk_mode == "percent" else None,
        "fixed_risk_usd": scenario.risk_value if scenario.risk_mode == "fixed" else None,
        "cost_multiplier": scenario.cost_multiplier,
        "winner_removal": scenario.winner_removal,
        "broker_scenario": scenario.broker_name,
        "starting_balance": _number(starting_balance),
        "final_balance": _number(final_balance),
        "net_profit_loss": _number(final_balance - starting_balance),
        "return_pct": _number(100.0 * (final_balance - starting_balance) / starting_balance),
        "max_drawdown_usd": _number(max_dd),
        "max_drawdown_pct": _number(max_dd_pct),
        "largest_losing_streak": _longest_losing_streak(rows),
        "winning_trades": sum(1 for row in executed_rows if row["account_net_profit_or_loss"] > 1e-9),
        "losing_trades": sum(1 for row in executed_rows if row["account_net_profit_or_loss"] < -1e-9),
        "breakeven_trades": sum(1 for row in executed_rows if abs(row["account_net_profit_or_loss"]) <= 1e-9),
        "untradeable_signals": sum(1 for row in rows if row["untradeable"]),
        "removed_winners": sum(1 for row in rows if row["removed_winner"]),
        "skipped_after_halt": sum(1 for row in rows if row["skipped_after_halt"]),
        "non_executable_signals": sum(1 for row in rows if not row["executable"]),
        "margin_failures": sum(1 for row in rows if row["margin_failure"]),
        "margin_calls": sum(1 for row in rows if row["margin_call"]),
        "stop_outs": sum(1 for row in rows if row["stop_out"]),
        "blow_ups": sum(1 for row in rows if row["blow_up"]),
        "lowest_balance": _number(min(balances)),
        "highest_balance": _number(max(balances)),
        "survived_complete_period": halt_reason is None and final_balance > 0,
        "account_status": halt_reason or "completed",
        "source_trade_count": len(ordered),
        "executed_trade_count": len(executed_rows),
        "ledger_row_count": len(rows),
        "executed_complete_period": len(executed_rows) == len(ordered),
        "tradable_signal_pct": _number(100.0 * len(executed_rows) / len(ordered)),
    }
    if months is None:
        months = _months_between(ordered[0][1].entry_ts, ordered[-1][1].exit_ts)
    monthly = _monthly_rows(rows, points, months, starting_balance)
    sum_account_net = sum(row["account_net_profit_or_loss"] for row in rows)
    leg_volume_error = 0.0
    leg_pnl_error = 0.0
    legs_by_trade: dict[int, list[dict[str, Any]]] = {}
    for leg in leg_rows:
        legs_by_trade.setdefault(leg["source_index"], []).append(leg)
    for row in executed_rows:
        related = legs_by_trade.get(row["source_index"], [])
        planned = planned_allocations.get(row["source_index"], [])
        if related or planned:
            executed_volume = sum(leg["leg_actual_lots"] for leg in related)
            planned_volume = sum(float(lots) for _, lots in planned)
            if row["trade_completed"]:
                volume_error = abs(executed_volume - row["actual_executable_lot_size"])
            else:
                residual = max(0.0, planned_volume - executed_volume)
                volume_error = abs(executed_volume + residual - row["actual_executable_lot_size"])
                if residual > 1e-9:
                    row["halted_leg_volume_residual"] = _number(residual)
            leg_volume_error = max(leg_volume_error, volume_error)
            if related:
                leg_pnl_error = max(leg_pnl_error, abs(
                    sum(leg["account_net_profit_or_loss"] for leg in related)
                    - row["account_net_profit_or_loss"]))
    reconciliation = {
        "source_trade_count": len(ordered),
        "ledger_row_count": len(rows),
        "row_count_reconciled": len(rows) == len(ordered),
        "sum_account_net_pnl": _number(sum_account_net),
        "final_balance_delta": _number(final_balance - starting_balance),
        "account_reconciled": abs(sum_account_net - (final_balance - starting_balance)) < 1e-6,
        "max_leg_volume_error": _number(leg_volume_error),
        "max_leg_pnl_error": _number(leg_pnl_error),
        "leg_volume_reconciled": leg_volume_error < 1e-7,
        "leg_pnl_reconciled": leg_pnl_error < 1e-6,
        "monthly_final_balance": monthly[-1]["ending_balance"] if monthly else None,
        "monthly_reconciled": bool(monthly and abs(monthly[-1]["ending_balance"] - final_balance) < 1e-6),
    }
    reconciliation["passed"] = all((
        reconciliation["row_count_reconciled"], reconciliation["account_reconciled"],
        reconciliation["leg_volume_reconciled"], reconciliation["leg_pnl_reconciled"],
        reconciliation["monthly_reconciled"],
    ))
    return {"rows": rows, "leg_rows": leg_rows, "summary": summary,
            "monthly": monthly, "equity_points": points, "reconciliation": reconciliation}
