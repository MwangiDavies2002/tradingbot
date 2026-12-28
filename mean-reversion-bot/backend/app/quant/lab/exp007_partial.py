"""Experiment 007: partial profit-taking and runner management for frozen Short B.

The entry ledger is supplied by the Experiment 006 runner.  This module adds
leg-level accounting for partial exits and break-even variants without changing
the frozen entry system or the existing Experiment 005/006 implementations.
"""
from __future__ import annotations

import math
from typing import Any, Iterable

import numpy as np
import pandas as pd

from app.quant.lab import exp005_exit as E
from app.quant.lab import exp006_tp_ladder as L

BASELINE_VARIANTS = [
    {"key": "B_EOD_only", "architecture": "baseline", "label": "EOD-only", "target_pips": None},
    {"key": "TP_600pip", "architecture": "baseline", "label": "Fixed 600-pip TP", "target_pips": 600},
    {"key": "TP_700pip", "architecture": "baseline", "label": "Fixed 700-pip TP", "target_pips": 700},
]
PARTIAL_VARIANTS = [
    {"key": "P_25_200", "architecture": "partial", "label": "25% at 200 pips; original stop",
     "partial_targets": [(200, 0.25)], "break_even_after_first": False},
    {"key": "P_25_300", "architecture": "partial", "label": "25% at 300 pips; original stop",
     "partial_targets": [(300, 0.25)], "break_even_after_first": False},
    {"key": "P_50_200", "architecture": "partial", "label": "50% at 200 pips; original stop",
     "partial_targets": [(200, 0.50)], "break_even_after_first": False},
    {"key": "P_50_300", "architecture": "partial", "label": "50% at 300 pips; original stop",
     "partial_targets": [(300, 0.50)], "break_even_after_first": False},
    {"key": "P_25_200_25_400", "architecture": "partial",
     "label": "25% at 200 and 25% at 400 pips; original stop",
     "partial_targets": [(200, 0.25), (400, 0.25)], "break_even_after_first": False},
    {"key": "BE_25_200", "architecture": "partial_break_even", "label": "25% at 200 pips; break-even",
     "partial_targets": [(200, 0.25)], "break_even_after_first": True},
    {"key": "BE_50_200", "architecture": "partial_break_even", "label": "50% at 200 pips; break-even",
     "partial_targets": [(200, 0.50)], "break_even_after_first": True},
    {"key": "BE_25_200_25_400", "architecture": "partial_break_even",
     "label": "25% at 200 and 25% at 400 pips; break-even after first",
     "partial_targets": [(200, 0.25), (400, 0.25)], "break_even_after_first": True},
]
VARIANTS = [*BASELINE_VARIANTS, *PARTIAL_VARIANTS]
VARIANT_BY_KEY = {v["key"]: v for v in VARIANTS}
EOD_KEY = "B_EOD_only"
CANDIDATE_KEYS = [v["key"] for v in PARTIAL_VARIANTS]
FIXED_RISK_SCENARIOS = E.FIXED_RISK_SCENARIOS
LOT_SCENARIOS = E.LOT_SCENARIOS
COST_MULTIPLIERS = (1.5, 2.0)
USD_PER_PRICE_UNIT_PER_LOT = E.CONTRACT_SIZE_OZ * E.FX_QUOTE_TO_USD
PER_FILL_COST_PER_LOT = (E.SNAPSHOT_SPREAD_PTS / 2.0 + E.SNAPSHOT_SLIPPAGE_PTS_PER_FILL) * USD_PER_PRICE_UNIT_PER_LOT
ROUNDTRIP_COST_PER_LOT = 2.0 * PER_FILL_COST_PER_LOT
DRAWDOWN_MATERIALITY_THRESHOLD = 0.25


def _require_short(entry: dict) -> None:
    if entry["side"] != "short":
        raise ValueError("Experiment 007 is frozen to Short B; non-short entry refused")


