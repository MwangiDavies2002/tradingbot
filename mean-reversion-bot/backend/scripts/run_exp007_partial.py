#!/usr/bin/env python3
"""Run and persist Experiment 007 partial profit-taking and runner management.

The frozen entry source is the saved Experiment 006 EOD ledger.  No entry
replay or entry-rule modification is performed; both Exp006 and Exp004 audits
are required before any exit variant is evaluated.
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
from app.quant.lab import exp007_partial as X
from app.quant.lab import simulation as SIM
from app.quant.lab.metadata import config_fingerprint, dataset_fingerprint

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXP006 = BACKEND_ROOT / "experiments/exp006_fixed_tp_ladder"
DEFAULT_EXP004 = BACKEND_ROOT / "data/bench/lab/runs/lab_XAUUSD_20261228_150703_290e4f/results.json"
DEFAULT_DB = BACKEND_ROOT / "data/local.db"
DEFAULT_OUTPUT = BACKEND_ROOT / "experiments/exp007_partial_profit_taking"
COMMAND = "PYTHONPATH=mean-reversion-bot/backend backend/.venv/Scripts/python.exe backend/scripts/run_exp007_partial.py"


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(X.json_safe(value), indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _csv_rows(rows: list[dict]) -> list[dict]:
    output = []
    for row in rows:
        item = dict(row)
        for field in ("legs", "partial_targets"):
            if field in item:
                item[f"{field}_json"] = json.dumps(item.pop(field), separators=(",", ":"), default=str)
        output.append(item)
    return output


def _write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(_csv_rows(rows)).to_csv(path, index=False)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _audit_entries(entries: list[dict], ledger: pd.DataFrame) -> dict:
    stored = sorted(ledger.to_dict(orient="records"), key=lambda r: r["entry_ts"])
    current = sorted(entries, key=lambda e: e["entry_ts"])
    mismatches = []
    if len(stored) != len(current):
        mismatches.append({"field": "count", "stored": len(stored), "current": len(current)})
    for i, (old, new) in enumerate(zip(stored, current)):
        checks = {
            "entry_ts": str(old["entry_ts"]) == str(new["entry_ts"]),
            "entry_date": str(old["entry_date"]) == str(new["date"]),
            "entry_px": math.isclose(float(old["entry_px"]), float(new["entry_px"]), abs_tol=1e-8),
            "stop_dist": math.isclose(float(old["stop_dist"]), float(new["stop_dist"]), abs_tol=1e-8),
            "side": old["side"] == "short" and new["side"] == "short",
        }
        if not all(checks.values()):
            mismatches.append({"index": i, "checks": checks})
    return {
        "source": "Experiment 006 B_EOD_only ledger", "stored_trades": len(stored),
        "replayed_trades": len(current), "mismatches": mismatches,
        "all_short": all(e["side"] == "short" for e in current),
        "one_trade_per_day": len({e["date"] for e in current}) == len(current),
        "passed": not mismatches,
    }


def _ledger_match(rows: list[dict], old_path: Path) -> dict:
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


def _load_frozen(db_path: Path, exp004_path: Path) -> dict:
    exp006 = json.loads((DEFAULT_EXP006 / "results.json").read_text(encoding="utf-8"))
    exp004 = json.loads(Path(exp004_path).read_text(encoding="utf-8"))
    source_config = exp004["config"]
    records = E.load_xauusd_records(Path(db_path))
    df, duplicates = SIM.prepare_frame(records, source_config.get("timezone", "Europe/Berlin"))
    ledger = pd.read_csv(DEFAULT_EXP006 / "trades/B_EOD_only.csv")
    events = [{
        "trigger_ts": row["trigger_ts"], "entry_ts": row["entry_ts"],
        "entry_px": float(row["entry_px"]), "stop_dist": float(row["stop_dist"]),
    } for row in ledger.to_dict(orient="records")]
    entries = E.entries_from_events(df, events, source_config)
    audit = _audit_entries(entries, ledger)
    exp004_audit = E.audit_against_exp004(entries, exp004)
    if not audit["passed"] or not exp004_audit["passed"]:
        raise RuntimeError(f"Frozen entry audit failed: Exp006={audit['mismatches'][:2]} Exp004={exp004_audit['mismatches'][:2]}")
    fingerprint = dataset_fingerprint("XAUUSD", 60, records)
    if fingerprint != exp006["dataset"]["fingerprint"]:
        raise RuntimeError(f"Dataset fingerprint changed: {fingerprint} != {exp006['dataset']['fingerprint']}")
    assignments = E.cohort_assignments(entries, source_config)
    split_counts = {cohort: sum(value == cohort for value in assignments.values()) for cohort in ("dev", "val", "oos")}
    expected_split = exp006["split_audit"]["counts"]
    split_audit = {"counts": split_counts, "expected_exp006": expected_split,
                   "passed": split_counts == expected_split}
    if not split_audit["passed"]:
        raise RuntimeError(f"Chronological split mismatch: {split_audit}")
    dataset = dict(exp006["dataset"])
    dataset.update({
        "unique_bars": len(df), "duplicates_removed": duplicates,
        "span": [str(df["ts"].min()), str(df["ts"].max())], "fingerprint": fingerprint,
        "source": "backend/data/local.db candles; exact Experiment 006 span",
    })
    return {"exp006": exp006, "exp004": exp004, "source_config": source_config,
            "df": df, "entries": entries, "entry_audit": audit, "exp004_audit": exp004_audit,
            "split_audit": split_audit, "dataset": dataset, "entry_ledger_sha256": _sha(DEFAULT_EXP006 / "trades/B_EOD_only.csv")}


def _complete_config(frozen: dict) -> dict:
    exp004 = frozen["exp004"]
    exp006 = frozen["exp006"]
    source = exp004["config"]
    return {
        "experiment_id": "EXP007_PARTIAL_PROFIT_TAKING",
        "title": "Experiment 007 — Partial profit-taking and runner management for frozen Short B",
        "research_only": True,
        "source_experiment": {
            "run_results": DEFAULT_EXP006.relative_to(BACKEND_ROOT).as_posix(),
            "source_config": source, "source_dataset_fingerprint": exp006["dataset"]["fingerprint"],
            "entry_ledger_sha256": frozen["entry_ledger_sha256"],
        },
        "frozen_entry": {
            "mode": "experiment_006_exact_entries", "entry_count": len(frozen["entries"]),
            "entry_audit": frozen["entry_audit"], "exp004_audit": frozen["exp004_audit"],
            "effective_direction": "short", "stop": source.get("stop"),
            "ny_session_utc": "13:00 <= signal time < 21:00", "one_trade_per_day": True,
            "entry_timing": "signal bar completes; entry at next valid bar open in the same session",
            "eod_min": source.get("eod_min"), "timezone": source.get("timezone"),
        },
        "architecture_variants": X.VARIANTS,
        "exit_definitions": {
            "baselines": "EOD-only and full-position fixed 600/700-pip targets using the established Exp005/006 engine",
            "partial": "Close the specified volume fractions at the specified pip targets; remaining volume retains the original ATR stop until stop or EOD",
            "break_even": "After the first partial target, move the remaining stop to entry; keep this separate from original-stop variants",
            "chronology": "Process targets in ascending pip order. Original-stop variants may execute all due targets on a no-stop M1 bar; break-even variants execute at most one target per bar",
            "same_candle": "If the active stop and a pending target are touched in one M1 candle and order is unknown, stop-first is used and the event is flagged",
            "break_even_activation": "The break-even stop becomes effective on the next M1 bar after the first partial; no same-bar reordering is inferred",
            "path_statistics": "MFE/MAE and hypothetical path fields do not make a later target executable after an earlier stop",
        },
        "contract_and_usd": {
            "symbol": "XAUUSD", "price_currency": "USD", "fx_quote_to_usd": E.FX_QUOTE_TO_USD,
            "pip_size_price_units": E.PIP_SIZE, "pip_definition": "1 pip = 0.10 USD/troy oz",
            "contract_size_oz_per_lot": E.CONTRACT_SIZE_OZ,
            "usd_per_0.01_move_per_1_lot": 1.0,
            "contract_caveat": "100 oz/lot is the repository convention, not an exchange rule; broker verification required",
            "lot_scenarios": list(X.LOT_SCENARIOS), "fixed_risk_scenarios_usd": list(X.FIXED_RISK_SCENARIOS),
            "initial_capital_for_drawdown_pct_usd": E.INITIAL_CAPITAL_USD,
        },
        "costs": {
            "snapshot_spread_price_units": E.SNAPSHOT_SPREAD_PTS,
            "snapshot_slippage_price_units_per_fill": E.SNAPSHOT_SLIPPAGE_PTS_PER_FILL,
            "per_fill_formula": "(spread / 2 + slippage) × leg volume",
            "roundtrip_formula": "entry full-volume cost plus every exit-leg cost; leg volumes reconcile to initial volume",
            "snapshot_roundtrip_price_units": E.SNAPSHOT_SPREAD_PTS + 2 * E.SNAPSHOT_SLIPPAGE_PTS_PER_FILL,
            "commission_per_lot_roundtrip": None, "swap_per_lot_night": None,
            "commission_verified": False, "swap_verified": False,
            "unverified_cost_treatment": "Commission and swap are excluded from modelled arithmetic, not asserted to be zero",
            "cost_sensitivity_multipliers": list(X.COST_MULTIPLIERS),
        },
        "splits": exp006["config"]["splits"],
        "bootstrap": {"repetitions": E.BOOTSTRAP_REPS, "block_trades": E.BOOTSTRAP_BLOCK,
                      "seed": E.BOOTSTRAP_SEED, "method": "circular moving-block bootstrap"},
        "statistical_testing": {"paired": "trade-level net R difference versus EOD-only",
                                "correction": "Holm across all non-EOD architectures",
                                "confidence_intervals": "t 95% and circular block-bootstrap 95%"},
        "decision_rules": X.DECISION_RULES,
        "reproducibility": {"script": "backend/scripts/run_exp007_partial.py", "command": COMMAND,
                            "seed": E.BOOTSTRAP_SEED, "entry_count": len(frozen["entries"])},
        "preservation": {"entry_system_modified": False, "accounting_assumptions_changed": False,
                         "existing_experiment_tests_modified": False},
    }


def _flatten_summary(summaries: list[dict]) -> list[dict]:
    fields = [
        "variant", "architecture", "label", "n_trades", "gross_pnl_usd", "gross_profit_usd",
        "gross_loss_usd", "net_profit_usd", "net_loss_usd", "net_usd", "expectancy_usd",
        "expectancy_R", "profit_factor", "win_rate", "max_drawdown_usd", "max_drawdown_pct",
        "average_holding_minutes", "median_holding_minutes", "longest_losing_streak",
        "partial_targets_reached", "trades_with_partial", "stop_exit_count", "eod_exit_count",
        "break_even_exit_count", "target_exit_count", "intrabar_ambiguous_rate",
        "oos_n_trades", "oos_net_usd", "oos_expectancy_usd", "oos_expectancy_R",
        "oos_profit_factor", "oos_max_drawdown_usd", "oos_max_drawdown_pct", "oos_win_rate",
        "net_usd_x1.5", "expectancy_R_x1.5", "oos_expectancy_R_x1.5",
        "net_usd_x2", "expectancy_R_x2", "oos_expectancy_R_x2",
        "top_1_winner_share_pct", "top_2_winner_share_pct", "top_5_winner_share_pct",
        "top_10_winner_share_pct", "top_20_winner_share_pct", "top_10pct_winners_winner_share_pct",
        "net_after_top_1_removed_usd", "net_after_top_2_removed_usd", "net_after_top_5_removed_usd",
        "net_after_top_10_removed_usd", "net_after_top_20_removed_usd",
        "net_after_top_10pct_winners_removed_usd", "meets_all_decision_rules",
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
            })
    for variant, block in stats["paired_vs_eod"].items():
        rows.append({
            "variant": variant, "cohort": "full", "comparison": "paired_vs_EOD", "n": block["n"],
            "expectancy_R": block["mean"], "t_ci95_low": block["t_ci95"][0],
            "t_ci95_high": block["t_ci95"][1], "p_value": block["p_value"],
            "holm_p_value": block["holm_p_value"],
            "bootstrap_ci_low": block["block_bootstrap"]["ci95"][0],
            "bootstrap_ci_high": block["block_bootstrap"]["ci95"][1],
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
                rows.append({"variant": variant, "cost_multiplier": multiplier, "cohort": scope,
                             "n_trades": metrics["n_trades"], "net_usd": metrics["net_usd"],
                             "expectancy_usd": metrics["expectancy_usd"], "expectancy_R": metrics["expectancy_R"],
                             "profit_factor": metrics["profit_factor"], "max_drawdown_usd": metrics["max_drawdown_usd"],
                             "max_drawdown_pct": metrics["max_drawdown_pct"]})
    return rows


def _flatten_concentration(summaries: list[dict]) -> list[dict]:
    rows = []
    for summary in summaries:
        for name, block in summary["concentration"]["removals"].items():
            share = summary["concentration"]["top_winner_shares"].get(name, {})
            rows.append({"variant": summary["variant"], "removal": name, "removed": block["removed"],
                         "n_remaining": block["n_trades"], "net_usd": block["net_usd"],
                         "expectancy_usd": block["expectancy_usd"], "expectancy_R": block["expectancy_R"],
                         "profit_factor": block["profit_factor"], "max_drawdown_usd": block["max_drawdown_usd"],
                         "max_drawdown_pct": block["max_drawdown_pct"],
                         "winner_share_pct": share.get("share_of_net_profit_pct")})
    return rows


def _reconciliation_rows(rows_by_variant: dict[str, list[dict]]) -> list[dict]:
    rows = []
    for variant, trades in rows_by_variant.items():
        for multiplier in (1.0, 1.5, 2.0):
            rows.append({"variant": variant, "scenario": "1.00 lot", "cost_multiplier": multiplier,
                         **X.reconcile_rows(trades, cost_multiplier=multiplier)})
        for risk in X.FIXED_RISK_SCENARIOS:
            rows.append({"variant": variant, "scenario": f"${risk:g} risk/trade", "cost_multiplier": 1.0,
                         **X.reconcile_rows(trades, risk_usd=risk)})
    return rows


def _make_charts(output_dir: Path, rows_by_variant: dict[str, list[dict]], summaries: list[dict]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    chart_dir = output_dir / "charts"
    chart_dir.mkdir(parents=True, exist_ok=True)
    colors = plt.cm.tab20(np.linspace(0, 1, len(rows_by_variant)))
    fig, ax = plt.subplots(figsize=(14, 7))
    for color, (key, rows) in zip(colors, rows_by_variant.items()):
        ax.plot(np.cumsum([r["net_usd_per_lot_snapshot"] for r in rows]), label=key, color=color, linewidth=1.1)
    ax.axhline(0, color="black", linewidth=0.7)
    ax.set(title="Experiment 007 equity curves — net USD per 1.0 lot", xlabel="Chronological trade",
           ylabel="Cumulative net USD per 1.0 lot")
    ax.legend(fontsize=7, ncol=2)
    fig.tight_layout()
    fig.savefig(chart_dir / "equity_curves.png", dpi=150)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(14, 7))
    for color, (key, rows) in zip(colors, rows_by_variant.items()):
        values = np.concatenate(([0.0], np.cumsum([r["net_usd_per_lot_snapshot"] for r in rows])))
        ax.plot(np.maximum.accumulate(values) - values, label=key, color=color, linewidth=1.0)
    ax.set(title="Experiment 007 drawdowns — net USD per 1.0 lot", xlabel="Chronological trade",
           ylabel="Drawdown USD per 1.0 lot")
    ax.legend(fontsize=7, ncol=2)
    fig.tight_layout()
    fig.savefig(chart_dir / "drawdowns.png", dpi=150)
    plt.close(fig)
    partial = [v for v in X.PARTIAL_VARIANTS]
    labels = [v["key"] for v in partial]
    fig, ax = plt.subplots(figsize=(12, 6))
    ax.bar(labels, [next(r for r in summaries if r["variant"] == v["key"])["partial_targets_reached"] for v in partial],
           color="steelblue")
    ax.set(title="Executed partial targets by architecture", xlabel="Architecture", ylabel="Partial target executions")
    ax.tick_params(axis="x", rotation=45)
    fig.tight_layout()
    fig.savefig(chart_dir / "partial_targets.png", dpi=150)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(12, 6))
    x = np.arange(len(summaries))
    width = 0.25
    for offset, cohort in enumerate(("dev", "val", "oos")):
        values = [np.mean([r["net_R_snapshot"] for r in rows_by_variant[s["variant"]] if r.get("cohort") == cohort])
                  if any(r.get("cohort") == cohort for r in rows_by_variant[s["variant"]]) else np.nan for s in summaries]
        ax.bar(x + (offset - 1) * width, values, width, label=cohort)
    ax.set_xticks(x, [s["variant"] for s in summaries], rotation=45)
    ax.axhline(0, color="black", linewidth=0.7)
    ax.set(title="Chronological cohort expectancy", ylabel="Mean net R per trade")
    ax.legend()
    fig.tight_layout()
    fig.savefig(chart_dir / "cohort_expectancy.png", dpi=150)
    plt.close(fig)


def _md_table(headers: list[str], rows: list[list]) -> str:
    def fmt(value):
        if value is None:
            return "—"
        if isinstance(value, float):
            return f"{value:,.3f}"
        return str(value)
    return "\n".join(["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|",
                      *["| " + " | ".join(fmt(v) for v in row) + " |" for row in rows]])


def _money(value) -> str:
    return "—" if value is None else f"${value:,.2f}"


def _pct(value) -> str:
    return "—" if value is None else f"{100.0 * value:.2f}%"


def _write_report(output_dir: Path, results: dict) -> None:
    summaries = results["summary_metrics"]
    stats = results["statistical_validation"]
    usd = results["usd_accounting"]
    decision = results["decision"]
    lines = [
        "# Experiment 007 — Partial profit-taking and runner management", "",
        "## Scope and frozen controls", "",
        f"This research-only experiment uses the exact {results['entry_audit']['replayed_trades']} Experiment 006 Short B entries. "
        f"Entry mismatches against Exp006: {len(results['entry_audit']['mismatches'])}; Exp004 mismatches: {len(results['exp004_audit']['mismatches'])}. "
        f"Dataset fingerprint: `{results['dataset']['fingerprint']}`. Chronological split: {results['split_audit']['counts']}. "
        "OOS was already inspected in earlier experiments and is not fresh independent confirmation.", "",
        "> USD figures are estimates. Spread and slippage are charged on every leg. Commission and swap are unverified and excluded, not asserted to be zero. No live deployment is recommended.", "",
        "## Execution and accounting rules", "",
        "For each short trade, partial target legs close the specified fraction at `entry − pips × 0.10`. Remaining volume retains the original ATR(60) ×2 stop unless the variant explicitly moves it to entry after the first target. Break-even becomes effective on the next M1 bar after that partial. Active-stop/target contests in one M1 candle are stop-first. Targets touched only after an earlier stop are never executed.", "",
        "Each leg carries its volume fraction, gross P&L, entry cost, exit cost and net P&L. Entry cost is allocated by leg volume for reconciliation only and is charged once in the trade total. If leg volumes reconcile to the initial volume, total spread+slippage equals the established full-roundtrip cost; it is not charged again per partial. Gross profit/loss in the summary are trade-level gross P&L before costs; profit factor uses net trade P&L after costs.", "",
        "## Full architecture comparison (1.00 lot, snapshot costs)", "",
        _md_table(
            ["Architecture", "Trades", "Gross profit", "Gross loss", "Net USD/lot", "Expectancy USD", "Expectancy R", "PF", "Win rate", "Max DD USD", "Max DD %", "Avg hold", "Max losses", "Partial targets", "Stop/EOD/BE"],
            [[r["label"], r["n_trades"], _money(r["gross_profit_usd"]), _money(r["gross_loss_usd"]), _money(r["net_usd"]),
              _money(r["expectancy_usd"]), r["expectancy_R"], r["profit_factor"], _pct(r["win_rate"]),
              _money(r["max_drawdown_usd"]), _pct(r["max_drawdown_pct"]), r["average_holding_minutes"],
              r["longest_losing_streak"], r["partial_targets_reached"],
              f"{r['stop_exit_count']}/{r['eod_exit_count']}/{r['break_even_exit_count']}"] for r in summaries],
        ), "",
        "## Fixed-dollar risk scenarios", "",
        "Position size is calculated from the original stop distance: `lots = risk / (ATR stop distance × 100)`. Net USD values below are actual scenario estimates; complete expectancy, PF, drawdown, losing-streak and exit-count metrics are in `usd_fixed_risk_scenarios.csv`.", "",
        _md_table(
            ["Architecture", "$10 net", "$25 net", "$50 net", "$100 net", "$50 expectancy", "$50 PF", "$50 max DD"],
            [[r["label"], *[_money(usd["variants"][r["variant"]]["fixed_dollar_risk"][risk]["net_usd"]) for risk in ("10", "25", "50", "100")],
              _money(usd["variants"][r["variant"]]["fixed_dollar_risk"]["50"]["expectancy_usd"]),
              usd["variants"][r["variant"]]["fixed_dollar_risk"]["50"]["profit_factor"],
              _money(usd["variants"][r["variant"]]["fixed_dollar_risk"]["50"]["max_drawdown_usd"])] for r in summaries],
        ), "",
        "## Winner concentration, costs and chronological cohorts", "",
        _md_table(
            ["Architecture", "Net after top 2", "Net after top 10% winners", "Top-10% winner share", "Net at 2× costs", "Dev R", "Val R", "OOS R"],
            [[r["label"], _money(r["net_after_top_2_removed_usd"]), _money(r["net_after_top_10pct_winners_removed_usd"]),
              r["top_10pct_winners_winner_share_pct"], _money(r["net_usd_x2"]),
              stats["cohorts"][r["variant"]]["dev"]["mean"], stats["cohorts"][r["variant"]]["val"]["mean"],
              stats["cohorts"][r["variant"]]["oos"]["mean"]] for r in summaries],
        ), "",
        "Winner removal uses net USD per 1.00 lot and recomputes the remaining ledger. Top-10% removal uses the ceiling of 10% of winners. Full top-1/2/5/10/20 and percentage-removal metrics are in `concentration.csv`.", "",
        "## Paired statistical comparison versus EOD-only", "",
        _md_table(
            ["Architecture", "Paired mean R", "95% t CI R", "Raw p", "Holm p", "Paired USD/lot mean", "Dev/val/OOS paired R"],
            [[r["label"], stats["paired_vs_eod"][r["variant"]]["mean"], stats["paired_vs_eod"][r["variant"]]["t_ci95"],
              stats["paired_vs_eod"][r["variant"]]["p_value"], stats["paired_vs_eod"][r["variant"]]["holm_p_value"],
              stats["paired_vs_eod"][r["variant"]]["paired_usd_per_lot_mean_difference"],
              [stats["paired_vs_eod"][r["variant"]]["by_cohort"][c]["mean"] for c in ("dev", "val", "oos")]]
             for r in summaries if r["variant"] != X.EOD_KEY],
        ), "",
        "Holm correction covers every non-EOD architecture. Block-bootstrap intervals and cohort-level statistics are in `statistical_tests.csv/.json`. A high full-sample net profit alone is not a winning criterion.", "",
        "## USD reconciliation", "",
        f"All {len(results['usd_reconciliation'])} baseline and fixed-risk reconciliation rows passed: {all(r['reconciled'] for r in results['usd_reconciliation'])}. "
        "The reconciliation checks initial versus exit volume, gross P&L, costs and net P&L at the leg and trade levels. See `usd_reconciliation.csv` and `legs/` for the underlying records.", "",
        "## Decision rules and verdict", "",
        _md_table(["Rule", "Requirement"], [[key, value] for key, value in decision["rules"].items() if key != "material_drawdown_threshold"]), "",
        _md_table(
            ["Candidate", "2× costs positive", "Winner resilient", "Drawdown rule", "Cohorts consistent", "Holm improvement", "Meets all"],
            [[c["variant"], c["flags"]["positive_after_2x_costs"], c["flags"]["winner_resilience"],
              c["flags"]["drawdown_rule"], c["flags"]["cohort_consistency"], c["flags"]["statistical_improvement"],
              c["meets_all_decision_rules"]] for c in decision["candidates"]],
        ), "",
        f"**Verdict: {decision['verdict']['outcome']}.** {decision['verdict']['rationale']}", "",
        "If a candidate is carried forward, it requires prospective paper validation with verified commission and swap. This exploratory result does not justify live deployment.", "",
        "## Deliverables and reproduction", "",
        "- `config.json`: frozen entries, architectures, costs, splits, decision rules and command.",
        "- `trades/` and `legs/`: trade-level and exit-leg CSVs for every architecture.",
        "- `summary_metrics.csv/.json`, `architecture_comparison.csv`, `usd_accounting.json`, `usd_reconciliation.csv`, `concentration.csv`, `cost_sensitivity.csv`, `cohort_metrics.csv`, and `statistical_tests.csv/.json`.",
        "- `charts/`: equity curves, drawdowns, partial-target counts and cohort expectancy.",
        "- `manifest.json` and `reproducibility.json`: deterministic hashes and repeat verification.", "",
        f"Run from the repository root: `{results['config']['reproducibility']['command']}`", "",
    ]
    (output_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")


def run(output_dir: Path, make_charts: bool = True, db_path: Path = DEFAULT_DB,
        exp004_path: Path = DEFAULT_EXP004) -> dict:
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    frozen = _load_frozen(Path(db_path), Path(exp004_path))
    df, entries = frozen["df"], frozen["entries"]
    print(f"loaded {len(df):,} bars and audited {len(entries)} frozen entries", flush=True)
    rows_by_variant = {}
    for variant in X.VARIANTS:
        rows_by_variant[variant["key"]] = X.make_trade_rows(df, entries, variant)
        print(f"simulated {variant['key']}", flush=True)
    signatures = [[(r["entry_ts"], r["entry_px"], r["stop_dist"], r["side"]) for r in rows]
                  for rows in rows_by_variant.values()]
    if any(signature != signatures[0] for signature in signatures[1:]):
        raise RuntimeError("Entry ledgers differ across Experiment 007 variants")
    stats = X.statistical_validation(rows_by_variant, entries, frozen["source_config"])
    summaries = [X.summary_for_variant(v, rows_by_variant[v["key"]]) for v in X.VARIANTS]
    for row in summaries:
        for multiplier in X.COST_MULTIPLIERS:
            suffix = f"x{multiplier:g}"
            sensitivity = stats["cost_sensitivity"][row["variant"]][suffix]
            row[f"net_usd_{suffix}"] = sensitivity["full"]["net_usd"]
            row[f"expectancy_R_{suffix}"] = sensitivity["full"]["expectancy_R"]
            row[f"oos_expectancy_R_{suffix}"] = sensitivity["oos"]["expectancy_R"]
    usd = X.usd_accounting(rows_by_variant)
    decision = X.apply_decision_rules(summaries, stats)
    reconciliation = _reconciliation_rows(rows_by_variant)
    if not all(row["reconciled"] for row in reconciliation):
        raise RuntimeError("USD/volume reconciliation failed")
    execution_audits = {
        "identical_entry_ledgers_across_variants": True,
        "all_entries_short": all(r["side"] == "short" for rows in rows_by_variant.values() for r in rows),
        "one_trade_per_day": len({r["entry_date"] for r in rows_by_variant[X.EOD_KEY]}) == len(entries),
        "exp006_eod_ledger": _ledger_match(rows_by_variant[X.EOD_KEY], DEFAULT_EXP006 / "trades/B_EOD_only.csv"),
        "exp006_600pip_ledger": _ledger_match(rows_by_variant["TP_600pip"], DEFAULT_EXP006 / "trades/TP_600pip.csv"),
        "exp006_700pip_ledger": _ledger_match(rows_by_variant["TP_700pip"], DEFAULT_EXP006 / "trades/TP_700pip.csv"),
        "all_volume_and_usd_reconciled": all(row["reconciled"] for row in reconciliation),
    }
    for name in ("exp006_eod_ledger", "exp006_600pip_ledger", "exp006_700pip_ledger"):
        if not execution_audits[name]["passed"]:
            raise RuntimeError(f"Baseline audit failed: {name}: {execution_audits[name]}")
    complete_config = _complete_config(frozen)
    complete_config["config_fingerprint"] = config_fingerprint(complete_config)
    results = {
        "meta": {"experiment_id": "EXP007_PARTIAL_PROFIT_TAKING",
                 "created_at": datetime.now(timezone.utc).isoformat(), "research_only": True,
                 "seed": E.BOOTSTRAP_SEED, "source_exp006_run": DEFAULT_EXP006.relative_to(BACKEND_ROOT).as_posix()},
        "config": complete_config, "dataset": frozen["dataset"], "entry_audit": frozen["entry_audit"],
        "exp004_audit": frozen["exp004_audit"], "split_audit": frozen["split_audit"],
        "execution_audits": execution_audits, "summary_metrics": summaries,
        "statistical_validation": stats, "usd_accounting": usd, "usd_reconciliation": reconciliation,
        "decision": decision, "verdict": decision["verdict"],
    }
    _write_json(output_dir / "config.json", complete_config)
    _write_json(output_dir / "results.json", results)
    _write_json(output_dir / "summary_metrics.json", summaries)
    _write_json(output_dir / "statistical_tests.json", stats)
    _write_json(output_dir / "usd_accounting.json", usd)
    _write_csv(output_dir / "summary_metrics.csv", _flatten_summary(summaries))
    _write_csv(output_dir / "architecture_comparison.csv", _flatten_summary(summaries))
    _write_csv(output_dir / "concentration.csv", _flatten_concentration(summaries))
    _write_csv(output_dir / "cost_sensitivity.csv", _flatten_cost(stats))
    _write_csv(output_dir / "statistical_tests.csv", _flatten_stats(stats))
    _write_csv(output_dir / "usd_reconciliation.csv", reconciliation)
    cohort_rows = []
    for variant, cohorts in stats["cohorts"].items():
        for cohort, block in cohorts.items():
            cohort_rows.append({"variant": variant, "cohort": cohort, "n": block["n"],
                                "expectancy_R": block["mean"], "t_ci95_low": block["t_ci95"][0],
                                "t_ci95_high": block["t_ci95"][1], "p_value": block["p_value"]})
    _write_csv(output_dir / "cohort_metrics.csv", cohort_rows)
    lot_rows, risk_rows = _flatten_usd(usd)
    _write_csv(output_dir / "usd_lot_scenarios.csv", lot_rows)
    _write_csv(output_dir / "usd_fixed_risk_scenarios.csv", risk_rows)
    trade_dir, leg_dir = output_dir / "trades", output_dir / "legs"
    all_rows, all_legs = [], []
    for key, rows in rows_by_variant.items():
        _write_csv(trade_dir / f"{key}.csv", rows)
        all_rows.extend(rows)
        for row in rows:
            for leg in row["legs"]:
                all_legs.append({"variant": key, "entry_ts": row["entry_ts"], "entry_date": row["entry_date"],
                                 "cohort": row.get("cohort"), **leg})
    _write_csv(trade_dir / "trades_all_variants.csv", all_rows)
    _write_csv(leg_dir / "legs_all_variants.csv", all_legs)
    for key in rows_by_variant:
        _write_csv(leg_dir / f"{key}.csv", [leg for leg in all_legs if leg["variant"] == key])
    if make_charts:
        _make_charts(output_dir, rows_by_variant, summaries)
    _write_report(output_dir, results)
    content = dict(results)
    content["meta"] = {k: v for k, v in results["meta"].items() if k != "created_at"}
    canonical = json.dumps(X.json_safe(content), sort_keys=True, separators=(",", ":"), allow_nan=False)
    result_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    manifest = {"experiment_id": "EXP007_PARTIAL_PROFIT_TAKING", "results_content_sha256": result_hash,
                "dataset_fingerprint": frozen["dataset"]["fingerprint"],
                "config_fingerprint": complete_config["config_fingerprint"],
                "entry_audit_passed": frozen["entry_audit"]["passed"], "files": {}}
    for path in sorted(output_dir.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            manifest["files"][path.relative_to(output_dir).as_posix()] = _sha(path)
    _write_json(output_dir / "manifest.json", manifest)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--exp004", type=Path, default=DEFAULT_EXP004)
    parser.add_argument("--no-charts", action="store_true")
    args = parser.parse_args()
    results = run(args.output_dir, make_charts=not args.no_charts, db_path=args.db, exp004_path=args.exp004)
    print(f"Wrote Experiment 007 outputs to {Path(args.output_dir).resolve()}")
    for row in results["summary_metrics"]:
        print(f"{row['variant']}: net=${row['net_usd']:,.2f}/lot OOS={row['oos_expectancy_R']:+.3f}R "
              f"verdict={row['meets_all_decision_rules']}")
    print(f"Verdict: {results['verdict']['outcome']}")


if __name__ == "__main__":
    main()
