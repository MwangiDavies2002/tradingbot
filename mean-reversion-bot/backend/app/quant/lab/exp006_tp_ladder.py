"""Experiment 006: independent fixed take-profit ladder for frozen Short B entries.

This module deliberately does not replace or modify any partial-profit-taking,
break-even, or conditional-exit implementation.  It reuses the frozen Exp004
entry replay and Exp005 exit/accounting primitives, then evaluates each fixed
pip target independently with the same entries and chronological cohorts.
"""
from __future__ import annotations

from typing import Any, Iterable

import numpy as np
import pandas as pd

from app.quant.lab import exp005_exit as E

TP_LEVELS = (200, 300, 400, 500, 600, 700, 800, 900)
TARGET_VARIANTS = [
    {"key": f"TP_{pips}pip", "architecture": "Fixed TP",
     "label": f"Fixed {pips}-pip TP", "target_pips": pips}
    for pips in TP_LEVELS
]
EOD_VARIANT = {"key": "B_EOD_only", "architecture": "EOD", "label": "EOD-only"}
VARIANTS = [EOD_VARIANT, *TARGET_VARIANTS]
VARIANT_BY_KEY = {v["key"]: v for v in VARIANTS}
TARGET_BY_KEY = {v["key"]: v for v in TARGET_VARIANTS}
FIXED_RISK_SCENARIOS = E.FIXED_RISK_SCENARIOS
LOT_SCENARIOS = E.LOT_SCENARIOS
COST_MULTIPLIERS = (1.5, 2.0)


def target_path_metrics(df: pd.DataFrame, entry: dict, target_pips: int) -> dict:
    """Return hypothetical target/stop touches for one short entry.

    ``target_reached_path`` asks whether the target was touched anywhere between
    entry and EOD, even if the stop would have ended the trade earlier.
    ``target_reached_before_sl`` applies the actual conservative first-touch
    ordering; a same-M1-candle contest is resolved stop-first.
    """
    if entry["side"] != "short":
        raise ValueError("Experiment 006 is frozen to Short B; non-short entry refused")
    if int(target_pips) not in TP_LEVELS:
        raise ValueError(f"target_pips must be one of {TP_LEVELS}")
    entry_i, eod_i = int(entry["entry_i"]), int(entry["eod_i"])
    entry_px = float(entry["entry_px"])
    stop_px = entry_px + float(entry["stop_dist"])
    target_px = entry_px - int(target_pips) * E.PIP_SIZE
    arrays = E._bar_arrays(df)
    highs = arrays["high"][entry_i:eod_i + 1]
    lows = arrays["low"][entry_i:eod_i + 1]
    stop_local = E._first_hit(highs >= stop_px, 0, len(highs) - 1)
    target_local = E._first_hit(lows <= target_px, 0, len(lows) - 1)
    stop_i = None if stop_local is None else entry_i + stop_local
    target_i = None if target_local is None else entry_i + target_local
    kind, _, ambiguous = E._touch_resolution(stop_i, target_i)
    return {
        "ladder_target_pips": int(target_pips),
        "ladder_target_px": float(target_px),
        "ladder_target_reached_path": target_i is not None,
        "ladder_target_before_sl": kind == "target",
        "ladder_stopped_before_target": kind == "stop",
        "ladder_target_sl_ambiguous": bool(ambiguous),
        "ladder_minutes_to_target": (
            None if target_i is None else
            (df["ts"].iloc[target_i] - df["ts"].iloc[entry_i]).total_seconds() / 60.0
        ),
        "ladder_target_touch_i": target_i,
        "ladder_stop_touch_i": stop_i,
    }


def make_ladder_trade_rows(df: pd.DataFrame, entries: list[dict], variant: dict) -> list[dict]:
    """Build one trade ledger using the unchanged Exp005 execution/cost model."""
    rows = E.make_trade_rows(df, entries, variant)
    target_pips = variant.get("target_pips")
    for row, entry in zip(rows, entries):
        if target_pips is None:
            row.update({
                "ladder_target_pips": None, "ladder_target_px": None,
                "ladder_target_reached_path": None, "ladder_target_before_sl": None,
                "ladder_stopped_before_target": None, "ladder_target_sl_ambiguous": None,
                "ladder_minutes_to_target": None, "ladder_target_touch_i": None,
                "ladder_stop_touch_i": None,
            })
        else:
            row.update(target_path_metrics(df, entry, int(target_pips)))
    return rows


def _median(values: Iterable[float]) -> float | None:
    values = [float(v) for v in values if v is not None and np.isfinite(v)]
    return float(np.median(values)) if values else None


def _net_r(row: dict, cost_multiplier: float = 1.0) -> float:
    return (float(row["gross_R"]) -
            float(row["cost_roundtrip_price_units"]) * float(cost_multiplier) /
            float(row["stop_dist"]))