def _make_leg(entry_px: float, exit_px: float, fraction: float, exit_ts: str,
              leg_type: str, target_pips: int | None, reason: str) -> dict:
    fraction = float(fraction)
    gross = (float(entry_px) - float(exit_px)) * fraction * USD_PER_PRICE_UNIT_PER_LOT
    entry_cost = fraction * PER_FILL_COST_PER_LOT
    exit_cost = fraction * PER_FILL_COST_PER_LOT
    cost = entry_cost + exit_cost
    return {
        "leg_type": leg_type, "target_pips": target_pips, "fraction": fraction,
        "lots": fraction, "volume_oz": fraction * E.CONTRACT_SIZE_OZ,
        "entry_px": float(entry_px), "exit_px": float(exit_px), "exit_ts": str(exit_ts),
        "exit_reason": reason, "gross_usd_per_lot": float(gross),
        "entry_cost_usd_per_lot": float(entry_cost), "exit_cost_usd_per_lot": float(exit_cost),
        "cost_usd_per_lot_snapshot": float(cost), "net_usd_per_lot": float(gross - cost),
    }


def _standard_to_row(standard: dict, variant: dict) -> dict:
    """Convert an Exp005/006 full-position row to the Exp007 leg schema."""
    row = dict(standard)
    leg = _make_leg(
        row["entry_px"], row["exit_px"], 1.0, row["exit_ts"],
        "full_target" if row["tp_hit"] else "full_exit", variant.get("target_pips"), row["exit_reason"],
    )
    # Preserve the established baseline values exactly rather than recomputing them.
    leg.update({
        "gross_usd_per_lot": row["gross_usd_per_lot"],
        "cost_usd_per_lot_snapshot": row["cost_usd_per_lot_snapshot"],
        "net_usd_per_lot": row["net_usd_per_lot_snapshot"],
        "entry_cost_usd_per_lot": row["cost_usd_per_lot_snapshot"] / 2.0,
        "exit_cost_usd_per_lot": row["cost_usd_per_lot_snapshot"] / 2.0,
    })
    row.update({
        "target_pips": variant.get("target_pips"), "initial_lots": 1.0,
        "initial_volume_oz": E.CONTRACT_SIZE_OZ, "legs": [leg], "exit_leg_count": 1,
        "partial_targets": [], "partial_count": 0, "partial_target_hits": 0,
        "partial_200_count": 0, "partial_300_count": 0, "partial_400_count": 0,
        "partial_volume_fraction": 0.0, "remaining_volume_fraction": 1.0,
        "final_exit_fraction": 1.0, "volume_reconciled": True,
        "original_stop_px": row["stop_px"], "active_stop_px": row["stop_px"],
        "break_even_armed": False, "break_even_exit": False,
        "multi_target_same_bar": False, "break_even_same_bar_touch": False,
    })
    return row


