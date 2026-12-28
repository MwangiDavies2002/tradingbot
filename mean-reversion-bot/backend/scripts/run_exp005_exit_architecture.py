#!/usr/bin/env python3
"""Run and persist Experiment 005 exit-architecture validation.

Example (from the repository root):
  PYTHONPATH=mean-reversion-bot/backend \
    mean-reversion-bot/backend/.venv/Scripts/python.exe \
    mean-reversion-bot/backend/scripts/run_exp005_exit_architecture.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from app.quant.lab import exp005_exit as E
from app.quant.lab import families as F
from app.quant.lab import simulation as SIM
from app.quant.lab.metadata import config_fingerprint, dataset_fingerprint

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXP004 = BACKEND_ROOT / "data/bench/lab/runs/lab_XAUUSD_20261228_150703_290e4f/results.json"
DEFAULT_DB = BACKEND_ROOT / "data/local.db"
DEFAULT_OUTPUT = BACKEND_ROOT / "experiments/exp005_exit_architecture"


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(E.json_safe(value), indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(path, index=False)


def _metrics_row(variant: dict, rows: list[dict]) -> dict:
    full = E.metrics_for_rows(rows)
    oos_rows = [r for r in rows if r.get("cohort") == "oos"]
    oos = E.metrics_for_rows(oos_rows)
    concentration = E.concentration_analysis(rows)
    return {
        "variant": variant["key"], "architecture": variant["architecture"],
        "label": variant["label"], **full,
        "oos_n_trades": oos["n_trades"], "oos_net_usd": oos["net_usd"],
        "oos_expectancy_usd": oos["expectancy_usd"], "oos_expectancy_R": oos["expectancy_R"],
        "oos_profit_factor": oos["profit_factor"], "oos_max_drawdown_usd": oos["max_drawdown_usd"],
        "oos_win_rate": oos["win_rate"],
        "top_1_winner_share_pct": concentration["top_winner_shares"]["top_1"]["share_of_gross_profit_pct"],
        "top_5_winner_share_pct": concentration["top_winner_shares"]["top_5"]["share_of_gross_profit_pct"],
        "top_10_winner_share_pct": concentration["top_winner_shares"]["top_10"]["share_of_gross_profit_pct"],
        "top_20_winner_share_pct": concentration["top_winner_shares"]["top_20"]["share_of_gross_profit_pct"],
        "net_after_top_20_removed_usd": concentration["removals"]["top_20"]["net_usd"],
        "net_after_top_10pct_winners_removed_usd": concentration["removals"]["top_10pct_winners"]["net_usd"],
        "concentration": concentration,
    }


def _target_investigation(rows: list[dict]) -> dict:
    n = len(rows)
    thresholds = {}
    for threshold in E.TARGET_THRESHOLDS_PIPS:
        hits = [r for r in rows if r[f"reached_{threshold}pips"]]
        times = [r[f"minutes_to_{threshold}pips"] for r in hits]
        thresholds[str(threshold)] = {
            "trades_reached": len(hits), "pct_of_all_trades": 100.0 * len(hits) / n if n else None,
            "median_minutes_to_reach": float(np.median(times)) if times else None,
            "mean_minutes_to_reach": float(np.mean(times)) if times else None,
        }
    reached200 = [r for r in rows if r["reached_200pips"]]
    before_sl = [r for r in reached200 if r["tp200_before_sl_conservative"] is True]
    stopped_before = [r for r in rows if r["stopped_before_200"]]
    ambiguous = [r for r in reached200 if r["tp_sl_ambiguous_200"]]
    reversed_after = [r for r in reached200 if r["reached_200_then_reversed"]]
    reversed50 = [r for r in reached200 if r["reached_200_then_reversed_50pips"]]
    times200 = [r["minutes_to_200pips"] for r in reached200]
    giveback = [r["profit_given_back_before_eod_pips"] for r in rows]
    return {
        "n_eligible_trades": n,
        "thresholds": thresholds,
        "reached_200pips": len(reached200),
        "reached_200pips_pct": 100.0 * len(reached200) / n if n else None,
        "tp200_before_sl_conservative": len(before_sl),
        "tp200_before_sl_pct_of_reached_200": 100.0 * len(before_sl) / len(reached200) if reached200 else None,
        "stopped_before_200": len(stopped_before),
        "stopped_before_200_pct_of_all": 100.0 * len(stopped_before) / n if n else None,
        "tp_sl_same_m1_ambiguity": len(ambiguous),
        "tp_sl_same_m1_ambiguity_pct_of_reached_200": 100.0 * len(ambiguous) / len(reached200) if reached200 else None,
        "median_minutes_to_200": float(np.median(times200)) if times200 else None,
        "mean_minutes_to_200": float(np.mean(times200)) if times200 else None,
        "reached_200_then_reversed": len(reversed_after),
        "reached_200_then_reversed_pct_of_reached_200": 100.0 * len(reversed_after) / len(reached200) if reached200 else None,
        "reached_200_then_reversed_50pips": len(reversed50),
        "reached_200_then_reversed_50pips_pct_of_reached_200": 100.0 * len(reversed50) / len(reached200) if reached200 else None,
        "median_mfe_pips": float(np.median([r["mfe_pips"] for r in rows])) if n else None,
        "median_mae_pips": float(np.median([r["mae_pips"] for r in rows])) if n else None,
        "median_profit_given_back_before_eod_pips": float(np.median(giveback)) if n else None,
        "mean_profit_given_back_before_eod_pips": float(np.mean(giveback)) if n else None,
        "definitions": {
            "path": "Hypothetical entry-bar through EOD M1 path, regardless of the exit being tested",
            "reversal": "After the first 200-pip touch, a subsequent M1 close gives back the 200-pip favourable level",
            "reversal_50pips": "After the first 200-pip touch, a subsequent close is at least 50 pips below the running peak close",
            "ambiguous": "The initial stop and 200-pip target are first touched in the same M1 candle; stop-first is used conservatively",
            "holding_time": "Difference between M1 bar-open timestamps; intrabar fill time is unknown",
        },
    }


def _complete_config(exp004: dict, control: dict, entries: list[dict], audit: dict,
                    dataset: dict) -> dict:
    source = exp004["config"]
    return {
        "experiment_id": "EXP005_EXIT_ARCHITECTURE",
        "title": "Experiment 005 — Exit architecture validation for frozen Experiment 004 Short B",
        "research_only": True,
        "source_experiment": {
            "run_results": DEFAULT_EXP004.relative_to(BACKEND_ROOT).as_posix(),
            "control_key": "exp004_b_control",
            "source_config": source,
            "source_dataset_fingerprint": exp004["dataset"]["fingerprint"],
        },
        "frozen_entry": {
            "mode": "exp004_short_b_validation",
            "control_key": control["key"],
            "entry_condition": control["entry_cond"],
            "sim_overrides": control.get("sim_overrides") or {},
            "effective_direction": "short",
            "direction_audit": audit,
            "nw_lookback": source.get("nw_lookback"),
            "nw_relative_weight": source.get("nw_relative_weight"),
            "nw_envelope_multipliers": source.get("nw_envelope_multipliers"),
            "exp002_structure_window": source.get("exp002_structure_window"),
            "exp003_atr_rank_max": source.get("exp003_atr_rank_max"),
            "exp003_atr_rank_window": source.get("exp003_atr_rank_window"),
            "stop": source.get("stop"),
            "ny_session_utc": "13:00 <= signal time < 21:00",
            "one_trade_per_day": True,
            "entry_timing": "signal bar completes; entry at next valid bar open in the same session",
            "entry_after_min": source.get("entry_after_min"),
            "entry_until_min": source.get("entry_until_min"),
            "eod_min": source.get("eod_min"),
            "eod_definition": "Last available M1 bar on the Exp004 Europe/Berlin session date with minute-of-day <= 1395 (23:15); if the feed ends earlier, that last bar is used",
            "timezone": source.get("timezone"),
            "entries_replayed": len(entries),
        },
        "exit_variants": E.EXIT_VARIANTS,
        "exit_definitions": {
            "A": "Initial ATR stop + fixed 200-pip target + EOD",
            "B": "Initial ATR stop + EOD, no target",
            "C": "Initial ATR stop + 1R/2R/3R target + EOD",
            "D": "Initial ATR stop; after 1R or 2R, trail by 0.5R or 1R. Activation is known at M1 close and effective next bar; initial stop remains active; same-bar initial/trailing touches use initial stop conservatively",
            "E": "Initial ATR stop + exit at 30/60/120/240 minutes or EOD, whichever comes first",
            "intrabar": "M1 OHLC cannot order two touches in one candle. Stop-first is conservative and every such event is flagged",
            "time_exit": "Last M1 bar fully inside the requested horizon, matching the existing Lab convention; EOD caps the holding window",
            "path_statistics": "MFE/MAE and target touches use the hypothetical entry-to-EOD path, not the truncated exit path",
        },
        "contract_and_usd": {
            "symbol": "XAUUSD", "price_currency": "USD", "fx_quote_to_usd": E.FX_QUOTE_TO_USD,
            "pip_size_price_units": E.PIP_SIZE, "pip_definition": "1 pip = 0.10 USD/troy oz",
            "tick_size_price_units": 0.01, "contract_size_oz_per_lot": E.CONTRACT_SIZE_OZ,
            "usd_per_0.01_move_per_1_lot": 1.0,
            "contract_caveat": "100 oz/lot is the repository's documented MT5/Deriv convention, not an exchange rule; broker verification required",
            "lot_scenarios": list(E.LOT_SCENARIOS), "fixed_risk_scenarios_usd": list(E.FIXED_RISK_SCENARIOS),
            "initial_capital_for_drawdown_pct_usd": E.INITIAL_CAPITAL_USD,
        },
        "costs": {
            "snapshot_spread_price_units": E.SNAPSHOT_SPREAD_PTS,
            "snapshot_slippage_price_units_per_fill": E.SNAPSHOT_SLIPPAGE_PTS_PER_FILL,
            "roundtrip_formula": "spread + 2 × slippage (half-spread + slippage on each fill)",
            "snapshot_roundtrip_price_units": E.SNAPSHOT_SPREAD_PTS + 2 * E.SNAPSHOT_SLIPPAGE_PTS_PER_FILL,
            "commission_per_lot_roundtrip": None, "swap_per_lot_night": None,
            "commission_verified": False, "swap_verified": False,
            "unverified_cost_treatment": "Commission and swap are excluded from modelled arithmetic, not asserted to be zero; all USD results are estimates until a broker schedule is supplied",
            "cost_sensitivity_multipliers": [1.5, 2.0],
        },
        "splits": {
            "method": "Exp004 chronological unique string-date split: 50% dev / 25% validation / 25% OOS",
            "fractions": source.get("split_fractions"), "embargo_days": source.get("embargo_days"),
            "boundary_embargo_note": "Preserved exactly for comparability: Exp004's purge_boundaries is a no-op for its string dates, yielding 112/56/56 rather than an embargoed split",
            "oos_status": "inspected in Exp004 and inspected again here; not untouched independent confirmation",
        },
        "bootstrap": {"repetitions": E.BOOTSTRAP_REPS, "block_trades": E.BOOTSTRAP_BLOCK,
                      "seed": E.BOOTSTRAP_SEED, "method": "circular moving-block bootstrap"},
        "multiple_testing": {"oos_variant_family": "Bonferroni across 13 variants",
                             "paired_exit_family": "Holm across 12 variants versus EOD-only"},
    }


def _usd_accounting(rows_by_variant: dict[str, list[dict]]) -> dict:
    output = {
        "assumptions": {
            "contract_size_oz_per_lot": E.CONTRACT_SIZE_OZ, "pip_size": E.PIP_SIZE,
            "fx_quote_to_usd": E.FX_QUOTE_TO_USD, "initial_capital_usd": E.INITIAL_CAPITAL_USD,
            "commission": "unverified; excluded from modelled arithmetic",
            "swap": "unverified; excluded from modelled arithmetic",
            "is_estimate": True,
        },
        "variants": {},
    }
    for key, rows in rows_by_variant.items():
        output["variants"][key] = {
            "lot_scenarios": {f"{lots:g}": E.metrics_for_rows(rows, lots=lots) for lots in E.LOT_SCENARIOS},
            "fixed_dollar_risk": {f"{risk:g}": E.metrics_for_rows(rows, risk_usd=risk) for risk in E.FIXED_RISK_SCENARIOS},
        }
    return output


def _flatten_summary(summaries: list[dict]) -> list[dict]:
    fields = [
        "variant", "architecture", "label", "n_trades", "net_usd", "expectancy_usd", "expectancy_R",
        "profit_factor", "max_drawdown_usd", "max_drawdown_pct", "win_rate", "tp_hit_rate", "sl_hit_rate",
        "trailing_stop_rate", "eod_exit_rate", "time_exit_rate", "intrabar_ambiguous_rate", "average_holding_minutes",
        "longest_losing_streak", "oos_n_trades", "oos_net_usd", "oos_expectancy_usd", "oos_expectancy_R",
        "oos_profit_factor", "oos_max_drawdown_usd", "oos_win_rate", "top_1_winner_share_pct",
        "top_5_winner_share_pct", "top_10_winner_share_pct", "top_20_winner_share_pct",
        "net_after_top_20_removed_usd", "net_after_top_10pct_winners_removed_usd",
    ]
    return [{k: row.get(k) for k in fields} for row in summaries]


def _flatten_usd(usd: dict) -> tuple[list[dict], list[dict]]:
    lot_rows, risk_rows = [], []
    for variant, block in usd["variants"].items():
        for scenario, metrics in block["lot_scenarios"].items():
            lot_rows.append({"variant": variant, "scenario": f"{scenario} lots", **metrics})
        for scenario, metrics in block["fixed_dollar_risk"].items():
            risk_rows.append({"variant": variant, "scenario": f"${scenario} risk/trade", **metrics})
    return lot_rows, risk_rows


def _flatten_stats(stats: dict) -> list[dict]:
    rows = []
    for variant, cohorts in stats["cohorts"].items():
        for cohort, block in cohorts.items():
            rows.append({
                "variant": variant, "cohort": cohort, "n": block["n"], "expectancy_R": block["mean"],
                "t_ci95_low": block["t_ci95"][0], "t_ci95_high": block["t_ci95"][1],
                "p_value": block["p_value"], "bonferroni_p_value": block.get("bonferroni_p_value"),
                "bootstrap_ci_low": (block.get("block_bootstrap") or {}).get("ci95", [None, None])[0],
                "bootstrap_ci_high": (block.get("block_bootstrap") or {}).get("ci95", [None, None])[1],
                "bootstrap_p_negative": (block.get("block_bootstrap") or {}).get("p_negative"),
            })
    for variant, block in stats["paired_vs_eod"].items():
        rows.append({
            "variant": variant, "cohort": "paired_vs_EOD", "n": block["n"],
            "expectancy_R": block["mean"], "t_ci95_low": block["t_ci95"][0],
            "t_ci95_high": block["t_ci95"][1], "p_value": block["p_value"],
            "bonferroni_p_value": None, "bootstrap_ci_low": block["block_bootstrap"]["ci95"][0],
            "bootstrap_ci_high": block["block_bootstrap"]["ci95"][1],
            "bootstrap_p_negative": block["block_bootstrap"]["p_negative"],
            "holm_p_value": block["holm_p_value"],
            "paired_usd_per_lot_mean_difference": block["paired_usd_per_lot_mean_difference"],
        })
    return rows


def _make_charts(output_dir: Path, rows_by_variant: dict[str, list[dict]]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    chart_dir = output_dir / "charts"
    chart_dir.mkdir(parents=True, exist_ok=True)
    colors = plt.cm.tab20(np.linspace(0, 1, len(rows_by_variant)))
    fig, ax = plt.subplots(figsize=(13, 7))
    for color, (key, rows) in zip(colors, rows_by_variant.items()):
        values = np.array([r["net_usd_per_lot_snapshot"] for r in rows])
        ax.plot(np.cumsum(values), label=key, color=color, linewidth=1.2)
    ax.axhline(0, color="black", linewidth=0.7)
    ax.set(title="Experiment 005 equity curves — net USD per 1.0 lot", xlabel="Chronological trade",
           ylabel="Cumulative net USD per 1.0 lot")
    ax.legend(fontsize=7, ncol=2)
    fig.tight_layout()
    fig.savefig(chart_dir / "equity_curves.png", dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(13, 7))
    for color, (key, rows) in zip(colors, rows_by_variant.items()):
        values = np.concatenate(([0.0], np.cumsum([r["net_usd_per_lot_snapshot"] for r in rows])))
        dd = np.maximum.accumulate(values) - values
        ax.plot(dd, label=key, color=color, linewidth=1.0)
    ax.set(title="Experiment 005 drawdowns — net USD per 1.0 lot", xlabel="Chronological trade",
           ylabel="Drawdown USD per 1.0 lot")
    ax.legend(fontsize=7, ncol=2)
    fig.tight_layout()
    fig.savefig(chart_dir / "drawdowns.png", dpi=150)
    plt.close(fig)

    sample = next(iter(rows_by_variant.values()))
    fig, ax = plt.subplots(figsize=(9, 6))
    ax.scatter([r["mae_pips"] for r in sample], [r["mfe_pips"] for r in sample],
               c=[1 if r["reached_200pips"] else 0 for r in sample], cmap="coolwarm", alpha=0.65)
    ax.axhline(200, color="black", linestyle="--", linewidth=0.8, label="200 pips")
    ax.set(title="Eligible Short B entries — MFE versus MAE", xlabel="MAE (pips)", ylabel="MFE (pips)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(chart_dir / "mfe_mae.png", dpi=150)
    plt.close(fig)

    investigation = _target_investigation(sample)
    labels = [str(x) for x in E.TARGET_THRESHOLDS_PIPS]
    counts = [investigation["thresholds"][x]["trades_reached"] for x in labels]
    fig, ax = plt.subplots(figsize=(9, 5))
    ax.bar(labels, counts, color="steelblue")
    ax.set(title="First-touch target distribution — eligible Short B entries",
           xlabel="Favourable target reached (pips)", ylabel="Number of trades")
    fig.tight_layout()
    fig.savefig(chart_dir / "target_hit_distribution.png", dpi=150)
    plt.close(fig)


def _fmt_number(value, digits: int = 1) -> str:
    if value is None:
        return "n/a"
    return f"{value:,.{digits}f}"


def _report_value(field: str, value):
    if value is not None and field in {
        "max_drawdown_pct", "win_rate", "tp_hit_rate", "sl_hit_rate",
        "trailing_stop_rate", "eod_exit_rate", "time_exit_rate",
    }:
        return value * 100.0
    return value


def _md_table(headers: list[str], rows: list[list]) -> str:
    def fmt(value):
        if value is None:
            return "—"
        if isinstance(value, float):
            return f"{value:,.3f}"
        return str(value)
    return "\n".join([
        "| " + " | ".join(headers) + " |",
        "|" + "|".join(["---"] * len(headers)) + "|",
        *["| " + " | ".join(fmt(v) for v in row) + " |" for row in rows],
    ])


def _write_report(output_dir: Path, results: dict) -> None:
    summaries = results["summary_metrics"]
    by_key = {r["variant"]: r for r in summaries}
    stats = results["statistical_validation"]
    primary = stats["primary_comparison"]["result"]
    target = results["target_investigation"]
    lines = [
        "# Experiment 005 — Exit architecture validation",
        "",
        "## Scope and evidence status",
        "",
        "This is a research-only comparison of exit architectures using the exact frozen Experiment 004 Short B entry snapshot. "
        "The entry condition, NY UTC session restriction, one-trade-per-day cap, next-bar-open execution, ATR(60) ×2 stop, dataset, and chronological splits were preserved. "
        "Every replayed trade is short. The source Exp004 configuration contains a stale family-level `direction: long`; the short-only mode and control row execute short, and this run explicitly resolves the effective direction to `short` without changing the entry rule.",
        "",
        f"Dataset: {results['dataset']['unique_bars']:,} XAUUSD M1 bars, {results['dataset']['span'][0]} through {results['dataset']['span'][1]}, fingerprint `{results['dataset']['fingerprint']}`. "
        f"The frozen replay matched all {results['entry_audit']['replayed_trades']} stored Exp004 control entries with {len(results['entry_audit']['mismatches'])} mismatches. "
        f"The chronological split audit also matches Exp004: {results['split_audit']['counts']}.",
        "",
        "> OOS was already inspected in Experiment 004 and is inspected again here. It is exploratory, not untouched independent confirmation. "
        "USD figures are estimates: spread and slippage are modelled, while commission and swap are unverified and excluded from the arithmetic rather than asserted to be zero.",
        "",
        "## Primary question: 200-pip TP versus EOD-only",
        "",
    ]
    a, b = by_key["A_200pip_TP"], by_key["B_EOD_only"]
    if primary:
        lines += [
            f"At 1.00 lot under snapshot costs, A makes **${a['net_usd']:,.2f}** versus B at **${b['net_usd']:,.2f}**, a difference of **${a['net_usd'] - b['net_usd']:,.2f}**. "
            f"The paired mean difference is **{primary['mean']:+.3f}R** ({primary['paired_usd_per_lot_mean_difference']:+,.2f} USD/lot per trade), with t 95% CI [{primary['t_ci95'][0]:+.3f}, {primary['t_ci95'][1]:+.3f}]R and Holm-adjusted p={primary['holm_p_value']:.4g}.",
            f"OOS expectancy is A {a['oos_expectancy_R']:+.3f}R (n={a['oos_n_trades']}) versus B {b['oos_expectancy_R']:+.3f}R (n={b['oos_n_trades']}). "
            "A positive paired difference means the fixed target helped in this sample; it does not by itself establish a durable edge.",
        ]
    lines += [
        "",
        "## Consolidated comparison (1.00 lot, snapshot costs)",
        "",
        _md_table(
            ["Metric", "A 200pip", "B EOD", "C 1R", "C 2R", "C 3R", "D trail 1R/0.5R", "D trail 1R/1R", "D trail 2R/0.5R", "D trail 2R/1R", "E 30m", "E 60m", "E 120m", "E 240m"],
            [[metric] + [_report_value(field, by_key[key].get(field)) for key in [
                "A_200pip_TP", "B_EOD_only", "C_1R_TP", "C_2R_TP", "C_3R_TP", "D_trail_after1R_0.5R",
                "D_trail_after1R_1R", "D_trail_after2R_0.5R", "D_trail_after2R_1R", "E_30m", "E_60m", "E_120m", "E_240m"]]
             for metric, field in [
                 ("Trades", "n_trades"), ("Net USD", "net_usd"), ("USD expectancy/trade", "expectancy_usd"),
                 ("Expectancy (R)", "expectancy_R"), ("Profit factor", "profit_factor"),
                 ("Max DD USD", "max_drawdown_usd"), ("Max DD %", "max_drawdown_pct"), ("Win rate", "win_rate"),
                 ("TP hit rate", "tp_hit_rate"), ("SL hit rate", "sl_hit_rate"), ("Avg holding min", "average_holding_minutes"),
                 ("Top-1 winner share %", "top_1_winner_share_pct")]],
        ),
        "",
        "SL hit rate means the initial ATR stop. Trailing-stop exits are reported separately in `summary_metrics.csv` and the trade CSVs. "
        "Drawdown percentage uses a fixed $10,000 starting account and peak-to-trough equity, including the initial capital peak. "
        "Rates in this table are percentages; the JSON/CSV rate fields retain fractional units. "
        "EOD preserves Exp004's Europe/Berlin session-date/minute-1395 rule and uses the last available bar if the feed ends earlier. "
        "USD-per-lot and R rankings can differ because ATR stop distances vary across trades.",
        "",
        "## 200-pip target investigation",
        "",
        f"Of {target['n_eligible_trades']} eligible entries, {target['reached_200pips']} ({target['reached_200pips_pct']:.1f}%) reached +200 pips on the hypothetical entry-to-EOD path. "
        f"The 200-pip target was reached before the initial stop in {target['tp200_before_sl_conservative']} cases ({_fmt_number(target['tp200_before_sl_pct_of_reached_200'])}% of those reaching 200). "
        f"{target['stopped_before_200']} trades ({_fmt_number(target['stopped_before_200_pct_of_all'])}% of all) were stopped before reaching 200. "
        f"Same-M1-candle TP/SL ambiguity affects {target['tp_sl_same_m1_ambiguity']} reaching trades; stop-first was used conservatively.",
        "",
        _md_table(["Target (pips)", "Trades reached", "% of all", "Median minutes"], [
            [threshold, block["trades_reached"], block["pct_of_all_trades"], block["median_minutes_to_reach"]]
            for threshold, block in target["thresholds"].items()]),
        "",
        f"Among trades reaching 200 pips, {_fmt_number(target['reached_200_then_reversed_pct_of_reached_200'])}% subsequently gave back the 200-pip level and "
        f"{_fmt_number(target['reached_200_then_reversed_50pips_pct_of_reached_200'])}% gave back at least 50 pips from their running peak close. "
        f"Median time to 200 pips was {_fmt_number(target['median_minutes_to_200'])} minutes; median MFE/MAE was {_fmt_number(target['median_mfe_pips'])}/{_fmt_number(target['median_mae_pips'])} pips. "
        f"Median profit given back before EOD was {_fmt_number(target['median_profit_given_back_before_eod_pips'])} pips. These path statistics are hypothetical and can include movement after a stop or target would have exited the trade.",
        "",
        "## Profit concentration and robustness",
        "",
        _md_table(["Variant", "Top 1 winner %", "Top 5 winner %", "Net after top 20", "Net after top 10% winners", "OOS expectancy R"],
                  [[r["variant"], r["top_1_winner_share_pct"], r["top_5_winner_share_pct"],
                    r["net_after_top_20_removed_usd"], r["net_after_top_10pct_winners_removed_usd"], r["oos_expectancy_R"]] for r in summaries]),
        "",
        "The removal tables in `summary_metrics.json` also remove the top 1, 5 and 10 winners and the top 1% of winners, and recompute expectancy, profit factor and drawdown. "
        "A fixed 200-pip target can reduce dependence on a few runners only if its concentration shares and post-removal results are better than EOD-only; the table should be read directly rather than assumed.",
        "",
        "## USD sizing and costs",
        "",
        "Contract conversion: 1 pip = 0.10 USD/oz; 1.00 lot = 100 oz; 1 pip = $10 per 1.00 lot; 200 pips = $2,000 gross per 1.00 lot before costs. "
        "Lot scenarios are linear: 0.01, 0.05, 0.10, 0.50 and 1.00 lot. Fixed-risk scenarios set lots = risk / (ATR stop distance × 100), so a full initial stop loses the selected risk before transaction costs.",
        "",
        _md_table(["Variant", "$10 risk net", "$25 risk net", "$50 risk net", "$100 risk net", "$50 risk expectancy", "$50 risk max DD"],
                  [[key, *[results["usd_accounting"]["variants"][key]["fixed_dollar_risk"][risk]["net_usd"] for risk in ("10", "25", "50", "100")],
                    results["usd_accounting"]["variants"][key]["fixed_dollar_risk"]["50"]["expectancy_usd"],
                    results["usd_accounting"]["variants"][key]["fixed_dollar_risk"]["50"]["max_drawdown_usd"]] for key in by_key]),
        "",
        f"In plain dollars at **$50 risk per trade**, A/B/E_240m net **${results['usd_accounting']['variants']['A_200pip_TP']['fixed_dollar_risk']['50']['net_usd']:,.2f} / ${results['usd_accounting']['variants']['B_EOD_only']['fixed_dollar_risk']['50']['net_usd']:,.2f} / ${results['usd_accounting']['variants']['E_240m']['fixed_dollar_risk']['50']['net_usd']:,.2f}**, with expectancies of **${results['usd_accounting']['variants']['A_200pip_TP']['fixed_dollar_risk']['50']['expectancy_usd']:,.2f} / ${results['usd_accounting']['variants']['B_EOD_only']['fixed_dollar_risk']['50']['expectancy_usd']:,.2f} / ${results['usd_accounting']['variants']['E_240m']['fixed_dollar_risk']['50']['expectancy_usd']:,.2f} per trade**. Their maximum drawdowns are **${results['usd_accounting']['variants']['A_200pip_TP']['fixed_dollar_risk']['50']['max_drawdown_usd']:,.2f} / ${results['usd_accounting']['variants']['B_EOD_only']['fixed_dollar_risk']['50']['max_drawdown_usd']:,.2f} / ${results['usd_accounting']['variants']['E_240m']['fixed_dollar_risk']['50']['max_drawdown_usd']:,.2f}**.",
        "",
        "Complete lot and fixed-risk metrics—including expectancy, profit factor, drawdown USD/%; losing streak; holding time; trade count; and TP/SL/EOD rates—are in `usd_lot_scenarios.csv`, `usd_fixed_risk_scenarios.csv`, and `usd_accounting.json`.",
        "",
        "## Statistical and regime results",
        "",
        "`statistical_tests.csv` contains dev/validation/OOS/full expectancy, t intervals, circular block-bootstrap intervals, OOS Bonferroni corrections, and paired Holm corrections versus EOD-only. "
        "`regime_metrics.csv` contains descriptive high/low volatility, trending/ranging, bullish/bearish HTF, UTC session/NY bucket, monthly and yearly results. No exit parameter was optimised separately by regime.",
        "",
        "Higher-cost sensitivity multiplies the modelled spread+slippage round trip by 1.5 and 2.0. It does not hide unknown commission or swap; those remain additional unmodelled costs.",
        "",
        "## Decision",
        "",
    ]
    positive_robust = []
    for row in summaries:
        key = row["variant"]
        stressed = results["statistical_validation"]["cost_sensitivity"][key]["x2"]["full"]
        if stressed["net_usd"] > 0 and row["net_after_top_10pct_winners_removed_usd"] > 0 and row["oos_expectancy_R"] > 0:
            positive_robust.append(key)
    best_full = max(summaries, key=lambda row: row["net_usd"])
    best_oos = max(summaries, key=lambda row: row["oos_expectancy_R"] if row["oos_expectancy_R"] is not None else float("-inf"))
    positive_2x = [row["variant"] for row in summaries
                   if results["statistical_validation"]["cost_sensitivity"][row["variant"]]["x2"]["full"]["net_usd"] > 0]
    top20_survivors = [row["variant"] for row in summaries if row["net_after_top_20_removed_usd"] > 0]
    candidate_keys = ["A_200pip_TP", "B_EOD_only", "E_240m"]
    candidate_rows = []
    for key in candidate_keys:
        row = by_key[key]
        candidate_rows.append([
            key, row["net_usd"], row["oos_expectancy_R"], row["profit_factor"],
            row["max_drawdown_usd"], row["net_after_top_10pct_winners_removed_usd"],
            results["statistical_validation"]["cost_sensitivity"][key]["x2"]["full"]["net_usd"],
        ])
    regime_lookup = {(row["variant"], row["dimension"], row["regime"]): row
                     for row in results["regime_analysis"]}
    regime_rows = []
    for key in candidate_keys:
        for dimension, regimes in (("volatility", ("high", "low")),
                                   ("trend", ("trending", "ranging")),
                                   ("htf_bias", ("bearish", "bullish"))):
            for regime in regimes:
                row = regime_lookup.get((key, dimension, regime))
                if row:
                    regime_rows.append([key, dimension, regime, row["n_trades"],
                                        row["net_usd_per_lot"], row["expectancy_R"]])
    lines += [
        "### 1. Does the fixed 200-pip TP beat EOD-only?",
        "",
        f"**No in this sample.** A trails B by **${b['net_usd'] - a['net_usd']:,.2f} per 1.00 lot** over the full ledger and by **{primary['mean']:+.3f}R** per paired trade. "
        f"The paired t interval is [{primary['t_ci95'][0]:+.3f}, {primary['t_ci95'][1]:+.3f}]R and the Holm-adjusted p-value is {primary['holm_p_value']:.4g}; this is not statistically significant evidence for A.",
        "",
        "### 2. Does it improve consistency or merely cut runners short?",
        "",
        f"It improves two consistency measures: A's largest-winner share is **{a['top_1_winner_share_pct']:.2f}%** versus B's **{b['top_1_winner_share_pct']:.2f}%**, and A's maximum drawdown is **${a['max_drawdown_usd']:,.2f}** versus **${b['max_drawdown_usd']:,.2f}**. "
        f"After removing the top 10% of winners, A retains **${a['net_after_top_10pct_winners_removed_usd']:,.2f}** versus B's **${b['net_after_top_10pct_winners_removed_usd']:,.2f}**. "
        f"But A also gives up **${b['net_usd'] - a['net_usd']:,.2f}** of total full-sample profit and has lower OOS expectancy ({a['oos_expectancy_R']:+.3f}R versus {b['oos_expectancy_R']:+.3f}R). "
        f"The path data show why: {target['reached_200pips']} trades reached 200 pips, but only {target['tp200_before_sl_conservative']} reached it before the stop; {target['reached_200_then_reversed']} of the 200-pip hits subsequently gave back that level. "
        "So the target reduces dependence on a few runners, but in this ledger it cuts off more profitable continuation than it saves.",
        "",
        "### 3. Which architecture has the strongest risk-adjusted performance?",
        "",
        f"There is no statistically corrected single winner. Descriptively, **{best_full['variant']}** has the highest full-sample net USD and profit factor, while **{best_oos['variant']}** has the highest OOS expectancy. "
        "The comparison below keeps those claims separate; fixed-risk results use a different position-size weighting and are not interchangeable with 1.00-lot results.",
        "",
        _md_table(["Variant", "Full net USD/lot", "OOS expectancy R", "Profit factor", "Max DD USD/lot", "Net after top 10% winners", "Net at 2× costs"], candidate_rows),
        "",
        "All paired alternatives versus EOD-only have Holm-adjusted p=1.0 in this run, and the OOS Bonferroni family does not establish a significant winner. E_240m is therefore an exploratory OOS candidate, not a proven improvement over B.",
        "",
        "### 4. Do results survive costs and exceptional-winner removal?",
        "",
        f"At 2× modelled spread+slippage, the positive full-sample variants are: {', '.join(positive_2x) if positive_2x else 'none'}. "
        f"After also requiring positive net after removing the top 10% of winners and positive OOS expectancy, the surviving variants are: {', '.join(positive_robust) if positive_robust else 'none'}. "
        f"After removing the top 20 winners, the positive variants are: {', '.join(top20_survivors) if top20_survivors else 'none'}. "
        "Thus the result is not robust to every reasonable definition of exceptional-winner dependence. Unknown commission and swap would reduce these figures further.",
        "",
        "### 5. Is prospective paper trading justified?",
        "",
        "**At most, yes as a new prospective validation experiment—not as confirmation and not for live deployment.** If a paper-trading step is desired, pre-register B_EOD_only and E_240m as separate candidates, keep A_200pip_TP as the benchmark, record every eligible and blocked signal, and supply verified commission/swap before evaluating live risk. "
        "The current OOS window was already inspected and no parameter should be tuned on it.",
        "",
        "### Descriptive regime read (not optimised)",
        "",
        _md_table(["Variant", "Dimension", "Regime", "Trades", "Net USD/lot", "Expectancy R"], regime_rows),
        "",
        "Monthly and yearly breakdowns, NY buckets, and OOS regime columns are in `regime_metrics.csv`. These are descriptive associations, not separately optimised exit rules.",
        "",
        "## Deliverables and reproduction",
        "",
        "- `config.json`: complete frozen entry, exit, contract, cost, split and bootstrap configuration.",
        "- `trades/`: one trade-level CSV per exit variant plus `trades_all_variants.csv`.",
        "- `summary_metrics.csv/.json`, `statistical_tests.csv/.json`, `usd_accounting.json`, `regime_metrics.csv`, and `target_investigation.json`.",
        "- `charts/`: equity curves, drawdowns, MFE/MAE and target-hit distribution.",
        "- `manifest.json`: file hashes and deterministic result fingerprint.",
        "",
        "Run from the repository root with the backend virtual environment and `PYTHONPATH=mean-reversion-bot/backend`: "
        "`python mean-reversion-bot/backend/scripts/run_exp005_exit_architecture.py`.",
        "",
    ]
    (output_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")


def run(output_dir: Path, make_charts: bool = True) -> dict:
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    exp004 = json.loads(DEFAULT_EXP004.read_text(encoding="utf-8"))
    source_config = exp004["config"]
    records = E.load_xauusd_records(DEFAULT_DB)
    print(f"loaded {len(records):,} bars", flush=True)
    df, duplicates = SIM.prepare_frame(records, source_config.get("timezone", "Europe/Berlin"))
    print(f"prepared frame: {len(df):,} bars", flush=True)
    variants, _ = F.luxalgo_variants(source_config, 60)
    control = next(v for v in variants if v["key"] == "exp004_b_control")
    events, _, warnings = E.replay_frozen_entries(df, source_config, control)
    print(f"replayed {len(events)} frozen entries", flush=True)
    entries = E.entries_from_events(df, events, source_config)
    audit = E.audit_against_exp004(entries, exp004)
    if not audit["passed"]:
        raise RuntimeError(f"Frozen entry replay mismatch: {audit['mismatches'][:2]}")
    fingerprint = dataset_fingerprint("XAUUSD", 60, records)
    if fingerprint != exp004["dataset"]["fingerprint"]:
        raise RuntimeError(f"Dataset fingerprint changed: {fingerprint} != {exp004['dataset']['fingerprint']}")
    dataset = {
        "symbol": "XAUUSD", "timeframe_seconds": 60, "unique_bars": len(df),
        "duplicates_removed": duplicates, "span": [str(df["ts"].min()), str(df["ts"].max())],
        "fingerprint": fingerprint, "source": "backend/data/local.db candles; exact Exp004 span",
        "query": "XAUUSD, timeframe=60, 2024-12-01 23:00:00 inclusive to 2026-11-23 00:00:00 exclusive",
        "provider": "unlabelled composite; price type unknown", "series_warnings": warnings,
    }
    rows_by_variant = {}
    for variant in E.EXIT_VARIANTS:
        rows_by_variant[variant["key"]] = E.make_trade_rows(df, entries, variant)
        print(f"simulated {variant['key']}", flush=True)
    stats = E.statistical_validation(rows_by_variant, entries, source_config)
    split_counts = {cohort: sum(1 for row in rows_by_variant["A_200pip_TP"] if row["cohort"] == cohort)
                    for cohort in ("dev", "val", "oos")}
    expected_split = next(v for v in exp004["variants"] if v["key"] == "exp004_b_control")["cohort_summary"]["split_sizes"]
    split_audit = {"counts": split_counts, "expected_exp004": expected_split,
                   "passed": split_counts == expected_split}
    if not split_audit["passed"]:
        raise RuntimeError(f"Chronological split mismatch: {split_audit}")
    print("computed statistical validation; split audit passed", flush=True)
    E.add_regimes(df, rows_by_variant)
    print("added causal regimes", flush=True)
    summaries = [_metrics_row(v, rows_by_variant[v["key"]]) for v in E.EXIT_VARIANTS]
    usd = _usd_accounting(rows_by_variant)
    regimes = E.regime_analysis(rows_by_variant)
    print("computed summaries and USD/regime tables", flush=True)
    target = _target_investigation(rows_by_variant["A_200pip_TP"])
    complete_config = _complete_config(exp004, control, entries, audit, dataset)
    complete_config["config_fingerprint"] = config_fingerprint(complete_config)
    results = {
        "meta": {
            "experiment_id": "EXP005_EXIT_ARCHITECTURE",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "research_only": True, "seed": E.BOOTSTRAP_SEED,
            "source_exp004_run": DEFAULT_EXP004.relative_to(BACKEND_ROOT).as_posix(),
        },
        "config": complete_config, "dataset": dataset, "entry_audit": audit, "split_audit": split_audit,
        "target_investigation": target, "summary_metrics": summaries,
        "statistical_validation": stats, "usd_accounting": usd, "regime_analysis": regimes,
    }
    # Persist configuration and machine-readable results first.
    _write_json(output_dir / "config.json", complete_config)
    _write_json(output_dir / "results.json", results)
    _write_json(output_dir / "summary_metrics.json", summaries)
    _write_json(output_dir / "statistical_tests.json", stats)
    _write_json(output_dir / "usd_accounting.json", usd)
    _write_json(output_dir / "target_investigation.json", target)
    _write_csv(output_dir / "summary_metrics.csv", _flatten_summary(summaries))
    _write_csv(output_dir / "regime_metrics.csv", regimes)
    lot_rows, risk_rows = _flatten_usd(usd)
    _write_csv(output_dir / "usd_lot_scenarios.csv", lot_rows)
    _write_csv(output_dir / "usd_fixed_risk_scenarios.csv", risk_rows)
    _write_csv(output_dir / "statistical_tests.csv", _flatten_stats(stats))
    threshold_rows = []
    for threshold, block in target["thresholds"].items():
        threshold_rows.append({"target_pips": threshold, **block})
    _write_csv(output_dir / "target_hit_distribution.csv", threshold_rows)
    trade_dir = output_dir / "trades"
    all_rows = []
    for key, rows in rows_by_variant.items():
        _write_csv(trade_dir / f"{key}.csv", rows)
        all_rows.extend(rows)
    _write_csv(trade_dir / "trades_all_variants.csv", all_rows)
    if make_charts:
        _make_charts(output_dir, rows_by_variant)
    _write_report(output_dir, results)
    # Hash the result content without its wall-clock timestamp for reproducibility.
    content = dict(results)
    content["meta"] = {k: v for k, v in results["meta"].items() if k != "created_at"}
    canonical = json.dumps(E.json_safe(content), sort_keys=True, separators=(",", ":"), allow_nan=False)
    result_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    manifest = {
        "experiment_id": "EXP005_EXIT_ARCHITECTURE", "results_content_sha256": result_hash,
        "dataset_fingerprint": fingerprint, "config_fingerprint": complete_config["config_fingerprint"],
        "entry_replay_passed": audit["passed"], "files": {},
    }
    for path in sorted(output_dir.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            manifest["files"][path.relative_to(output_dir).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    _write_json(output_dir / "manifest.json", manifest)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--no-charts", action="store_true")
    args = parser.parse_args()
    results = run(args.output_dir, make_charts=not args.no_charts)
    print(f"Wrote Experiment 005 outputs to {Path(args.output_dir).resolve()}")
    for row in results["summary_metrics"]:
        print(f"{row['variant']}: n={row['n_trades']} net=${row['net_usd']:,.2f}/lot "
              f"OOS={row['oos_expectancy_R']:+.3f}R")


if __name__ == "__main__":
    main()