def summary_for_variant(variant: dict, rows: list[dict]) -> dict:
    """Calculate full/OOS metrics and all requested robustness slices."""
    full = E.metrics_for_rows(rows)
    oos_rows = [r for r in rows if r.get("cohort") == "oos"]
    oos = E.metrics_for_rows(oos_rows)
    concentration = E.concentration_analysis(rows)
    n = len(rows)
    is_target = variant.get("target_pips") is not None
    path_reached = sum(bool(r.get("ladder_target_reached_path")) for r in rows) if is_target else None
    before_sl = sum(bool(r.get("ladder_target_before_sl")) for r in rows) if is_target else None
    ambiguous = sum(bool(r.get("ladder_target_sl_ambiguous")) for r in rows) if is_target else None
    removal_rows = {}
    for name, block in concentration["removals"].items():
        removal_rows[f"net_after_{name}_removed_usd"] = block["net_usd"]
        removal_rows[f"expectancy_after_{name}_removed_R"] = block["expectancy_R"]
        removal_rows[f"pf_after_{name}_removed"] = block["profit_factor"]
    return {
        "variant": variant["key"], "architecture": variant["architecture"],
        "label": variant["label"], "target_pips": variant.get("target_pips"),
        **full,
        "median_holding_minutes": _median(r["holding_minutes"] for r in rows),
        "target_path_reached": path_reached,
        "target_path_reached_pct": (100.0 * path_reached / n if is_target and n else None),
        "tp_before_sl": before_sl,
        "tp_before_sl_pct": (100.0 * before_sl / n if is_target and n else None),
        "target_sl_ambiguous": ambiguous,
        "target_sl_ambiguous_pct": (100.0 * ambiguous / n if is_target and n else None),
        "median_minutes_to_target": (
            _median(r.get("ladder_minutes_to_target") for r in rows) if is_target else None
        ),
        "tp_hit_count": sum(bool(r["tp_hit"]) for r in rows),
        "sl_hit_count": sum(bool(r["sl_hit"]) for r in rows),
        "eod_exit_count": sum(bool(r["eod_exit"]) for r in rows),
        "oos_n_trades": oos["n_trades"], "oos_net_usd": oos["net_usd"],
        "oos_expectancy_usd": oos["expectancy_usd"],
        "oos_expectancy_R": oos["expectancy_R"],
        "oos_profit_factor": oos["profit_factor"],
        "oos_max_drawdown_usd": oos["max_drawdown_usd"],
        "oos_max_drawdown_pct": oos["max_drawdown_pct"],
        "oos_win_rate": oos.get("win_rate"),
        "top_1_winner_share_pct": concentration["top_winner_shares"]["top_1"]["share_of_gross_profit_pct"],
        "top_5_winner_share_pct": concentration["top_winner_shares"]["top_5"]["share_of_gross_profit_pct"],
        "top_10_winner_share_pct": concentration["top_winner_shares"]["top_10"]["share_of_gross_profit_pct"],
        "top_20_winner_share_pct": concentration["top_winner_shares"]["top_20"]["share_of_gross_profit_pct"],
        "top_10pct_winner_share_pct": concentration["top_winner_shares"]["top_10pct_winners"]["share_of_gross_profit_pct"],
        **removal_rows,
        "concentration": concentration,
    }


def usd_accounting(rows_by_variant: dict[str, list[dict]]) -> dict:
    """Per-lot and fixed-dollar-risk USD scenarios from the same trade rows."""
    output = {
        "assumptions": {
            "contract_size_oz_per_lot": E.CONTRACT_SIZE_OZ,
            "pip_size": E.PIP_SIZE, "fx_quote_to_usd": E.FX_QUOTE_TO_USD,
            "initial_capital_usd": E.INITIAL_CAPITAL_USD,
            "commission": "unverified; excluded from modelled arithmetic",
            "swap": "unverified; excluded from modelled arithmetic",
            "is_estimate": True,
            "fixed_risk_formula": "lots = risk_usd / (ATR stop distance × 100 oz/lot)",
        },
        "variants": {},
    }
    for key, rows in rows_by_variant.items():
        lot_scenarios = {}
        for lots in LOT_SCENARIOS:
            metrics = E.metrics_for_rows(rows, lots=lots)
            metrics["median_holding_minutes"] = _median(r["holding_minutes"] for r in rows)
            lot_scenarios[f"{lots:g}"] = metrics
        risk_scenarios = {}
        for risk in FIXED_RISK_SCENARIOS:
            metrics = E.metrics_for_rows(rows, risk_usd=risk)
            metrics["median_holding_minutes"] = _median(r["holding_minutes"] for r in rows)
            risk_scenarios[f"{risk:g}"] = metrics
        output["variants"][key] = {
            "lot_scenarios": lot_scenarios, "fixed_dollar_risk": risk_scenarios,
        }
    return output