def _simulate_partial(df: pd.DataFrame, entry: dict, variant: dict) -> dict:
    _require_short(entry)
    entry_i, eod_i = int(entry["entry_i"]), int(entry["eod_i"])
    entry_px = float(entry["entry_px"])
    stop_dist = float(entry["stop_dist"])
    original_stop = entry_px + stop_dist
    active_stop = original_stop
    targets = sorted((int(pips), float(fraction)) for pips, fraction in variant["partial_targets"])
    if not targets or any(pips <= 0 or fraction <= 0 for pips, fraction in targets):
        raise ValueError("partial targets must have positive pips and fractions")
    if sum(fraction for _, fraction in targets) >= 1.0:
        raise ValueError("partial targets must leave a remaining position")
    pending = list(targets)
    partial_legs = []
    be_armed = False
    ambiguous = False
    same_bar_be_touch = False
    multi_target_same_bar = False
    final = None
    arrays = E._bar_arrays(df)
    highs, lows, closes = arrays["high"], arrays["low"], arrays["close"]

    for k in range(entry_i, eod_i + 1):
        high, low = float(highs[k]), float(lows[k])
        stop_hit = high >= active_stop
        due = [target for target in pending if low <= entry_px - target[0] * E.PIP_SIZE]
        if stop_hit:
            # The active stop wins any unknown intrabar ordering.  No pending
            # target on this candle is executed after the trade has stopped.
            if due:
                ambiguous = True
            kind = "break_even_stop" if be_armed and math.isclose(active_stop, entry_px) else "stop"
            final = (k, active_stop, kind, kind)
            break
        if not due:
            continue
        multi_target_same_bar = multi_target_same_bar or len(due) > 1
        # Original-stop variants can execute all favourable targets touched on
        # a no-stop bar in ascending pip order.  Break-even variants execute at
        # most one target per bar; the new stop is effective next bar.
        selected = [due[0]] if variant["break_even_after_first"] else due
        for pips, fraction in selected:
            target_px = entry_px - pips * E.PIP_SIZE
            partial_legs.append(_make_leg(
                entry_px, target_px, fraction, str(df["ts"].iloc[k]),
                "partial_target", pips, f"partial_target_{pips}pips",
            ))
            pending.remove((pips, fraction))
            if variant["break_even_after_first"] and not be_armed:
                be_armed = True
                active_stop = entry_px
                # Do not infer an intrabar target/stop sequence.  The BE stop
                # becomes effective on the next M1 bar.
                same_bar_be_touch = same_bar_be_touch or high >= entry_px
                break

    if final is None:
        final = (eod_i, float(closes[eod_i]), "eod", "eod")
    final_i, final_px, final_reason, final_kind = final
    remaining = 1.0 - sum(leg["fraction"] for leg in partial_legs)
    if remaining <= 1e-12:
        raise ValueError("partial exits closed the entire position unexpectedly")
    final_leg = _make_leg(
        entry_px, final_px, remaining, str(df["ts"].iloc[final_i]),
        "final_break_even" if final_kind == "break_even_stop" else f"final_{final_kind}",
        None, final_reason,
    )
    legs = [*partial_legs, final_leg]
    return {
        "legs": legs, "final_i": final_i, "final_kind": final_kind,
        "final_reason": final_reason, "active_stop": active_stop,
        "original_stop": original_stop, "be_armed": be_armed,
        "intrabar_ambiguous": bool(ambiguous or same_bar_be_touch),
        "same_bar_be_touch": bool(same_bar_be_touch),
        "multi_target_same_bar": bool(multi_target_same_bar),
        "remaining_fraction": remaining,
    }


def _custom_row(df: pd.DataFrame, entry: dict, variant: dict) -> dict:
    sim = _simulate_partial(df, entry, variant)
    legs = sim["legs"]
    final_leg = legs[-1]
    gross = float(sum(leg["gross_usd_per_lot"] for leg in legs))
    cost = float(sum(leg["cost_usd_per_lot_snapshot"] for leg in legs))
    net = gross - cost
    initial_risk = float(entry["stop_dist"]) * USD_PER_PRICE_UNIT_PER_LOT
    gross_move = gross / USD_PER_PRICE_UNIT_PER_LOT
    partial_legs = legs[:-1]
    row = {
        "variant": variant["key"], "architecture": variant["architecture"],
        "variant_label": variant["label"], "side": "short",
        "entry_date": str(entry["date"]), "trigger_ts": entry["trigger_ts"],
        "entry_ts": entry["entry_ts"], "exit_ts": final_leg["exit_ts"],
        "entry_px": float(entry["entry_px"]), "exit_px": final_leg["exit_px"],
        "stop_dist": float(entry["stop_dist"]), "stop_px": sim["original_stop"],
        "target_px": None, "target_pips": None, "initial_risk_usd_per_lot": initial_risk,
        "gross_move_price_units": gross_move, "pip_movement": gross_move / E.PIP_SIZE,
        "gross_R": gross / initial_risk, "gross_usd_per_lot": gross,
        "cost_roundtrip_price_units": cost / USD_PER_PRICE_UNIT_PER_LOT,
        "cost_usd_per_lot_snapshot": cost, "net_R_snapshot": net / initial_risk,
        "net_usd_per_lot_snapshot": net, "exit_reason": final_leg["exit_reason"],
        "exit_kind": sim["final_kind"], "tp_hit": False,
        "sl_hit": sim["final_kind"] == "stop", "trailing_stop_hit": False,
        "eod_exit": sim["final_kind"] == "eod", "time_exit": False,
        "intrabar_ambiguous": sim["intrabar_ambiguous"], "trail_activated": False,
        "trail_stop_px": None,
        "holding_minutes": (df["ts"].iloc[sim["final_i"]] - df["ts"].iloc[entry["entry_i"]]).total_seconds() / 60.0,
        "signal_utc_minute": entry["signal_utc_minute"], "commission_usd_per_lot": None,
        "swap_usd_per_lot": None,
        "cost_status": "spread+slippage on every leg; commission and swap unverified/excluded",
        "initial_lots": 1.0, "initial_volume_oz": E.CONTRACT_SIZE_OZ,
        "legs": legs, "exit_leg_count": len(legs),
        "partial_targets": [
            {"pips": leg["target_pips"], "fraction": leg["fraction"], "exit_ts": leg["exit_ts"],
             "exit_px": leg["exit_px"]} for leg in partial_legs
        ],
        "partial_count": len(partial_legs), "partial_target_hits": len(partial_legs),
        "partial_200_count": sum(leg["target_pips"] == 200 for leg in partial_legs),
        "partial_300_count": sum(leg["target_pips"] == 300 for leg in partial_legs),
        "partial_400_count": sum(leg["target_pips"] == 400 for leg in partial_legs),
        "partial_volume_fraction": sum(leg["fraction"] for leg in partial_legs),
        "remaining_volume_fraction": sim["remaining_fraction"],
        "final_exit_fraction": final_leg["fraction"],
        "volume_reconciled": math.isclose(sum(leg["fraction"] for leg in legs), 1.0, abs_tol=1e-12),
        "original_stop_px": sim["original_stop"], "active_stop_px": sim["active_stop"],
        "break_even_armed": sim["be_armed"], "break_even_exit": sim["final_kind"] == "break_even_stop",
        "multi_target_same_bar": sim["multi_target_same_bar"],
        "break_even_same_bar_touch": sim["same_bar_be_touch"],
    }
    row.update(E.path_metrics(df, entry))
    return row


