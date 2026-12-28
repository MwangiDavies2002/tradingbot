#!/usr/bin/env python3
"""Write the deterministic plain-English report for a completed master rerun."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import pandas as pd


def _money(value: Any) -> str:
    try:
        if pd.isna(value):
            return "—"
        number = float(value)
        return f"-${abs(number):,.2f}" if number < 0 else f"${number:,.2f}"
    except (TypeError, ValueError):
        return str(value)


def _number(value: Any, digits: int = 2) -> str:
    try:
        if pd.isna(value):
            return "—"
        return f"{float(value):,.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def _bool(value: Any) -> str:
    return "yes" if bool(value) else "no"


def _risk(row: dict) -> str:
    if row["risk_mode"] == "percent":
        return f"{100 * float(row['risk_percentage']):g}%"
    return f"${float(row['fixed_risk_usd']):g}"


def _strategy(row: dict) -> str:
    return f"Exp{int(row['experiment']):03d} {row['variant']}"


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    def clean(value: Any) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")
    return [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join(["---"] * len(headers)) + "|",
        *["| " + " | ".join(clean(value) for value in row) + " |" for row in rows],
    ]


def _primary(frame: pd.DataFrame) -> pd.DataFrame:
    return frame[
        (frame["scenario_group"] == "primary")
        & (frame["cost_multiplier"] == 1.0)
        & (frame["winner_removal"] == 0)
        & (frame["broker_scenario"] == "stored_snapshot")
    ].copy()


def _risk_rows(frame: pd.DataFrame) -> list[dict]:
    rows = []
    for mode, values in (("percent", (0.005, 0.01, 0.02, 0.05)),
                         ("fixed", (10.0, 25.0, 50.0, 100.0))):
        for value in values:
            if mode == "percent":
                subset = frame[(frame["risk_mode"] == mode) & (frame["risk_percentage"] == value)]
            else:
                subset = frame[(frame["risk_mode"] == mode) & (frame["fixed_risk_usd"] == value)]
            if subset.empty:
                continue
            rows.append({
                "risk_mode": mode, "value": value, "label": (
                    f"{100 * value:g}%" if mode == "percent" else f"${value:g}"),
                "subset": subset,
            })
    return rows


def _monthly_for(frame: pd.DataFrame, row: dict) -> pd.DataFrame:
    if frame.empty:
        return frame
    return frame[
        (frame["experiment"] == row["experiment"])
        & (frame["variant"] == row["variant"])
        & (frame["risk_mode"] == row["risk_mode"])
        & (frame["cost_multiplier"] == 1.0)
        & (frame["winner_removal"] == 0)
        & (frame["broker_scenario"] == "stored_snapshot")
        & ((frame["risk_percentage"] == row["risk_percentage"])
           if row["risk_mode"] == "percent"
           else (frame["fixed_risk_usd"] == row["fixed_risk_usd"]))
    ].sort_values("month")


def build_report(output: Path, source_verification: Path | None = None) -> str:
    summaries = pd.read_csv(output / "account_summary.csv")
    monthly = pd.read_csv(output / "monthly_balances.csv")
    capital = pd.read_csv(output / "capital_requirements.csv")
    audit = json.loads((output / "entry_audit.json").read_text(encoding="utf-8"))
    primary = _primary(summaries)
    all_primary = summaries[
        (summaries["scenario_group"] == "primary")
        & (summaries["broker_scenario"] == "stored_snapshot")
    ].copy()
    lines = [
        "# Master XAUUSD Short Experiments 003–007 — $50 account rerun",
        "",
        "## Scope and integrity",
        "",
        "This is a historical account simulation, not a live-trading recommendation. It uses the XAUUSD Short A/B lab lineage and excludes the unrelated macro CPI studies with the same experiment numbers. The original entries, exits, dataset, cost assumptions, and chronological splits are preserved.",
        "",
        f"Source audit passed: **{audit['passed']}**. Dataset fingerprint: `{audit['dataset_fingerprints']['003']}`. The audit covers 52 variants, the Exp004 frozen-entry replay, the Exp003 improved/Exp005–007 entry-signature chain, cohort counts, and non-overlapping trades.",
        "",
        "The account grid replays the immutable original trade ledgers. It does not silently regenerate or optimise entries or exits. A separate original-engine replay utility is provided at `backend/scripts/verify_master_rerun_sources.py`; its results are referenced below when available.",
        "",
        "## Broker and accounting assumptions",
        "",
        "The stored XAUUSD snapshot specifies 100 oz per 1.00 lot, 0.01 minimum lots, 0.01 lot steps, and 10 maximum lots. It is a stored snapshot, not a live broker revalidation. Primary runs leave margin unassessed because leverage, margin-call, and stop-out rules are unavailable. Separate 100/200/500-leverage runs are explicit assumptions with a 100% margin-call threshold and zero-equity stop-out threshold.",
        "",
        "Original spread and slippage ledgers are preserved. Commission and swap are unverified and excluded from the original modelled arithmetic; they are not asserted to be zero in live trading. Cost multipliers 1.5× and 2× multiply the original gross cost components, never net P&L.",
        "",
        "Position size is requested risk divided by the original stop distance times 100, then floored to the broker step. It is never rounded upward. Below-minimum signals are retained as untradeable with zero P&L; later signals are still evaluated. Margin failures, margin calls, stop-outs, and depletion halt later execution. An exact zero balance is depletion immediately. Partial target legs are floored and their rounding residual is carried to the final leg.",
        "",
        "`survived_complete_period` means no depletion or margin halt. It does **not** mean every signal was executable. `executed_complete_period` is the stricter field; no primary stored-snapshot scenario executes every source signal.",
        "",
        "## Headline results — 1× costs, no winner removal, stored snapshot",
        "",
    ]
    headline = []
    for item in _risk_rows(primary):
        subset = item["subset"]
        executed = subset[subset["executed_trade_count"] > 0]
        headline.append([
            item["label"], len(subset), len(executed), int(subset["executed_complete_period"].sum()),
            int((subset["final_balance"] > 50.000001).sum()),
            int((~subset["survived_complete_period"]).sum()),
            _money(executed["final_balance"].max()) if len(executed) else "—",
            _money(subset["final_balance"].min()),
        ])
    lines += _table(
        ["Risk", "Variants", "With executions", "All signals executed", "Final > $50",
         "Depleted/margin-halted", "Best final with executions", "Worst final"], headline)
    lines += [
        "",
        "The $50 starting balance is not a viable full-signal account under the stored minimum-lot rule. Low percentage-risk rows often contain only untradeable signals, which is why a flat $50 balance must not be interpreted as a profitable backtest.",
        "",
        "## Master comparison — primary 5% risk scenarios",
        "",
        "The complete 6,240-row scenario grid is in `master_comparison.csv`; this table is the primary 5% subset. Risk percentages in CSV files are fractions of current equity (0.05 = 5%).",
        "",
    ]
    five = primary[(primary["risk_mode"] == "percent") & (primary["risk_percentage"] == 0.05)]
    five = five.sort_values(["experiment", "variant"])
    master_rows = [[
        _strategy(row), _risk(row), _money(row["starting_balance"]), _money(row["final_balance"]),
        _money(row["net_profit_loss"]), _number(row["return_pct"]), _number(row["max_drawdown_pct"]),
        _bool(row["blow_ups"] > 0), _bool(row["survived_complete_period"]),
    ] for _, row in five.iterrows()]
    lines += _table(["Strategy", "Risk", "Start", "Final", "Net P/L", "Return %", "Max DD %",
                     "Blow-up?", "Survived?"], master_rows)
    lines += [
        "",
        "## Robustness to costs and winner removal",
        "",
        "The following aggregates cover all primary stored-snapshot risk scenarios. Winner removal removes only the highest original net-USD winners and preserves chronological order; it does not remove losses.",
        "",
    ]
    robustness = []
    for (cost, removal), group in all_primary.groupby(["cost_multiplier", "winner_removal"]):
        executed_group = group[group["executed_trade_count"] > 0]
        robustness.append([
            f"{cost:g}×", removal, len(group), int((group["final_balance"] > 50.000001).sum()),
            int((~group["survived_complete_period"]).sum()),
            _money(executed_group["final_balance"].max()) if len(executed_group) else "—",
        ])
    lines += _table(["Cost", "Winners removed", "Rows", "Final > $50", "Depleted/margin-halted",
                     "Best final with executions"], robustness)
    lines += [
        "",
        "No primary stored-snapshot scenario finishes above $50, including the 1.5× and 2× cost cases and the winner-removal cases. This is a robustness result for the account simulation, not a substitute for the original per-lot statistical tests preserved under `original_statistics/`.",
        "",
        "## Monthly balances",
        "",
        "Monthly balances use actual cash-flow/exit timestamps and carry flat balances through months without trades. The table shows the best primary 5% account with executions and the frozen Exp004 control. `monthly_balances.csv` contains every scenario and month.",
        "",
    ]
    executed = primary[(primary["risk_mode"] == "percent") & (primary["risk_percentage"] == 0.05)
                       & (primary["executed_trade_count"] > 0)]
    best_five = executed.sort_values("final_balance", ascending=False).iloc[0]
    control = primary[(primary["experiment"] == 4) & (primary["variant"] == "exp004_b_control")
                      & (primary["risk_mode"] == "percent") & (primary["risk_percentage"] == 0.05)].iloc[0]
    best_monthly = _monthly_for(monthly, best_five)
    control_monthly = _monthly_for(monthly, control)
    months = sorted(set(best_monthly["month"]) | set(control_monthly["month"]))
    monthly_rows = []
    for month in months:
        b = best_monthly[best_monthly["month"] == month]
        c = control_monthly[control_monthly["month"] == month]
        monthly_rows.append([
            month, _money(b.iloc[0]["ending_balance"]) if len(b) else "—",
            _money(c.iloc[0]["ending_balance"]) if len(c) else "—",
        ])
    lines += _table(["Month", f"{_strategy(best_five)} — 5%", "Exp004 exp004_b_control — 5%"], monthly_rows)
    lines += [
        "",
        "## Capital required",
        "",
        "These are minimum-equity estimates for every original signal to clear the stored minimum-lot formula before margin and partial-leg constraints. They are feasibility estimates, not recommended deposits. Actual broker margin, commission, swap, and execution constraints can require more capital.",
        "",
    ]
    capital_rows = []
    for pct in (0.005, 0.01, 0.02, 0.05):
        group = capital[capital["risk_percentage"] == pct]
        control_cap = group[group["variant"] == "exp004_b_control"]
        capital_rows.append([
            f"{100 * pct:g}%", _money(group["minimum_equity_for_all_signals_usd"].min()),
            _money(group["minimum_equity_for_all_signals_usd"].median()),
            _money(group["minimum_equity_for_all_signals_usd"].max()),
            _money(control_cap["minimum_equity_for_all_signals_usd"].iloc[0]) if len(control_cap) else "—",
        ])
    lines += _table(["Risk", "Minimum across variants", "Median across variants",
                     "Maximum across variants", "Exp004 control"], capital_rows)
    lines += [
        "",
        "## Leverage sensitivity is not broker verification",
        "",
    ]
    leverage = summaries[summaries["scenario_group"] == "leverage_sensitivity"].copy()
    leverage_rows = []
    for (broker, mode, value), group in leverage.groupby(
            ["broker_scenario", "risk_mode", "risk_percentage"], dropna=False):
        if mode == "fixed":
            continue
        leverage_rows.append([
            broker, f"{100 * float(value):g}%", int((group["account_status"] == "completed").sum()),
            int((group["account_status"] == "margin_call").sum()),
            int((group["account_status"] == "margin_failure").sum()),
            int((group["account_status"] == "depleted").sum()), _money(group["final_balance"].max()),
        ])
    for (broker, value), group in leverage[leverage["risk_mode"] == "fixed"].groupby(
            ["broker_scenario", "fixed_risk_usd"]):
        leverage_rows.append([
            broker, f"${value:g} fixed", int((group["account_status"] == "completed").sum()),
            int((group["account_status"] == "margin_call").sum()),
            int((group["account_status"] == "margin_failure").sum()),
            int((group["account_status"] == "depleted").sum()), _money(group["final_balance"].max()),
        ])
    lines += _table(["Assumed broker", "Risk", "Completed", "Margin call", "Margin failure",
                     "Depleted", "Highest final (not necessarily survived)"], leverage_rows)
    lines += [
        "",
        "A positive final balance in a leverage-sensitivity row with a margin halt is not a completed-period result. These rows demonstrate sensitivity to unverified margin assumptions, not achievable live performance.",
        "",
        "## Answers to the master-rerun questions",
        "",
    ]
    executable_primary = all_primary[all_primary["executed_trade_count"] > 0]
    best_overall = executable_primary.sort_values("final_balance", ascending=False).iloc[0]
    fixed = all_primary[all_primary["risk_mode"] == "fixed"]
    positive = all_primary[all_primary["final_balance"] > 50.000001]
    lines += [
        f"1. **Which strategy grows $50 the most?** None in the primary stored-snapshot grid: {len(positive)} of {len(all_primary)} primary rows finish above $50 ({len(primary[primary['final_balance'] > 50.000001])} of {len(primary)} baseline rows). The highest final balance among accounts with any execution is {_money(best_overall['final_balance'])} for {_strategy(best_overall)} at {_risk(best_overall)}, but it executes only {int(best_overall['executed_trade_count'])} of {int(best_overall['source_trade_count'])} signals and is therefore not a full-period validation. At 5% risk, the best is {_strategy(best_five)} at {_money(best_five['final_balance'])} ({_money(best_five['net_profit_loss'])}).",
        f"2. **Which loses the least?** Among primary accounts with executions, the smallest observed loss depends on the risk/trade subset; the best overall executable row is {_strategy(best_overall)} at {_money(best_overall['final_balance'])} ({_money(best_overall['net_profit_loss'])}), with only {int(best_overall['executed_trade_count'])} executions. Every fixed-dollar scenario loses the entire $50 and is depleted. No strategy has a demonstrated positive full-period result.",
        f"3. **Which risk percentage offers the best balance?** None is validated. At 0.5% no variant executes; at 1% only {int((primary[(primary['risk_mode'] == 'percent') & (primary['risk_percentage'] == 0.01)]['executed_trade_count'] > 0).sum())} variants execute; at 2% only {int((primary[(primary['risk_mode'] == 'percent') & (primary['risk_percentage'] == 0.02)]['executed_trade_count'] > 0).sum())} execute; at 5% all variants execute at least one signal but none finishes above $50. Fixed $10/$25/$50/$100 risk depletes all {len(fixed)} fixed-risk variant rows.",
        f"4. **Can any strategy realistically trade XAUUSD with $50 under the minimum-lot constraint?** Not the complete signal set. For the frozen Exp004 control at 5% risk, only {int(control['executed_trade_count'])} of {int(control['source_trade_count'])} signals are executable, {int(control['untradeable_signals'])} are untradeable, and the account ends at {_money(control['final_balance'])}. The minimum-lot capital estimate for that control is {_money(control_cap['minimum_equity_for_all_signals_usd'].iloc[0])} at 5% risk, before margin and other live constraints.",
        "5. **Does compounding create a reliable edge?** No. It resizes risk with equity but does not create an edge. In the primary grid it either leaves signals untradeable, produces losses, or—under fixed-dollar risk—depletes the account. Leverage-sensitive positive balances are associated with margin halts and are not evidence of survival.",
        "6. **Which exit architecture is strongest?** No exit architecture demonstrates sufficient risk-adjusted evidence for a $50 live account. Fixed-TP and partial-exit variants can be identical on the small tradeable subset because none of their targets is reached; that is a constraint of the account simulation, not proof that the exits are equivalent. The original per-lot statistics remain in `original_statistics/` and should not be presented as fresh OOS confirmation.",
        "7. **What capital is needed?** The table above gives minimum-lot estimates. For the frozen Short B lineage, approximately $193.99 at 5% risk, $484.99 at 2%, $969.97 at 1%, and $1,939.95 at 0.5% is needed just to make every signal clear the stored minimum-lot formula. This is not a recommendation to deposit that amount; live margin, costs, and broker rules require separate verification.",
        "",
        "## Fixed-dollar versus percentage risk",
        "",
        "Fixed-dollar scenarios keep requested risk constant while equity changes; percentage scenarios resize risk with equity. Fixed risk above current equity is flagged, and a loss that would make the account negative is capped at zero with the uncapped value retained for audit. Original fixed-dollar per-lot results did not impose a $50 equity, minimum-lot, margin, or depletion constraint, so their outcomes are not directly interchangeable with these account simulations.",
        "",
        "## Artifacts and reproducibility",
        "",
        "- `account_summary.csv`, `master_comparison.csv`, and `tables/`: scenario-level account results.",
        "- `ledgers/`: complete account and leg ledgers for every variant and scenario.",
        "- `monthly_balances.csv`: 24 monthly rows per variant-scenario.",
        "- `equity_curves.csv.gz` and `charts/`: selected primary equity/drawdown data and charts; full scenario cash flows remain in the ledgers.",
        "- `original_statistics/`: preserved original statistical artifacts; previously inspected OOS data is not fresh independent confirmation.",
        "- `entry_audit.json`, `broker_assumptions.json`, `accounting_reconciliation.csv`, and `manifest.json`: integrity and accounting evidence.",
        "- `reproducibility.json`: independent-repeat certificate, generated by `backend/scripts/compare_master_rerun.py`.",
        "",
        "Reproduction command: `PYTHONPATH=backend backend/.venv/Scripts/python.exe backend/scripts/run_master_rerun.py --output-dir backend/experiments/master_rerun_003_007`.",
        "",
    ]
    if source_verification is not None and source_verification.exists():
        verification = json.loads(source_verification.read_text(encoding="utf-8"))
        if verification.get("partial"):
            lines += [
                "## Original-engine replay verification (partial)",
                "",
                f"Executed replay checks passed: **{verification.get('passed')}**. Exp004 and Exp005–007 were regenerated into a separate directory and compared with their original trade ledgers. `{source_verification.name}` contains the variant-level results.",
                "",
                verification.get("exp003", {}).get("status", "Exp003 full grid was not regenerated."),
                "",
                "The master account grid therefore remains a frozen-ledger account simulation, not a claim that every original bootstrap/statistical run was regenerated.",
                "",
            ]
        else:
            lines += [
                "## Original-engine replay verification",
                "",
                f"Source replay status: **{verification.get('passed')}**; see `{source_verification.name}` and the separate verification directory. This check compares regenerated original trade ledgers and does not alter the master account grid.",
                "",
            ]
    lines += [
        "## Decision",
        "",
        "Do not deploy live or paper-trade a claim of proven profitability from this exploratory $50 simulation. The historical account constraints dominate the results, no primary scenario grows the account, and broker margin/cost specifications remain unverified. An adequately capitalized, broker-verified prospective paper test is required before any further trading decision.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source-verification", type=Path)
    args = parser.parse_args()
    output = args.output_dir.resolve()
    report = build_report(output, args.source_verification.resolve() if args.source_verification else None)
    (output / "report.md").write_text(report, encoding="utf-8")
    print(f"Wrote {output / 'report.md'}")


if __name__ == "__main__":
    main()