def _holm_adjust(blocks: dict[str, dict]) -> dict[str, float]:
    """Holm-adjust a family of paired t-tests, preserving monotonicity."""
    ordered = sorted(
        blocks,
        key=lambda k: (
            blocks[k].get("p_value") is None,
            1.0 if blocks[k].get("p_value") is None else float(blocks[k]["p_value"]),
            k,
        ),
    )
    m = len(ordered)
    running = 0.0
    adjusted = {}
    for rank, key in enumerate(ordered):
        p = blocks[key].get("p_value")
        p = 1.0 if p is None else float(p)
        value = min(1.0, (m - rank) * p)
        running = max(running, value)
        adjusted[key] = running
    return adjusted


def _paired_block(rows: list[dict], reference: list[dict]) -> dict:
    ref_by_ts = {r["entry_ts"]: r for r in reference}
    differences, usd_differences = [], []
    pair_rows = []
    for row in rows:
        other = ref_by_ts.get(row["entry_ts"])
        if other is None:
            raise ValueError(f"missing paired entry: {row['entry_ts']}")
        differences.append(_net_r(row) - _net_r(other))
        usd_differences.append(
            float(row["net_usd_per_lot_snapshot"]) - float(other["net_usd_per_lot_snapshot"])
        )
        pair_rows.append((row, other))
    block = E._mean_stats(differences)
    block["paired_usd_per_lot_mean_difference"] = (
        float(np.mean(usd_differences)) if usd_differences else None
    )
    block["paired_usd_per_lot_bootstrap"] = E._bootstrap_mean(usd_differences)
    block["by_cohort"] = {}
    for cohort in ("dev", "val", "oos"):
        values = [
            _net_r(row) - _net_r(other)
            for row, other in pair_rows if row.get("cohort") == cohort
        ]
        block["by_cohort"][cohort] = E._mean_stats(values)
    return block


def statistical_validation(rows_by_variant: dict[str, list[dict]], entries: list[dict],
                           config: dict) -> dict:
    """Cohort, bootstrap, cost, and multiple-testing-corrected comparisons."""
    assignments = E.cohort_assignments(entries, config)
    for rows in rows_by_variant.values():
        for row in rows:
            row["cohort"] = assignments.get(row["entry_date"], "unassigned")
    target_keys = [v["key"] for v in TARGET_VARIANTS]
    output = {
        "cohorts": {}, "cost_sensitivity": {},
        "paired_vs_eod": {}, "paired_vs_200": {},
        "multiple_testing": {
            "oos_zero_family": "Bonferroni across the eight fixed-target variants versus zero OOS expectancy",
            "paired_eod_family": "Holm across eight fixed-target variants versus EOD-only",
            "paired_200_family": "Holm across the other seven fixed-target variants versus the 200-pip target",
            "n_target_variants": len(target_keys),
        },
    }
    for key, rows in rows_by_variant.items():
        output["cohorts"][key] = {}
        for cohort in ("dev", "val", "oos", "full"):
            selected = rows if cohort == "full" else [r for r in rows if r.get("cohort") == cohort]
            block = E._mean_stats([_net_r(r) for r in selected])
            output["cohorts"][key][cohort] = block
        oos = output["cohorts"][key]["oos"]
        if key in target_keys and oos.get("p_value") is not None:
            oos["bonferroni_p_value"] = min(1.0, float(oos["p_value"]) * len(target_keys))
        output["cost_sensitivity"][key] = {}
        for multiplier in COST_MULTIPLIERS:
            oos_rows = [r for r in rows if r.get("cohort") == "oos"]
            full_metrics = E.metrics_for_rows(rows, cost_multiplier=multiplier)
            oos_metrics = E.metrics_for_rows(oos_rows, cost_multiplier=multiplier)
            output["cost_sensitivity"][key][f"x{multiplier:g}"] = {
                "full": full_metrics, "oos": oos_metrics,
                "oos_expectancy_R": oos_metrics["expectancy_R"],
            }
    reference = rows_by_variant[EOD_VARIANT["key"]]
    for key in target_keys:
        output["paired_vs_eod"][key] = _paired_block(rows_by_variant[key], reference)
    adjusted = _holm_adjust(output["paired_vs_eod"])
    for key, block in output["paired_vs_eod"].items():
        block["holm_p_value"] = adjusted[key]
    reference_200 = rows_by_variant["TP_200pip"]
    for key in target_keys:
        if key == "TP_200pip":
            continue
        output["paired_vs_200"][key] = _paired_block(rows_by_variant[key], reference_200)
    adjusted_200 = _holm_adjust(output["paired_vs_200"])
    for key, block in output["paired_vs_200"].items():
        block["holm_p_value"] = adjusted_200[key]
    output["primary_comparison"] = {
        "comparison": "TP_200pip minus B_EOD_only",
        "result": output["paired_vs_eod"]["TP_200pip"],
        "interpretation": "positive difference favours the 200-pip fixed target over EOD-only",
    }
    return output


def json_safe(value: Any) -> Any:
    return E.json_safe(value)