def make_trade_rows(df: pd.DataFrame, entries: list[dict], variant: dict) -> list[dict]:
    if variant["architecture"] == "baseline":
        standard_variant = {
            "key": variant["key"], "architecture": "baseline", "label": variant["label"],
            **({"target_pips": variant["target_pips"]} if variant.get("target_pips") is not None else {}),
        }
        return [_standard_to_row(row, variant) for row in E.make_trade_rows(df, entries, standard_variant)]
    return [_custom_row(df, entry, variant) for entry in entries]


def _per_lot_values(rows: list[dict], cost_multiplier: float) -> dict[str, np.ndarray]:
    gross, cost, net, net_r, initial_risk = [], [], [], [], []
    for row in rows:
        risk = float(row["initial_risk_usd_per_lot"])
        if risk <= 0:
            raise ValueError("initial risk must be positive")
        gross_usd = float(row["gross_usd_per_lot"])
        cost_usd = float(row["cost_usd_per_lot_snapshot"]) * float(cost_multiplier)
        net_usd = gross_usd - cost_usd
        gross.append(gross_usd)
        cost.append(cost_usd)
        net.append(net_usd)
        net_r.append(net_usd / risk)
        initial_risk.append(risk)
    return {
        "gross": np.asarray(gross, dtype=float), "cost": np.asarray(cost, dtype=float),
        "net": np.asarray(net, dtype=float), "net_r": np.asarray(net_r, dtype=float),
        "initial_risk": np.asarray(initial_risk, dtype=float),
    }


def _scenario_values(rows: list[dict], cost_multiplier: float, lots: float | None,
                     risk_usd: float | None) -> dict[str, np.ndarray]:
    values = _per_lot_values(rows, cost_multiplier)
    if risk_usd is None:
        scale = np.full(len(rows), float(lots if lots is not None else 1.0))
    else:
        scale = float(risk_usd) / values["initial_risk"]
    values["lots_used"] = scale
    values["gross_usd"] = values["gross"] * scale
    values["net_usd"] = values["net"] * scale
    return values


def _median(values: Iterable[float]) -> float | None:
    values = [float(v) for v in values if v is not None and np.isfinite(v)]
    return float(np.median(values)) if values else None


