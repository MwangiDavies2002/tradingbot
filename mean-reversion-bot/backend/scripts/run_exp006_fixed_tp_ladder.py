#!/usr/bin/env python3
"""Run and persist the Experiment 006 fixed take-profit ladder.

Example (from the repository root):
  PYTHONPATH=mean-reversion-bot/backend \
    mean-reversion-bot/backend/.venv/Scripts/python.exe \
    mean-reversion-bot/backend/scripts/run_exp006_fixed_tp_ladder.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from app.quant.lab import exp005_exit as E
from app.quant.lab import exp006_tp_ladder as L
from app.quant.lab import families as F
from app.quant.lab import simulation as SIM
from app.quant.lab.metadata import config_fingerprint, dataset_fingerprint

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXP004 = BACKEND_ROOT / "data/bench/lab/runs/lab_XAUUSD_20261228_150703_290e4f/results.json"
DEFAULT_EXP005 = BACKEND_ROOT / "experiments/exp005_exit_architecture"
DEFAULT_DB = BACKEND_ROOT / "data/local.db"
DEFAULT_OUTPUT = BACKEND_ROOT / "experiments/exp006_fixed_tp_ladder"


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(L.json_safe(value), indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(path, index=False)


def _complete_config(exp004: dict, control: dict, entries: list[dict], audit: dict,
                     dataset: dict) -> dict:
    source = exp004["config"]
    return {
        "experiment_id": "EXP006_FIXED_TP_LADDER",
        "title": "Experiment 006 — Fixed take-profit ladder for frozen Experiment 004 Short B",
        "research_only": True,
        "source_experiment": {
            "run_results": DEFAULT_EXP004.relative_to(BACKEND_ROOT).as_posix(),
            "control_key": "exp004_b_control", "source_config": source,
            "source_dataset_fingerprint": exp004["dataset"]["fingerprint"],
        },
        "frozen_entry": {
            "mode": "exp004_short_b_validation", "control_key": control["key"],
            "entry_condition": control["entry_cond"],
            "sim_overrides": control.get("sim_overrides") or {},
            "effective_direction": "short", "direction_audit": audit,
            "nw_lookback": source.get("nw_lookback"),
            "nw_relative_weight": source.get("nw_relative_weight"),
            "nw_envelope_multipliers": source.get("nw_envelope_multipliers"),
            "exp002_structure_window": source.get("exp002_structure_window"),
            "exp003_atr_rank_max": source.get("exp003_atr_rank_max"),
            "exp003_atr_rank_window": source.get("exp003_atr_rank_window"),
            "stop": source.get("stop"), "ny_session_utc": "13:00 <= signal time < 21:00",
            "one_trade_per_day": True,
            "entry_timing": "signal bar completes; entry at next valid bar open in the same session",
            "entry_after_min": source.get("entry_after_min"),
            "entry_until_min": source.get("entry_until_min"),
            "eod_min": source.get("eod_min"),
            "eod_definition": "Last available M1 bar on the Exp004 Europe/Berlin session date with minute-of-day <= 1395 (23:15); if the feed ends earlier, that last bar is used",
            "timezone": source.get("timezone"), "entries_replayed": len(entries),
        },
        "target_ladder_pips": list(L.TP_LEVELS), "variants": L.VARIANTS,
        "exit_definitions": {
            "fixed_target": "Close the entire short position at entry price − target pips × 0.10; original ATR(60) ×2 stop remains active; EOD close if neither is reached",
            "eod_benchmark": "Original ATR stop and EOD close, with no fixed target",
            "intrabar": "M1 OHLC cannot order two touches in one candle; stop-first is conservative and every such event is flagged",
            "path_touch": "Path-reached counts use the hypothetical entry-to-EOD low/high path; TP-before-SL counts use conservative first-touch ordering",
            "partial_profit_taking": "Not replaced or rerun by this ladder; existing implementation and tests are preserved",
            "conditional_exits": "Not replaced or rerun by this ladder; existing implementation and tests are preserved",
        },
        "contract_and_usd": {
            "symbol": "XAUUSD", "price_currency": "USD", "fx_quote_to_usd": E.FX_QUOTE_TO_USD,
            "pip_size_price_units": E.PIP_SIZE, "pip_definition": "1 pip = 0.10 USD/troy oz",
            "tick_size_price_units": 0.01, "contract_size_oz_per_lot": E.CONTRACT_SIZE_OZ,
            "usd_per_0.01_move_per_1_lot": 1.0,
            "contract_caveat": "100 oz/lot is the repository's documented MT5/Deriv convention, not an exchange rule; broker verification required",
            "lot_scenarios": list(L.LOT_SCENARIOS),
            "fixed_risk_scenarios_usd": list(L.FIXED_RISK_SCENARIOS),
            "initial_capital_for_drawdown_pct_usd": E.INITIAL_CAPITAL_USD,
        },
        "costs": {
            "snapshot_spread_price_units": E.SNAPSHOT_SPREAD_PTS,
            "snapshot_slippage_price_units_per_fill": E.SNAPSHOT_SLIPPAGE_PTS_PER_FILL,
            "roundtrip_formula": "spread + 2 × slippage (half-spread + slippage on each fill)",
            "snapshot_roundtrip_price_units": E.SNAPSHOT_SPREAD_PTS + 2 * E.SNAPSHOT_SLIPPAGE_PTS_PER_FILL,
            "commission_per_lot_roundtrip": None, "swap_per_lot_night": None,
            "commission_verified": False, "swap_verified": False,
            "unverified_cost_treatment": "Commission and swap are excluded from modelled arithmetic, not asserted to be zero; USD results are estimates until a broker schedule is supplied",
            "cost_sensitivity_multipliers": list(L.COST_MULTIPLIERS),
        },
        "splits": {
            "method": "Exp004 chronological unique string-date split: 50% dev / 25% validation / 25% OOS",
            "fractions": source.get("split_fractions"), "embargo_days": source.get("embargo_days"),
            "boundary_embargo_note": "Preserved exactly for comparability: Exp004's purge_boundaries is a no-op for its string dates, yielding 112/56/56 rather than an embargoed split",
            "oos_status": "inspected in Exp004 and inspected again here; not untouched independent confirmation",
        },
        "bootstrap": {"repetitions": E.BOOTSTRAP_REPS, "block_trades": E.BOOTSTRAP_BLOCK,
                      "seed": E.BOOTSTRAP_SEED, "method": "circular moving-block bootstrap"},
        "multiple_testing": {
            "oos_zero": "Bonferroni across eight fixed-target variants",
            "paired_vs_eod": "Holm across eight fixed-target variants versus EOD-only",
            "paired_vs_200": "Holm across the other seven targets versus the 200-pip target",
        },
        "preservation": {
            "existing_experiment_006_tests": "Untouched; no dedicated Exp006 files were present in this checkout",
            "supply_demand_partial_tp_and_break_even_tests": "Untouched",
            "ladder_scope": "Full-position fixed targets plus EOD-only benchmark only",
        },
    }


def _ledger_match(rows: list[dict], old_path: Path) -> dict:
    if not old_path.exists():
        return {"available": False, "passed": None, "mismatches": []}
    old = pd.read_csv(old_path).to_dict(orient="records")
    mismatches = []
    if len(old) != len(rows):
        mismatches.append({"field": "count", "old": len(old), "new": len(rows)})
    for i, (before, after) in enumerate(zip(old, rows)):
        checks = {
            "entry_ts": str(before["entry_ts"]) == str(after["entry_ts"]),
            "exit_ts": str(before["exit_ts"]) == str(after["exit_ts"]),
            "exit_px": math.isclose(float(before["exit_px"]), float(after["exit_px"]), abs_tol=1e-8),
            "net_R_snapshot": math.isclose(float(before["net_R_snapshot"]), float(after["net_R_snapshot"]), abs_tol=1e-8),
            "net_usd_per_lot_snapshot": math.isclose(
                float(before["net_usd_per_lot_snapshot"]), float(after["net_usd_per_lot_snapshot"]), abs_tol=1e-6),
        }
        if not all(checks.values()):
            mismatches.append({"index": i, "checks": checks})
    return {"available": True, "passed": not mismatches, "old_rows": len(old),
            "new_rows": len(rows), "mismatches": mismatches[:20]}


def _flatten_summary(summaries: list[dict]) -> list[dict]:
    fields = [
        "variant", "architecture", "label", "target_pips", "n_trades", "net_usd",
        "expectancy_usd", "expectancy_R", "profit_factor", "max_drawdown_usd",
        "max_drawdown_pct", "win_rate", "tp_hit_rate", "sl_hit_rate", "eod_exit_rate",
        "tp_hit_count", "sl_hit_count", "eod_exit_count", "target_path_reached",
        "target_path_reached_pct", "tp_before_sl", "tp_before_sl_pct",
        "target_sl_ambiguous", "target_sl_ambiguous_pct", "average_holding_minutes",
        "median_holding_minutes", "median_minutes_to_target", "longest_losing_streak",
        "oos_n_trades", "oos_net_usd", "oos_expectancy_usd", "oos_expectancy_R",
        "oos_profit_factor", "oos_max_drawdown_usd", "oos_max_drawdown_pct", "oos_win_rate",
        "net_usd_x1.5", "expectancy_R_x1.5", "oos_expectancy_R_x1.5",
        "net_usd_x2", "expectancy_R_x2", "oos_expectancy_R_x2",
        "top_1_winner_share_pct", "top_5_winner_share_pct", "top_10_winner_share_pct",
        "top_20_winner_share_pct", "top_10pct_winner_share_pct",
        "net_after_top_1_removed_usd", "net_after_top_5_removed_usd",
        "net_after_top_10_removed_usd", "net_after_top_20_removed_usd",
        "net_after_top_10pct_winners_removed_usd",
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
                "variant": variant, "cohort": cohort, "comparison": "versus_zero", "n": block["n"],
                "expectancy_R": block["mean"], "t_ci95_low": block["t_ci95"][0],
                "t_ci95_high": block["t_ci95"][1], "p_value": block["p_value"],
                "bonferroni_p_value": block.get("bonferroni_p_value"),
                "bootstrap_ci_low": (block.get("block_bootstrap") or {}).get("ci95", [None, None])[0],
                "bootstrap_ci_high": (block.get("block_bootstrap") or {}).get("ci95", [None, None])[1],
                "bootstrap_p_negative": (block.get("block_bootstrap") or {}).get("p_negative"),
            })
    for family in ("paired_vs_eod", "paired_vs_200"):
        for variant, block in stats[family].items():
            rows.append({
                "variant": variant, "cohort": "full", "comparison": family, "n": block["n"],
                "expectancy_R": block["mean"], "t_ci95_low": block["t_ci95"][0],
                "t_ci95_high": block["t_ci95"][1], "p_value": block["p_value"],
                "holm_p_value": block["holm_p_value"],
                "bootstrap_ci_low": block["block_bootstrap"]["ci95"][0],
                "bootstrap_ci_high": block["block_bootstrap"]["ci95"][1],
                "bootstrap_p_negative": block["block_bootstrap"]["p_negative"],
                "paired_usd_per_lot_mean_difference": block["paired_usd_per_lot_mean_difference"],
                "dev_paired_mean_R": block["by_cohort"]["dev"]["mean"],
                "val_paired_mean_R": block["by_cohort"]["val"]["mean"],
                "oos_paired_mean_R": block["by_cohort"]["oos"]["mean"],
            })
    return rows


def _flatten_cost(stats: dict) -> list[dict]:
    rows = []
    for variant, block in stats["cost_sensitivity"].items():
        for multiplier, scopes in block.items():
            for scope in ("full", "oos"):
                metrics = scopes[scope]
                rows.append({
                    "variant": variant, "cost_multiplier": multiplier, "cohort": scope,
                    "n_trades": metrics["n_trades"], "net_usd": metrics["net_usd"],
                    "expectancy_usd": metrics["expectancy_usd"], "expectancy_R": metrics["expectancy_R"],
                    "profit_factor": metrics["profit_factor"], "max_drawdown_usd": metrics["max_drawdown_usd"],
                    "max_drawdown_pct": metrics["max_drawdown_pct"],
                })
    return rows


def _flatten_concentration(summaries: list[dict]) -> list[dict]:
    rows = []
    for summary in summaries:
        for name, block in summary["concentration"]["removals"].items():
            rows.append({
                "variant": summary["variant"], "removal": name, "removed": block["removed"],
                "n_remaining": block["n_trades"], "net_usd": block["net_usd"],
                "expectancy_usd": block["expectancy_usd"], "expectancy_R": block["expectancy_R"],
                "profit_factor": block["profit_factor"], "max_drawdown_usd": block["max_drawdown_usd"],
                "max_drawdown_pct": block["max_drawdown_pct"],
            })
    return rows


def _final_comparison(summaries: list[dict]) -> list[dict]:
    rows = []
    for row in summaries:
        if row["target_pips"] is None:
            continue
        rows.append({
            "tp_level_pips": row["target_pips"], "trades_reaching_tp": row["tp_hit_count"],
            "tp_hit_rate": row["tp_hit_rate"], "net_usd_per_lot": row["net_usd"],
            "usd_expectancy_per_trade": row["expectancy_usd"], "expectancy_R": row["expectancy_R"],
            "profit_factor": row["profit_factor"], "max_drawdown_usd": row["max_drawdown_usd"],
            "oos_expectancy_R": row["oos_expectancy_R"],
            "path_target_reached": row["target_path_reached"],
            "path_target_reached_pct": row["target_path_reached_pct"],
            "tp_before_sl": row["tp_before_sl"], "tp_before_sl_pct": row["tp_before_sl_pct"],
        })
    return rows


def _answers(summaries: list[dict], stats: dict) -> dict:
    targets = [r for r in summaries if r["target_pips"] is not None]

    def best(field: str, reverse: bool = True):
        candidates = [r for r in targets if r.get(field) is not None]
        if not candidates:
            return None
        row = (max if reverse else min)(candidates, key=lambda r: r[field])
        return {"variant": row["variant"], "value": row[field]}

    ordered = sorted(targets, key=lambda r: r["target_pips"])
    drops = []
    for previous, current in zip(ordered, ordered[1:]):
        drops.append({
            "from_pips": previous["target_pips"], "to_pips": current["target_pips"],
            "percentage_point_drop": previous["target_path_reached_pct"] - current["target_path_reached_pct"],
            "from_path_hit_pct": previous["target_path_reached_pct"],
            "to_path_hit_pct": current["target_path_reached_pct"],
        })
    largest_drop = max(drops, key=lambda r: r["percentage_point_drop"]) if drops else None
    x = np.asarray([r["target_pips"] for r in ordered], dtype=float)
    net = np.asarray([r["net_usd"] for r in ordered], dtype=float)
    holding = np.asarray([r["average_holding_minutes"] for r in ordered], dtype=float)
    correlations = {}
    for name, values in (("net_usd", net), ("average_holding_minutes", holding)):
        correlations[name] = (float(np.corrcoef(x, values)[0, 1])
                              if len(x) > 1 and np.std(x) > 0 and np.std(values) > 0 else None)
    consistent = []
    for row in targets:
        paired = stats["paired_vs_eod"][row["variant"]]
        cohort_means = [paired["by_cohort"][c]["mean"] for c in ("dev", "val", "oos")]
        if all(v is not None and v > 0 for v in cohort_means):
            consistent.append({
                "variant": row["variant"], "dev_paired_mean_R": cohort_means[0],
                "val_paired_mean_R": cohort_means[1], "oos_paired_mean_R": cohort_means[2],
                "full_paired_holm_p": paired["holm_p_value"],
            })
    least_dependent = min(
        (r for r in targets if r.get("top_10pct_winner_share_pct") is not None),
        key=lambda r: r["top_10pct_winner_share_pct"], default=None,
    )
    return {
        "highest_net_profit": best("net_usd"),
        "highest_usd_expectancy": best("expectancy_usd"),
        "highest_expectancy_R": best("expectancy_R"),
        "highest_profit_factor": best("profit_factor"),
        "lowest_max_drawdown_usd": best("max_drawdown_usd", reverse=False),
        "largest_adjacent_target_hit_drop": largest_drop,
        "target_correlations": correlations,
        "least_exceptional_winner_dependent": (
            None if least_dependent is None else {
                "variant": least_dependent["variant"],
                "top_10pct_winner_share_pct": least_dependent["top_10pct_winner_share_pct"],
                "net_after_top_10pct_winners_removed_usd": least_dependent["net_after_top_10pct_winners_removed_usd"],
            }
        ),
        "targets_positive_in_all_chronological_cohorts_vs_eod": consistent,
        "selection_warning": "Descriptive rankings are not selection based on full-sample net profit alone; use OOS, corrected paired tests, costs, and winner-removal results together.",
    }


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


def _pct(value) -> str:
    return "—" if value is None else f"{100.0 * value:.2f}%"


def _money(value) -> str:
    return "—" if value is None else f"${value:,.2f}"


def _number(value, digits: int = 3) -> str:
    return "—" if value is None else f"{value:,.{digits}f}"


def _make_charts(output_dir: Path, rows_by_variant: dict[str, list[dict]], summaries: list[dict]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    chart_dir = output_dir / "charts"
    chart_dir.mkdir(parents=True, exist_ok=True)
    colors = plt.cm.tab10(np.linspace(0, 1, len(rows_by_variant)))
    fig, ax = plt.subplots(figsize=(13, 7))
    for color, (key, rows) in zip(colors, rows_by_variant.items()):
        values = np.array([r["net_usd_per_lot_snapshot"] for r in rows])
        ax.plot(np.cumsum(values), label=key, color=color, linewidth=1.2)
    ax.axhline(0, color="black", linewidth=0.7)
    ax.set(title="Experiment 006 equity curves — net USD per 1.0 lot",
           xlabel="Chronological trade", ylabel="Cumulative net USD per 1.0 lot")
    ax.legend(fontsize=8, ncol=2)
    fig.tight_layout()
    fig.savefig(chart_dir / "equity_curves.png", dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(13, 7))
    for color, (key, rows) in zip(colors, rows_by_variant.items()):
        values = np.concatenate(([0.0], np.cumsum([r["net_usd_per_lot_snapshot"] for r in rows])))
        ax.plot(np.maximum.accumulate(values) - values, label=key, color=color, linewidth=1.0)
    ax.set(title="Experiment 006 drawdowns — net USD per 1.0 lot",
           xlabel="Chronological trade", ylabel="Drawdown USD per 1.0 lot")
    ax.legend(fontsize=8, ncol=2)
    fig.tight_layout()
    fig.savefig(chart_dir / "drawdowns.png", dpi=150)
    plt.close(fig)

    targets = [r for r in summaries if r["target_pips"] is not None]
    labels = [str(r["target_pips"]) for r in targets]
    x = np.arange(len(targets))
    fig, ax = plt.subplots(figsize=(11, 6))
    width = 0.38
    ax.bar(x - width / 2, [r["target_path_reached_pct"] for r in targets], width,
           label="Hypothetical path reached", color="steelblue")
    ax.bar(x + width / 2, [100.0 * r["tp_hit_rate"] for r in targets], width,
           label="Actual TP before SL", color="darkorange")
    ax.set_xticks(x, labels)
    ax.set(title="Fixed-target touch and execution rates", xlabel="Target (pips)",
           ylabel="Percentage of 224 eligible trades", ylim=(0, 100))
    ax.legend()
    fig.tight_layout()
    fig.savefig(chart_dir / "target_hit_distribution.png", dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 6))
    ax.plot(labels, [r["average_holding_minutes"] for r in targets], marker="o", label="Average")
    ax.plot(labels, [r["median_holding_minutes"] for r in targets], marker="o", label="Median")
    ax.set(title="Holding time by fixed target", xlabel="Target (pips)", ylabel="Minutes")
    ax.legend()
    fig.tight_layout()
    fig.savefig(chart_dir / "holding_time.png", dpi=150)
    plt.close(fig)


def _write_report(output_dir: Path, results: dict) -> None:
    summaries = results["summary_metrics"]
    by_key = {r["variant"]: r for r in summaries}
    targets = [r for r in summaries if r["target_pips"] is not None]
    eod = by_key[L.EOD_VARIANT["key"]]
    stats = results["statistical_validation"]
    answers = results["answers"]
    target_rows = results["target_touch_analysis"]
    lines = [
        "# Experiment 006 — Fixed take-profit ladder",
        "",
        "## Scope and evidence status",
        "",
        "This research-only experiment tests eight independent full-position fixed take-profit levels using the exact frozen Experiment 004 Short B entry snapshot. "
        f"The replay contains {results['entry_audit']['replayed_trades']} short trades and {results['dataset']['unique_bars']:,} XAUUSD M1 bars, with {len(results['entry_audit']['mismatches'])} entry mismatches against Exp004. "
        f"The chronological split is {results['split_audit']['counts']}. OOS was already inspected in Exp004 and is not untouched independent confirmation.",
        "",
        "> USD figures are estimates. Spread and slippage are modelled; commission and swap are unverified and excluded from the arithmetic, not asserted to be zero. The contract convention is 100 oz per 1.00 lot and 1 pip = 0.10 price units.",
        "",
        "The ladder does not replace partial profit-taking, break-even protection, or conditional exits. No dedicated Exp006 implementation was present in this checkout; the existing supply-demand partial-TP/break-even tests and all other existing tests were left untouched.",
        "",
        "## Execution rules",
        "",
        "For a short entry at `P`, target `T` pips is `P − T × 0.10`. The original ATR(60) ×2 stop is unchanged. The whole position closes at the target, at the stop, or at the original EOD bar, whichever comes first. If M1 OHLC touches both stop and target in one candle and their order is unknown, the stop is assumed first and the trade is flagged.",
        "",
        "`Path reached` means the target was touched anywhere on the hypothetical entry-to-EOD path, even after a stop would have ended the trade. `TP before SL` and the TP hit rate use conservative first-touch execution. These are deliberately separate measures.",
        "",
        "## Final target comparison (1.00 lot, snapshot costs)",
        "",
        _md_table(
            ["TP level", "Trades reaching TP", "TP hit rate", "Net USD/lot", "USD expectancy/trade", "Expectancy R", "PF", "Max DD USD", "OOS expectancy R"],
            [[f"{r['target_pips']} pips", r["tp_hit_count"], _pct(r["tp_hit_rate"]), _money(r["net_usd"]),
              _money(r["expectancy_usd"]), r["expectancy_R"], r["profit_factor"], _money(r["max_drawdown_usd"]),
              r["oos_expectancy_R"]] for r in targets],
        ),
        "",
        f"EOD-only benchmark: net {_money(eod['net_usd'])} per 1.00 lot, expectancy {_money(eod['expectancy_usd'])}/trade, {eod['expectancy_R']:+.3f}R, PF {eod['profit_factor']}, OOS {eod['oos_expectancy_R']:+.3f}R. "
        "The required table's `Trades reaching TP` is the conservative actual TP-before-SL count; hypothetical path touches are shown below.",
        "",
        "## Target reach probability and holding exposure",
        "",
        _md_table(
            ["TP level", "Path reached", "Path reached %", "TP before SL", "TP before SL %", "Same-bar ambiguity", "Median minutes to target"],
            [[r["target_pips"], r["target_path_reached"], r["target_path_reached_pct"], r["tp_before_sl"],
              r["tp_before_sl_pct"], r["target_sl_ambiguous"], r["median_minutes_to_target"]] for r in target_rows],
        ),
        "",
    ]
    drop = answers["largest_adjacent_target_hit_drop"]
    if drop:
        lines += [
            f"The largest adjacent drop in hypothetical target-touch probability is **{drop['from_pips']} → {drop['to_pips']} pips**, falling **{drop['percentage_point_drop']:.2f} percentage points** ({drop['from_path_hit_pct']:.2f}% to {drop['to_path_hit_pct']:.2f}%). This is descriptive; no sharp-drop threshold was tuned.",
            "",
        ]
    lines += [
        "## Detailed performance and robustness",
        "",
        _md_table(
            ["Variant", "Trades", "Win rate", "Net USD/lot", "Expectancy USD", "Expectancy R", "PF", "Max DD USD", "Max DD %", "Avg/median hold (min)", "Losing streak", "OOS R"],
            [[r["variant"], r["n_trades"], _pct(r["win_rate"]), _money(r["net_usd"]), _money(r["expectancy_usd"]),
              r["expectancy_R"], r["profit_factor"], _money(r["max_drawdown_usd"]), _pct(r["max_drawdown_pct"]),
              f"{r['average_holding_minutes']:.1f}/{r['median_holding_minutes']:.1f}", r["longest_losing_streak"],
              r["oos_expectancy_R"]] for r in summaries],
        ),
        "",
        _md_table(
            ["Variant", "Net at 1.5× costs", "Net at 2× costs", "OOS R at 2×", "Net after top 1", "Net after top 5", "Net after top 10", "Net after top 20", "Net after top 10% winners"],
            [[r["variant"], _money(r["net_usd_x1.5"]), _money(r["net_usd_x2"]), r["oos_expectancy_R_x2"],
              _money(r["net_after_top_1_removed_usd"]), _money(r["net_after_top_5_removed_usd"]),
              _money(r["net_after_top_10_removed_usd"]), _money(r["net_after_top_20_removed_usd"]),
              _money(r["net_after_top_10pct_winners_removed_usd"])] for r in summaries],
        ),
        "",
        "Winner removal ranks net USD per 1.00 lot winners and recomputes the remaining ledger. Percentage removals use the ceiling of the requested fraction of winners. Full removal metrics, including expectancy, PF and drawdown, are in `concentration.csv` and `summary_metrics.json`.",
        "",
        "## Fixed-dollar risk scenarios",
        "",
        "Fixed-risk sizing sets lots = risk / (ATR stop distance × 100 oz/lot). A full initial stop therefore risks the selected dollar amount before transaction costs. The complete metrics for every scenario are in `usd_fixed_risk_scenarios.csv`.",
        "",
        _md_table(
            ["Variant", "Risk/trade", "Net USD", "USD expectancy", "PF", "Max DD USD", "Max DD %", "Losing streak", "Avg hold (min)", "Trades"],
            [[key, f"${risk}", _money(block["fixed_dollar_risk"][str(risk)]["net_usd"]),
              _money(block["fixed_dollar_risk"][str(risk)]["expectancy_usd"]),
              block["fixed_dollar_risk"][str(risk)]["profit_factor"],
              _money(block["fixed_dollar_risk"][str(risk)]["max_drawdown_usd"]),
              _pct(block["fixed_dollar_risk"][str(risk)]["max_drawdown_pct"]),
              block["fixed_dollar_risk"][str(risk)]["longest_losing_streak"],
              block["fixed_dollar_risk"][str(risk)]["average_holding_minutes"],
              block["fixed_dollar_risk"][str(risk)]["n_trades"]]
             for key, block in results["usd_accounting"]["variants"].items() for risk in (10, 25, 50, 100)],
        ),
        "",
        "## Statistical validation and multiple testing",
        "",
        "OOS versus-zero p-values are Bonferroni-corrected across the eight fixed targets. Paired target-versus-EOD p-values are Holm-corrected across the same eight targets; a second Holm family compares the other seven targets with 200 pips. Block-bootstrap intervals use the frozen seed and chronological trade blocks.",
        "",
        _md_table(
            ["Target", "OOS R", "OOS raw p", "OOS Bonferroni p", "Paired R vs EOD", "95% t CI R", "Holm p vs EOD", "Dev/val/OOS paired R"],
            [[r["target_pips"], stats["cohorts"][r["variant"]]["oos"]["mean"],
              stats["cohorts"][r["variant"]]["oos"]["p_value"],
              stats["cohorts"][r["variant"]]["oos"].get("bonferroni_p_value"),
              stats["paired_vs_eod"][r["variant"]]["mean"],
              stats["paired_vs_eod"][r["variant"]]["t_ci95"],
              stats["paired_vs_eod"][r["variant"]]["holm_p_value"],
              [stats["paired_vs_eod"][r["variant"]]["by_cohort"][c]["mean"] for c in ("dev", "val", "oos")]]
             for r in targets],
        ),
        "",
        "## Research questions",
        "",
    ]
    def answer_label(key: str) -> str:
        value = answers.get(key)
        return value["variant"] if value else "none"

    def answer_number(key: str, formatter) -> str:
        value = answers.get(key)
        return formatter(value["value"]) if value else "n/a"

    def signed_r(value) -> str:
        return "—" if value is None else f"{value:+.3f}R"

    least = answers["least_exceptional_winner_dependent"]
    least_text = "none" if not least else (
        f"**{least['variant']}** — top-10% winners generated {least['top_10pct_winner_share_pct']:.2f}% "
        f"of gross profit; remaining net was {_money(least['net_after_top_10pct_winners_removed_usd'])}"
    )
    consistent = answers["targets_positive_in_all_chronological_cohorts_vs_eod"]
    if consistent:
        consistent_text = "; ".join(
            f"{row['variant']} (dev {row['dev_paired_mean_R']:+.3f}R, val {row['val_paired_mean_R']:+.3f}R, "
            f"OOS {row['oos_paired_mean_R']:+.3f}R)" for row in consistent
        )
    else:
        consistent_text = "No target was positive versus EOD in dev, validation and OOS simultaneously"
    correlations = answers["target_correlations"]
    lines += [
        f"1. **Highest net profit:** **{answer_label('highest_net_profit')}** at **{answer_number('highest_net_profit', _money)}** per 1.00 lot. This is not, by itself, a selection rule.",
        f"2. **Highest expectancy per trade:** **{answer_label('highest_usd_expectancy')}** at **{answer_number('highest_usd_expectancy', _money)}** per 1.00 lot per trade. The R leader is **{answer_label('highest_expectancy_R')}** at **{answer_number('highest_expectancy_R', signed_r)}**.",
        f"3. **Best profit factor:** **{answer_label('highest_profit_factor')}** at **{answer_number('highest_profit_factor', _number)}**.",
        f"4. **Most manageable drawdown:** **{answer_label('lowest_max_drawdown_usd')}** at **{answer_number('lowest_max_drawdown_usd', _money)}**. Read this together with drawdown percentage and fixed-risk scenarios.",
        f"5. **Sharp target-probability drop:** {drop['from_pips']} to {drop['to_pips']} pips in this sample, a {drop['percentage_point_drop']:.2f}-percentage-point adjacent decline." if drop else "5. No adjacent target-probability drop was available.",
        f"6. **Higher target versus exposure:** target-versus-net-USD correlation is {_number(correlations['net_usd'])}; target-versus-average-holding-time correlation is {_number(correlations['average_holding_minutes'])}. Higher targets can increase holding time and exposure even when their net-profit ranking is not monotonic.",
        f"7. **Least exceptional-winner dependence:** {least_text}. Compare this with post-removal net values rather than relying on gross profit alone.",
        f"8. **Consistent outperformance of EOD-only:** {consistent_text}. Positive cohort signs are descriptive; the Holm-adjusted full paired result is the corrected test.",
        "",
        "## Recommendation",
        "",
    ]
    eligible = summaries
    robust = []
    for row in eligible:
        key = row["variant"]
        if (row["net_usd"] > 0 and row["oos_expectancy_R"] is not None and row["oos_expectancy_R"] > 0
                and row["net_after_top_10pct_winners_removed_usd"] > 0
                and stats["cost_sensitivity"][key]["x2"]["full"]["net_usd"] > 0):
            robust.append(row)
    significant_targets = [
        row for row in targets
        if stats["paired_vs_eod"][row["variant"]]["mean"] is not None
        and stats["paired_vs_eod"][row["variant"]]["mean"] > 0
        and stats["paired_vs_eod"][row["variant"]]["holm_p_value"] < 0.05
    ]
    target_robust = [row for row in robust if row["target_pips"] is not None]
    descriptive_candidate = (
        max(target_robust, key=lambda r: (r["oos_expectancy_R"], r["profit_factor"] or 0.0))
        if target_robust else None
    )
    eod_robust = any(row["variant"] == eod["variant"] for row in robust)
    if significant_targets:
        significant_keys = {row["variant"] for row in significant_targets}
        corrected_robust = [row for row in target_robust if row["variant"] in significant_keys]
        if corrected_robust:
            recommended = max(corrected_robust, key=lambda r: (r["oos_expectancy_R"], r["profit_factor"] or 0.0))
            lines += [
                f"**{recommended['variant']}** has both positive Holm-adjusted paired outperformance versus EOD and the required robustness checks. It remains a prospective paper-validation candidate, not proof of a live edge.",
                "",
            ]
        else:
            lines += [
                "A target has corrected paired outperformance, but no target also passes all robustness checks. EOD-only remains the evidence-based benchmark; do not select from full-sample net profit alone.",
                "",
            ]
    elif descriptive_candidate and eod_robust:
        candidate_key = descriptive_candidate["variant"]
        eod_risk50 = results["usd_accounting"]["variants"][eod["variant"]]["fixed_dollar_risk"]["50"]
        candidate_risk50 = results["usd_accounting"]["variants"][candidate_key]["fixed_dollar_risk"]["50"]
        lines += [
            f"**EOD-only is the strongest evidence-based choice among the evaluated fixed-target/EOD variants.** No fixed target has a positive Holm-adjusted paired result versus EOD, and no target is positive versus EOD in all three chronological cohorts. **{candidate_key}** is only a descriptive paper-validation candidate after cost and winner-removal checks, not a proven improvement.",
            f"At **$50 risk per trade**, EOD-only nets **{_money(eod_risk50['net_usd'])}**, versus **{_money(candidate_risk50['net_usd'])}** for {candidate_key}. This dollar difference is exploratory and is not statistically established.",
            "",
        ]
    elif descriptive_candidate:
        lines += [
            f"**{descriptive_candidate['variant']}** is only a descriptive paper-validation candidate. No fixed target has corrected paired outperformance versus EOD, so there is no statistically supported fixed-target recommendation over EOD-only.",
            "",
        ]
    else:
        lines += [
            "**No fixed target passes all of those robustness checks.** EOD-only remains the benchmark; do not select a winner from full-sample net profit alone.",
            "",
        ]
    lines += [
        "Partial profit-taking and conditional exits were not re-run by this ladder, so this report does not claim they are stronger or weaker. A like-for-like comparison requires their original Experiment 006 implementation and assumptions. Existing tests for those behaviours remain preserved.",
        "",
        "No live deployment is recommended from these exploratory results. If a candidate is carried forward, pre-register it for prospective paper trading, keep EOD-only as the benchmark, record every eligible/blocked signal, and verify commission and swap before live-risk consideration.",
        "",
        "## Deliverables and reproduction",
        "",
        "- `config.json`: frozen entry, target ladder, contract, costs, splits, bootstrap and preservation scope.",
        "- `trades/`: one CSV per target plus EOD-only and a combined ledger.",
        "- `summary_metrics.csv/.json`, `final_target_comparison.csv`, `target_touch_analysis.csv`, `concentration.csv`, `cost_sensitivity.csv`, `statistical_tests.csv/.json`, and USD scenario CSVs/JSON.",
        "- `charts/`: equity curves, drawdowns, target-hit distribution and holding-time charts.",
        "- `manifest.json`: deterministic content hash and file hashes.",
        "",
        "Run from the repository root with the backend virtual environment and `PYTHONPATH=mean-reversion-bot/backend`: `python mean-reversion-bot/backend/scripts/run_exp006_fixed_tp_ladder.py`.",
        "",
    ]
    (output_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")


def run(output_dir: Path, make_charts: bool = True, exp004_path: Path = DEFAULT_EXP004,
        db_path: Path = DEFAULT_DB) -> dict:
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    exp004 = json.loads(Path(exp004_path).read_text(encoding="utf-8"))
    source_config = exp004["config"]
    records = E.load_xauusd_records(Path(db_path))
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
    for variant in L.VARIANTS:
        rows_by_variant[variant["key"]] = L.make_ladder_trade_rows(df, entries, variant)
        print(f"simulated {variant['key']}", flush=True)
    signatures = [
        [(r["entry_ts"], r["entry_px"], r["stop_dist"], r["side"]) for r in rows]
        for rows in rows_by_variant.values()
    ]
    if any(signature != signatures[0] for signature in signatures[1:]):
        raise RuntimeError("Entry ledgers differ across target variants")
    stats = L.statistical_validation(rows_by_variant, entries, source_config)
    split_counts = {cohort: sum(1 for row in rows_by_variant[L.EOD_VARIANT["key"]] if row["cohort"] == cohort)
                    for cohort in ("dev", "val", "oos")}
    stored_control = next(v for v in exp004["variants"] if v["key"] == "exp004_b_control")
    expected_split = stored_control["cohort_summary"]["split_sizes"]
    split_audit = {"counts": split_counts, "expected_exp004": expected_split,
                   "passed": split_counts == expected_split}
    if not split_audit["passed"]:
        raise RuntimeError(f"Chronological split mismatch: {split_audit}")
    E.add_regimes(df, rows_by_variant)
    summaries = [L.summary_for_variant(v, rows_by_variant[v["key"]]) for v in L.VARIANTS]
    for row in summaries:
        sensitivity = stats["cost_sensitivity"][row["variant"]]
        for multiplier in L.COST_MULTIPLIERS:
            suffix = f"x{multiplier:g}"
            row[f"net_usd_{suffix}"] = sensitivity[suffix]["full"]["net_usd"]
            row[f"expectancy_R_{suffix}"] = sensitivity[suffix]["full"]["expectancy_R"]
            row[f"oos_expectancy_R_{suffix}"] = sensitivity[suffix]["oos_expectancy_R"]
    usd = L.usd_accounting(rows_by_variant)
    regimes = E.regime_analysis(rows_by_variant)
    target_touch = [
        {k: row[k] for k in ("target_pips", "n_trades", "target_path_reached", "target_path_reached_pct",
                             "tp_before_sl", "tp_before_sl_pct", "target_sl_ambiguous",
                             "target_sl_ambiguous_pct", "median_minutes_to_target")}
        for row in summaries if row["target_pips"] is not None
    ]
    execution_audits = {
        "identical_entry_ledgers_across_variants": True,
        "all_entries_short": all(r["side"] == "short" for rows in rows_by_variant.values() for r in rows),
        "one_trade_per_day": len({r["entry_date"] for r in rows_by_variant[L.EOD_VARIANT["key"]]}) == len(entries),
        "exp005_200pip_ledger": _ledger_match(rows_by_variant["TP_200pip"], DEFAULT_EXP005 / "trades/A_200pip_TP.csv"),
        "exp005_eod_ledger": _ledger_match(rows_by_variant[L.EOD_VARIANT["key"]], DEFAULT_EXP005 / "trades/B_EOD_only.csv"),
    }
    for name in ("exp005_200pip_ledger", "exp005_eod_ledger"):
        if execution_audits[name]["passed"] is False:
            raise RuntimeError(f"Execution audit failed: {name}: {execution_audits[name]}")
    complete_config = _complete_config(exp004, control, entries, audit, dataset)
    complete_config["config_fingerprint"] = config_fingerprint(complete_config)
    answers = _answers(summaries, stats)
    results = {
        "meta": {
            "experiment_id": "EXP006_FIXED_TP_LADDER",
            "created_at": datetime.now(timezone.utc).isoformat(), "research_only": True,
            "seed": E.BOOTSTRAP_SEED, "source_exp004_run": DEFAULT_EXP004.relative_to(BACKEND_ROOT).as_posix(),
        },
        "config": complete_config, "dataset": dataset, "entry_audit": audit,
        "split_audit": split_audit, "execution_audits": execution_audits,
        "summary_metrics": summaries, "statistical_validation": stats,
        "usd_accounting": usd, "regime_analysis": regimes,
        "target_touch_analysis": target_touch, "answers": answers,
    }
    _write_json(output_dir / "config.json", complete_config)
    _write_json(output_dir / "results.json", results)
    _write_json(output_dir / "summary_metrics.json", summaries)
    _write_json(output_dir / "statistical_tests.json", stats)
    _write_json(output_dir / "usd_accounting.json", usd)
    _write_json(output_dir / "target_touch_analysis.json", target_touch)
    _write_csv(output_dir / "summary_metrics.csv", _flatten_summary(summaries))
    _write_csv(output_dir / "final_target_comparison.csv", _final_comparison(summaries))
    _write_csv(output_dir / "target_touch_analysis.csv", target_touch)
    _write_csv(output_dir / "concentration.csv", _flatten_concentration(summaries))
    _write_csv(output_dir / "cost_sensitivity.csv", _flatten_cost(stats))
    _write_csv(output_dir / "statistical_tests.csv", _flatten_stats(stats))
    _write_csv(output_dir / "regime_metrics.csv", regimes)
    lot_rows, risk_rows = _flatten_usd(usd)
    _write_csv(output_dir / "usd_lot_scenarios.csv", lot_rows)
    _write_csv(output_dir / "usd_fixed_risk_scenarios.csv", risk_rows)
    trade_dir = output_dir / "trades"
    all_rows = []
    for key, rows in rows_by_variant.items():
        _write_csv(trade_dir / f"{key}.csv", rows)
        all_rows.extend(rows)
    _write_csv(trade_dir / "trades_all_variants.csv", all_rows)
    if make_charts:
        _make_charts(output_dir, rows_by_variant, summaries)
    _write_report(output_dir, results)
    content = dict(results)
    content["meta"] = {k: v for k, v in results["meta"].items() if k != "created_at"}
    canonical = json.dumps(L.json_safe(content), sort_keys=True, separators=(",", ":"), allow_nan=False)
    result_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    manifest = {
        "experiment_id": "EXP006_FIXED_TP_LADDER", "results_content_sha256": result_hash,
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
    parser.add_argument("--exp004", type=Path, default=DEFAULT_EXP004)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--no-charts", action="store_true")
    args = parser.parse_args()
    results = run(args.output_dir, make_charts=not args.no_charts,
                  exp004_path=args.exp004, db_path=args.db)
    print(f"Wrote Experiment 006 outputs to {Path(args.output_dir).resolve()}")
    for row in results["summary_metrics"]:
        print(f"{row['variant']}: n={row['n_trades']} net=${row['net_usd']:,.2f}/lot "
              f"OOS={row['oos_expectancy_R']:+.3f}R")


if __name__ == "__main__":
    main()