def _empty_metrics(cost_multiplier: float, risk_usd: float | None, capital: float) -> dict:
    return {
        "n_trades": 0, "gross_pnl_usd": 0.0, "gross_profit_usd": 0.0, "gross_loss_usd": 0.0,
        "net_profit_usd": 0.0, "net_loss_usd": 0.0, "net_usd": 0.0,
        "expectancy_usd": None, "expectancy_R": None, "profit_factor": None,
        "win_rate": None, "max_drawdown_usd": 0.0, "max_drawdown_pct": None,
        "longest_losing_streak": 0, "average_holding_minutes": None, "median_holding_minutes": None,
        "partial_targets_reached": 0, "trades_with_partial": 0, "stop_exit_count": 0,
        "eod_exit_count": 0, "break_even_exit_count": 0, "target_exit_count": 0,
        "intrabar_ambiguous_rate": None, "average_lots_per_trade": None, "max_lots_used": None,
        "initial_capital_usd": capital, "cost_multiplier": float(cost_multiplier),
        "position_sizing": "fixed_lots" if risk_usd is None else "fixed_dollar_risk",
    }


def metrics_for_rows(rows: list[dict], cost_multiplier: float = 1.0, lots: float | None = 1.0,
                     risk_usd: float | None = None, capital: float = E.INITIAL_CAPITAL_USD) -> dict:
    if not rows:
        return _empty_metrics(cost_multiplier, risk_usd, capital)
    values = _scenario_values(rows, cost_multiplier, lots, risk_usd)
    gross, net, net_r = values["gross_usd"], values["net_usd"], values["net_r"]
    gross_profit = float(gross[gross > 0].sum())
    gross_loss = float(gross[gross < 0].sum())
    net_profit = float(net[net > 0].sum())
    net_loss = float(net[net < 0].sum())
    max_dd, max_dd_pct = E._max_drawdown(net, capital)
    kinds = [r["exit_kind"] for r in rows]
    return {
        "n_trades": len(rows), "gross_pnl_usd": float(gross.sum()),
        "gross_profit_usd": gross_profit, "gross_loss_usd": gross_loss,
        "net_profit_usd": net_profit, "net_loss_usd": net_loss, "net_usd": float(net.sum()),
        "expectancy_usd": float(net.mean()), "expectancy_R": float(net_r.mean()),
        "profit_factor": float(net_profit / -net_loss) if net_loss < 0 else None,
        "win_rate": float((net > 0).mean()), "max_drawdown_usd": max_dd,
        "max_drawdown_pct": max_dd_pct, "longest_losing_streak": E._losing_streak(net),
        "average_holding_minutes": float(np.mean([r["holding_minutes"] for r in rows])),
        "median_holding_minutes": _median(r["holding_minutes"] for r in rows),
        "partial_targets_reached": int(sum(int(r.get("partial_count", 0)) for r in rows)),
        "trades_with_partial": int(sum(bool(r.get("partial_count", 0)) for r in rows)),
        "stop_exit_count": int(sum(k == "stop" for k in kinds)),
        "eod_exit_count": int(sum(k == "eod" for k in kinds)),
        "break_even_exit_count": int(sum(k == "break_even_stop" for k in kinds)),
        "target_exit_count": int(sum(k == "target" for k in kinds)),
        "intrabar_ambiguous_rate": float(np.mean([bool(r.get("intrabar_ambiguous")) for r in rows])),
        "average_lots_per_trade": float(np.mean(values["lots_used"])),
        "max_lots_used": float(np.max(values["lots_used"])),
        "initial_capital_usd": capital, "cost_multiplier": float(cost_multiplier),
        "position_sizing": "fixed_lots" if risk_usd is None else "fixed_dollar_risk",
    }


def concentration_analysis(rows: list[dict], cost_multiplier: float = 1.0,
                           lots: float | None = 1.0, risk_usd: float | None = None) -> dict:
    per_lot = _per_lot_values(rows, cost_multiplier)["net"]
    order = np.argsort(-per_lot, kind="stable") if len(per_lot) else []
    winners = [int(i) for i in order if per_lot[i] > 0]
    total_profit = float(per_lot[per_lot > 0].sum()) if len(per_lot) else 0.0
    shares, removals = {}, {}
    for k in (1, 2, 5, 10, 20):
        selected = winners[:k]
        selected_set = set(selected)
        remaining = [r for i, r in enumerate(rows) if i not in selected_set]
        share = float(per_lot[selected].sum() / total_profit) if total_profit > 0 and selected else None
        shares[f"top_{k}"] = {"count": len(selected), "share_of_net_profit": share,
                              "share_of_net_profit_pct": 100.0 * share if share is not None else None}
        removals[f"top_{k}"] = {"removed": len(selected), **metrics_for_rows(remaining, cost_multiplier, lots, risk_usd)}
    for fraction in (0.01, 0.05, 0.10):
        count = int(math.ceil(fraction * len(winners))) if winners else 0
        selected = winners[:count]
        selected_set = set(selected)
        remaining = [r for i, r in enumerate(rows) if i not in selected_set]
        share = float(per_lot[selected].sum() / total_profit) if total_profit > 0 and selected else None
        key = f"top_{int(fraction * 100)}pct_winners"
        shares[key] = {"count": count, "share_of_net_profit": share,
                       "share_of_net_profit_pct": 100.0 * share if share is not None else None}
        removals[key] = {"removed": count, **metrics_for_rows(remaining, cost_multiplier, lots, risk_usd)}
    return {"top_winner_shares": shares, "removals": removals,
            "method": "rank by net USD per 1.0 lot; percentage removals use ceil(fraction × winner count)"}


def summary_for_variant(variant: dict, rows: list[dict]) -> dict:
    full = metrics_for_rows(rows)
    oos = metrics_for_rows([r for r in rows if r.get("cohort") == "oos"])
    concentration = concentration_analysis(rows)
    result = {
        "variant": variant["key"], "architecture": variant["architecture"],
        "label": variant["label"], **full,
        "oos_n_trades": oos["n_trades"], "oos_net_usd": oos["net_usd"],
        "oos_expectancy_usd": oos["expectancy_usd"], "oos_expectancy_R": oos["expectancy_R"],
        "oos_profit_factor": oos["profit_factor"], "oos_max_drawdown_usd": oos["max_drawdown_usd"],
        "oos_max_drawdown_pct": oos["max_drawdown_pct"], "oos_win_rate": oos["win_rate"],
        "concentration": concentration,
    }
    for name, share in concentration["top_winner_shares"].items():
        result[f"{name}_winner_share_pct"] = share["share_of_net_profit_pct"]
    for name, block in concentration["removals"].items():
        result[f"net_after_{name}_removed_usd"] = block["net_usd"]
        result[f"expectancy_after_{name}_removed_R"] = block["expectancy_R"]
        result[f"pf_after_{name}_removed"] = block["profit_factor"]
    return result


def usd_accounting(rows_by_variant: dict[str, list[dict]]) -> dict:
    output = {
        "assumptions": {
            "contract_size_oz_per_lot": E.CONTRACT_SIZE_OZ, "pip_size": E.PIP_SIZE,
            "fx_quote_to_usd": E.FX_QUOTE_TO_USD, "initial_capital_usd": E.INITIAL_CAPITAL_USD,
            "spread_price_units": E.SNAPSHOT_SPREAD_PTS,
            "slippage_price_units_per_fill": E.SNAPSHOT_SLIPPAGE_PTS_PER_FILL,
            "per_fill_cost_formula": "(spread / 2 + slippage) × leg volume",
            "roundtrip_cost_formula": "entry full volume + all exit legs; volumes reconcile to initial volume",
            "commission": "unverified; excluded from modelled arithmetic",
            "swap": "unverified; excluded from modelled arithmetic", "is_estimate": True,
            "fixed_risk_formula": "lots = risk_usd / original ATR stop distance × 100 oz/lot",
        },
        "variants": {},
    }
    for key, rows in rows_by_variant.items():
        lot_scenarios, risk_scenarios = {}, {}
        for lots in LOT_SCENARIOS:
            lot_scenarios[f"{lots:g}"] = metrics_for_rows(rows, lots=lots)
        for risk in FIXED_RISK_SCENARIOS:
            risk_scenarios[f"{risk:g}"] = metrics_for_rows(rows, risk_usd=risk)
        output["variants"][key] = {"lot_scenarios": lot_scenarios, "fixed_dollar_risk": risk_scenarios}
    return output


def reconcile_rows(rows: list[dict], cost_multiplier: float = 1.0,
                   lots: float | None = 1.0, risk_usd: float | None = None) -> dict:
    initial_volume = leg_volume = gross_legs = cost_legs = 0.0
    gross_trades = cost_trades = initial_risk_total = initial_lots = 0.0
    for row in rows:
        risk = float(row["initial_risk_usd_per_lot"])
        scale = float(lots if lots is not None else 1.0) if risk_usd is None else float(risk_usd) / risk
        initial_lots += scale
        initial_risk_total += risk * scale
        initial_volume += float(row["initial_volume_oz"]) * scale
        gross_trades += float(row["gross_usd_per_lot"]) * scale
        cost_trades += float(row["cost_usd_per_lot_snapshot"]) * cost_multiplier * scale
        for leg in row["legs"]:
            leg_volume += float(leg["volume_oz"]) * scale
            gross_legs += float(leg["gross_usd_per_lot"]) * scale
            cost_legs += float(leg["cost_usd_per_lot_snapshot"]) * cost_multiplier * scale
    net_legs = gross_legs - cost_legs
    net_trades = gross_trades - cost_trades
    differences = {
        "volume_difference_oz": leg_volume - initial_volume,
        "gross_difference_usd": gross_legs - gross_trades,
        "cost_difference_usd": cost_legs - cost_trades,
        "net_difference_usd": net_legs - net_trades,
    }
    return {
        "initial_lots_total": initial_lots, "initial_volume_oz_total": initial_volume,
        "exit_volume_oz_total": leg_volume, "initial_risk_usd_total": initial_risk_total,
        "gross_usd_legs": gross_legs, "gross_usd_trades": gross_trades,
        "cost_usd_legs": cost_legs, "cost_usd_trades": cost_trades,
        "net_usd_legs": net_legs, "net_usd_trades": net_trades,
        **differences,
        "reconciled": all(abs(v) < 1e-6 for v in differences.values()),
        "commission_status": "unverified; excluded", "swap_status": "unverified; excluded",
    }


def statistical_validation(rows_by_variant: dict[str, list[dict]], entries: list[dict],
                           config: dict) -> dict:
    assignments = E.cohort_assignments(entries, config)
    for rows in rows_by_variant.values():
        for row in rows:
            row["cohort"] = assignments.get(row["entry_date"], "unassigned")
    candidate_keys = [key for key in rows_by_variant if key != EOD_KEY]
    output = {
        "cohorts": {}, "cost_sensitivity": {}, "paired_vs_eod": {},
        "multiple_testing": {
            "method": "Holm across every non-EOD architecture versus EOD-only",
            "n_comparisons": len(candidate_keys),
            "oos_zero": "Bonferroni across the same non-EOD family for descriptive context",
        },
    }
    for key, rows in rows_by_variant.items():
        output["cohorts"][key] = {}
        for cohort in ("dev", "val", "oos", "full"):
            selected = rows if cohort == "full" else [r for r in rows if r.get("cohort") == cohort]
            output["cohorts"][key][cohort] = E._mean_stats([r["net_R_snapshot"] for r in selected])
        if key in candidate_keys:
            oos = output["cohorts"][key]["oos"]
            if oos.get("p_value") is not None:
                oos["bonferroni_p_value"] = min(1.0, float(oos["p_value"]) * len(candidate_keys))
        output["cost_sensitivity"][key] = {}
        for multiplier in COST_MULTIPLIERS:
            oos_rows = [r for r in rows if r.get("cohort") == "oos"]
            output["cost_sensitivity"][key][f"x{multiplier:g}"] = {
                "full": metrics_for_rows(rows, cost_multiplier=multiplier),
                "oos": metrics_for_rows(oos_rows, cost_multiplier=multiplier),
            }
    reference = {r["entry_ts"]: r for r in rows_by_variant[EOD_KEY]}
    for key in candidate_keys:
        differences, usd_differences, pair_rows = [], [], []
        for row in rows_by_variant[key]:
            other = reference.get(row["entry_ts"])
            if other is None:
                raise ValueError(f"missing paired entry: {row['entry_ts']}")
            differences.append(float(row["net_R_snapshot"]) - float(other["net_R_snapshot"]))
            usd_differences.append(float(row["net_usd_per_lot_snapshot"]) - float(other["net_usd_per_lot_snapshot"]))
            pair_rows.append((row, other))
        block = E._mean_stats(differences)
        block["paired_usd_per_lot_mean_difference"] = float(np.mean(usd_differences)) if usd_differences else None
        block["paired_usd_per_lot_bootstrap"] = E._bootstrap_mean(usd_differences)
        block["by_cohort"] = {}
        for cohort in ("dev", "val", "oos"):
            values = [float(row["net_R_snapshot"]) - float(other["net_R_snapshot"])
                      for row, other in pair_rows if row.get("cohort") == cohort]
            block["by_cohort"][cohort] = E._mean_stats(values)
        output["paired_vs_eod"][key] = block
    adjusted = L._holm_adjust(output["paired_vs_eod"])
    for key, block in output["paired_vs_eod"].items():
        block["holm_p_value"] = adjusted[key]
    output["primary_comparison"] = {
        "comparison": "all non-EOD architectures versus EOD-only",
        "result": None, "interpretation": "positive paired R favours the candidate; Holm-adjusted p is required for an improvement claim",
    }
    return output


DECISION_RULES = {
    "positive_after_2x_costs": "full-sample net USD and expectancy R remain positive at 2× modelled costs",
    "winner_resilience": "net remains positive after removing both the top 2 and top 10% of winners",
    "drawdown_rule": f"drawdown is not materially worse than EOD-only (> {DRAWDOWN_MATERIALITY_THRESHOLD:.0%}) unless expectancy R improves",
    "cohort_consistency": "dev, validation and OOS expectancy R are all positive",
    "statistical_improvement": "paired mean R is positive and Holm-adjusted p < 0.05 versus EOD-only",
    "material_drawdown_threshold": DRAWDOWN_MATERIALITY_THRESHOLD,
}


def apply_decision_rules(summaries: list[dict], stats: dict) -> dict:
    eod = next(row for row in summaries if row["variant"] == EOD_KEY)
    candidates = []
    for row in summaries:
        key = row["variant"]
        if key not in CANDIDATE_KEYS:
            row["decision_flags"] = {"baseline": True}
            row["meets_all_decision_rules"] = False
            continue
        paired = stats["paired_vs_eod"][key]
        flags = {
            "positive_after_2x_costs": (
                stats["cost_sensitivity"][key]["x2"]["full"]["net_usd"] > 0
                and stats["cost_sensitivity"][key]["x2"]["full"]["expectancy_R"] > 0
            ),
            "winner_resilience": (
                row["net_after_top_2_removed_usd"] > 0 and row["net_after_top_10pct_winners_removed_usd"] > 0
            ),
            "drawdown_rule": (
                row["max_drawdown_usd"] <= eod["max_drawdown_usd"] * (1.0 + DRAWDOWN_MATERIALITY_THRESHOLD)
                or row["expectancy_R"] > eod["expectancy_R"]
            ),
            "cohort_consistency": all(
                stats["cohorts"][key][cohort]["mean"] is not None
                and stats["cohorts"][key][cohort]["mean"] > 0 for cohort in ("dev", "val", "oos")
            ),
            "statistical_improvement": paired["mean"] is not None and paired["mean"] > 0 and paired["holm_p_value"] < 0.05,
        }
        row["decision_flags"] = flags
        row["meets_all_decision_rules"] = all(flags.values())
        candidates.append({
            "variant": key, "flags": flags, "meets_all_decision_rules": row["meets_all_decision_rules"],
            "oos_expectancy_R": row["oos_expectancy_R"], "profit_factor": row["profit_factor"],
        })
    robust = [row for row in summaries if row["meets_all_decision_rules"]]
    best = max(robust, key=lambda r: (r["oos_expectancy_R"], r["profit_factor"] or 0.0)) if robust else None
    verdict = {
        "outcome": "exploratory_candidate" if best else "no_robust_improvement",
        "best": best["variant"] if best else None,
        "robust_candidates": [row["variant"] for row in robust],
        "rationale": (
            f"{best['variant']} meets the prespecified exploratory gates; prospective paper validation only, not live deployment."
            if best else
            "No partial-exit architecture meets all prespecified cost, winner-removal, drawdown, cohort and corrected paired-test gates. No robust improvement has been demonstrated."
        ),
    }
    return {"rules": DECISION_RULES, "candidates": candidates, "robust_candidates": [r["variant"] for r in robust], "verdict": verdict}


def json_safe(value: Any) -> Any:
    return E.json_safe(value)
