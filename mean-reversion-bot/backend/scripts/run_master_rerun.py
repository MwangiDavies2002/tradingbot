#!/usr/bin/env python3
"""Run the frozen XAUUSD Short Experiments 003–007 with a $50 account.

The original experiment directories are read-only inputs. All new artifacts are
written to a separate master_rerun_003_007 directory.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import shutil
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd

from app.quant.lab.compound_account import AccountScenario, BrokerSpec, simulate_account
from app.quant.lab.master_rerun import (
    COST_MULTIPLIERS, DATASET_FINGERPRINT, FIXED_RISK_USD, RISK_PERCENTAGES,
    STARTING_BALANCE_USD, WINNER_REMOVALS, broker_specs, capital_requirements,
    dataset_months, load_master_sources, read_json, scenario_grid, sha256,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = BACKEND_ROOT / "experiments/master_rerun_003_007"
EXPERIMENT_ORDER = ("003", "004", "005", "006", "007")


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, np.generic):
        return _json_safe(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _dump(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_json_safe(value), indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(rows)
    if fieldnames is not None:
        frame = frame.reindex(columns=fieldnames)
    frame.to_csv(path, index=False)


def _csv_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (np.generic,)):
        value = value.item()
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, float) and not math.isfinite(value):
        return ""
    return value


class _GzipCsvWriter:
    """Streaming deterministic gzip CSV writer (gzip mtime is fixed)."""

    def __init__(self, path: Path):
        self.path = path
        self.raw = None
        self.text = None
        self.writer = None

    def write(self, rows: Iterable[dict[str, Any]]) -> None:
        rows = iter(rows)
        try:
            first = next(rows)
        except StopIteration:
            return
        if self.writer is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.raw = self.path.open("wb")
            compressed = gzip.GzipFile(filename="", mode="wb", fileobj=self.raw, mtime=0)
            self.text = io.TextIOWrapper(compressed, encoding="utf-8", newline="")
            self.writer = csv.DictWriter(self.text, fieldnames=list(first), extrasaction="ignore")
            self.writer.writeheader()
        self.writer.writerow({key: _csv_value(value) for key, value in first.items()})
        for row in rows:
            self.writer.writerow({key: _csv_value(value) for key, value in row.items()})

    def close(self) -> None:
        if self.text is not None:
            self.text.close()
        if self.raw is not None:
            self.raw.close()


def _context(variant: dict[str, Any], scenario: AccountScenario, group: str) -> dict[str, Any]:
    return {
        "experiment": variant["experiment"], "variant": variant["key"], "label": variant["label"],
        "scenario_group": group, "scenario_id": scenario.scenario_id,
        "risk_mode": scenario.risk_mode,
        "risk_percentage": scenario.risk_value if scenario.risk_mode == "percent" else None,
        "fixed_risk_usd": scenario.risk_value if scenario.risk_mode == "fixed" else None,
        "cost_multiplier": scenario.cost_multiplier, "winner_removal": scenario.winner_removal,
        "broker_scenario": scenario.broker_name,
    }


def _cohort_rows(result: dict[str, Any], context: dict[str, Any]) -> list[dict[str, Any]]:
    rows = result["rows"]
    output = []
    for cohort in sorted({row["cohort"] for row in rows}):
        subset = [row for row in rows if row["cohort"] == cohort]
        executed = [row for row in subset if row["executable"]]
        start = subset[0]["starting_balance"]
        end = subset[-1]["ending_balance"]
        output.append({
            **context, "cohort": cohort, "source_signals": len(subset),
            "executed_trades": len(executed),
            "untradeable_signals": sum(1 for row in subset if row["untradeable"]),
            "removed_winners": sum(1 for row in subset if row["removed_winner"]),
            "winning_trades": sum(1 for row in executed if row["account_net_profit_or_loss"] > 1e-9),
            "losing_trades": sum(1 for row in executed if row["account_net_profit_or_loss"] < -1e-9),
            "starting_balance": start, "ending_balance": end,
            "net_profit_loss": round(end - start, 10),
        })
    return output


def _source_config(metadata: dict[str, Any]) -> dict[str, Any]:
    output = {}
    for experiment, item in metadata.items():
        output[experiment] = {
            "config": item["config"], "dataset": item["dataset"],
            "results_path": item.get("results_path", item.get("directory")),
            "results_sha256": item.get("results_sha256", item.get("trades_sha256")),
        }
    return output


def _broker_payload(backend_root: Path, specs: dict[str, BrokerSpec]) -> dict[str, Any]:
    raw = read_json(backend_root / "data/bench/XAUUSD_spec.json")
    return {
        "stored_symbol_spec": raw,
        "provenance": "Stored MT5 symbol specification snapshot; not live-reverified for this rerun",
        "primary_margin_model": "Not assessed: leverage, margin-call and stop-out rules are unavailable",
        "alternative_margin_model": "Explicit assumptions only: leverage 100/200/500, 100% margin-call threshold, stop-out at zero equity",
        "contract_convention": "100 oz per 1.00 lot; established repository pip convention 0.10 USD/oz; do not mix with the unrelated 0.01 macro-study convention",
        "commission": "Unverified and excluded in original ledgers; not asserted to be zero in live trading",
        "swap": "Unverified and excluded in original ledgers; not asserted to be zero in live trading",
        "spread_slippage": "Original snapshot spread/slippage ledgers preserved; 1.5x and 2x multiply modelled costs",
        "specs": {name: {
            "contract_size": spec.contract_size, "volume_min": spec.volume_min,
            "volume_max": spec.volume_max, "volume_step": spec.volume_step,
            "leverage": spec.leverage, "margin_call_ratio": spec.margin_call_ratio,
            "stop_out_ratio": spec.stop_out_ratio,
        } for name, spec in specs.items()},
    }


def _preserve_original_statistics(output: Path, metadata: dict[str, Any]) -> None:
    target = output / "original_statistics"
    for experiment, item in metadata.items():
        destination = target / f"exp{experiment}"
        destination.mkdir(parents=True, exist_ok=True)
        if experiment in {"003", "004"}:
            result = item["result"]
            payload = {
                "experiment": experiment, "config": item["config"], "dataset": item["dataset"],
                "answers": result.get("answers"), "comparison_table": result.get("comparison_table"),
                "verdict": result.get("verdict"),
                "variants": [{
                    "key": variant["key"], "label": variant.get("label"),
                    "cohort_summary": variant.get("cohort_summary"),
                    "events_n": variant.get("events_n"), "trades_n": variant.get("trades_n"),
                } for variant in result.get("variants", [])],
                "oos_notice": "Previously inspected OOS data is not fresh independent confirmation",
            }
            _dump(destination / "original_statistics.json", payload)
        else:
            source = Path(item["directory"])
            for name in ("statistical_tests.json", "statistical_tests.csv", "summary_metrics.json",
                         "summary_metrics.csv", "concentration.csv", "cost_sensitivity.csv"):
                path = source / name
                if path.exists():
                    shutil.copy2(path, destination / name)


def _make_charts(output: Path, equity_rows: list[dict[str, Any]]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for row in equity_rows:
        groups[(row["experiment"], row["risk_mode"], row["risk_percentage"], row["fixed_risk_usd"])].append(row)
    chart_dir = output / "charts"
    chart_dir.mkdir(parents=True, exist_ok=True)
    for (experiment, risk_mode, risk_pct, fixed_risk), rows in sorted(groups.items(), key=lambda item: str(item[0])):
        by_variant: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_variant[row["variant"]].append(row)
        risk_label = f"{risk_pct:g}" if risk_mode == "percent" else f"${fixed_risk:g}"
        for kind, field in (("equity", "balance"), ("drawdown", "drawdown_pct")):
            fig, ax = plt.subplots(figsize=(12, 6))
            for variant, points in sorted(by_variant.items()):
                points = sorted(points, key=lambda point: point["ts"])
                if len(points) > 500:
                    indices = np.linspace(0, len(points) - 1, 500).astype(int)
                    points = [points[index] for index in indices]
                ax.plot([point["ts"] for point in points], [point[field] for point in points],
                        label=variant, linewidth=0.8)
            ax.set(title=f"Experiment {experiment} {risk_mode} {risk_label} — {kind}",
                   xlabel="Cash-flow timestamp", ylabel="USD balance" if kind == "equity" else "Drawdown %")
            ax.tick_params(axis="x", labelrotation=45, labelsize=7)
            ax.legend(fontsize=6, ncol=2)
            fig.tight_layout()
            fig.savefig(chart_dir / f"exp{experiment}_{risk_mode}_{risk_label}_{kind}.png", dpi=130)
            plt.close(fig)


def _write_report(output: Path, summaries: list[dict[str, Any]], sources: list[dict[str, Any]],
                  audit: dict[str, Any], monthly: list[dict[str, Any]], capital: list[dict[str, Any]]) -> None:
    primary = [row for row in summaries if row["scenario_group"] == "primary"
               and row["cost_multiplier"] == 1.0 and row["winner_removal"] == 0
               and row["broker_scenario"] == "stored_snapshot"]
    lines = [
        "# Master XAUUSD Short Experiments 003–007 — $50 account rerun",
        "",
        "## Scope and integrity",
        "",
        "This is a historical account simulation, not a live-trading recommendation. The original entry, exit, dataset, cost, and chronological-split artifacts are preserved. The unrelated macro CPI studies with the same experiment numbers are excluded.",
        "",
        f"Source audit passed: **{audit['passed']}**. Dataset fingerprint: `{DATASET_FINGERPRINT}`. The Exp004 frozen replay and the Exp003 improved/Exp005–007 entry-signature checks are recorded in `entry_audit.json`.",
        "",
        "## Broker feasibility",
        "",
        "The stored XAUUSD snapshot specifies 0.01 minimum lots, 0.01 lot steps, and 10 maximum lots with 100 oz per lot. It is not a live broker revalidation. Leverage, margin-call, and stop-out rules are unavailable; primary runs therefore leave margin unassessed. Separate leverage 100/200/500 scenarios are explicit assumptions, not broker facts. Commission and swap remain unverified and excluded from the original modelled costs.",
        "",
        "A signal is marked untradeable when its risk-sized position is below the broker minimum. Partial target legs are floored and their residual is carried to the final leg; no upward rounding or double-counting is allowed. Depletion caps the account at zero and stops later trades.",
        "",
        "## Headline results (1× costs, no winner removal, stored snapshot)",
        "",
        "| Risk mode | Risk | Best final balance | Worst final balance | Scenarios with executions | Accounts depleted/margin-halted |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for risk_mode in ("percent", "fixed"):
        subset = [row for row in primary if row["risk_mode"] == risk_mode]
        values = sorted({row["risk_percentage"] if risk_mode == "percent" else row["fixed_risk_usd"] for row in subset})
        for value in values:
            rows = [row for row in subset if (row["risk_percentage"] if risk_mode == "percent" else row["fixed_risk_usd"]) == value]
            risk_label = f"{100 * value:g}%" if risk_mode == "percent" else f"${value:g}"
            lines.append(
                f"| {risk_mode} | {risk_label} | {max(row['final_balance'] for row in rows):.2f} | "
                f"{min(row['final_balance'] for row in rows):.2f} | "
                f"{sum(row['executed_trade_count'] > 0 for row in rows)}/{len(rows)} | "
                f"{sum(not row['survived_complete_period'] for row in rows)}/{len(rows)} |")
    lines += [
        "",
        "`survived_complete_period` means the account was not depleted or margin-halted. It does **not** mean every signal was executable; read `executed_trade_count`, `untradeable_signals`, and `tradable_signal_pct` together.",
        "",
        "## Fixed-dollar versus percentage risk",
        "",
        "Fixed-dollar scenarios keep the requested dollar risk constant while equity changes; percentage scenarios resize risk as equity changes. Fixed risk above current equity is flagged, and a loss that would make the account negative is capped at zero with the uncapped value retained for audit. Original fixed-dollar per-lot results did not impose a $50 equity, minimum-lot, margin, or depletion constraint, so their outcomes are not directly interchangeable with these account simulations.",
        "",
        "## Capital required",
        "",
        "The following is the minimum equity needed for every original signal to clear the stored minimum-lot formula before margin and partial-leg constraints. It is a feasibility estimate, not a recommended deposit.",
        "",
        "| Risk % | Minimum across variants | Median across variants | Maximum across variants |",
        "|---:|---:|---:|---:|",
    ]
    for risk_pct in RISK_PERCENTAGES:
        values = [row["minimum_equity_for_all_signals_usd"] for row in capital if row["risk_percentage"] == risk_pct]
        if values:
            lines.append(f"| {100 * risk_pct:g}% | {min(values):.2f} | {float(np.median(values)):.2f} | {max(values):.2f} |")
    lines += [
        "",
        "## Monthly balances and detailed tables",
        "",
        "`monthly_balances.csv` contains every scenario and month, including flat months. `master_comparison.csv` contains the required master table with additional cost, removal, and broker-scenario columns. Per-experiment tables are under `tables/`. Equity and drawdown data are in `equity_curves.csv.gz`; charts are under `charts/`.",
        "",
        "## Interpretation guardrails",
        "",
        "Do not select a winner solely by final balance. Compare execution counts, drawdown, losing streaks, cost multipliers, winner removal, chronological cohorts, and broker constraints. Previously inspected OOS results are not fresh independent confirmation. No strategy should be deployed live from this exploratory simulation alone.",
        "",
    ]
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8")


def _manifest(output: Path) -> None:
    files = {}
    for path in sorted(output.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            files[path.relative_to(output).as_posix()] = sha256(path)
    _dump(output / "manifest.json", {"files": files})


def run(output_dir: Path = DEFAULT_OUTPUT, replay_frozen: bool = True, make_charts: bool = True,
        force: bool = False) -> dict[str, Any]:
    output_dir = Path(output_dir).resolve()
    if output_dir.exists() and any(output_dir.iterdir()):
        if not force:
            raise FileExistsError(f"Refusing to overwrite existing master output: {output_dir}")
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    sources, metadata = load_master_sources(BACKEND_ROOT, replay_frozen=replay_frozen)
    audit = metadata["audit"]
    specs = broker_specs(BACKEND_ROOT)
    scenarios = scenario_grid(specs)
    months_by_experiment = {
        experiment: dataset_months(next(v for v in sources if v["experiment"] == experiment)["dataset"])
        for experiment in EXPERIMENT_ORDER
    }
    start_by_experiment = {
        experiment: next(v for v in sources if v["experiment"] == experiment)["dataset"]["span"][0]
        for experiment in EXPERIMENT_ORDER
    }

    _dump(output_dir / "config.json", {
        "experiment_id": "MASTER_RERUN_003_007", "research_only": True,
        "starting_balance_usd": STARTING_BALANCE_USD,
        "lineage": audit["lineage"], "dataset_fingerprint": DATASET_FINGERPRINT,
        "risk_percentages": RISK_PERCENTAGES,
        "risk_percentage_units": "fraction of current equity; 0.005 = 0.5%, 0.01 = 1%, 0.02 = 2%, 0.05 = 5%",
        "fixed_risk_usd": FIXED_RISK_USD,
        "cost_multipliers": COST_MULTIPLIERS, "winner_removals": WINNER_REMOVALS,
        "source_experiments": _source_config(metadata["metadata"]),
        "scenarios": [{"scenario": scenario.__dict__, "broker": spec.name, "group": group}
                      for scenario, spec, group in scenarios],
        "reproduction": "PYTHONPATH=backend backend/.venv/Scripts/python.exe backend/scripts/run_master_rerun.py --output-dir backend/experiments/master_rerun_003_007",
    })
    _dump(output_dir / "broker_assumptions.json", _broker_payload(BACKEND_ROOT, specs))
    _dump(output_dir / "entry_audit.json", audit)
    _preserve_original_statistics(output_dir, metadata["metadata"])

    summaries: list[dict[str, Any]] = []
    monthly_rows: list[dict[str, Any]] = []
    reconciliation_rows: list[dict[str, Any]] = []
    cohort_rows: list[dict[str, Any]] = []
    equity_rows: list[dict[str, Any]] = []
    writers: dict[str, tuple[_GzipCsvWriter, _GzipCsvWriter]] = {}
    try:
        for experiment in EXPERIMENT_ORDER:
            account_writer = _GzipCsvWriter(output_dir / "ledgers" / f"exp{experiment}_account_ledger.csv.gz")
            leg_writer = _GzipCsvWriter(output_dir / "ledgers" / f"exp{experiment}_leg_ledger.csv.gz")
            writers[experiment] = (account_writer, leg_writer)
            variants = [variant for variant in sources if variant["experiment"] == experiment]
            for variant in variants:
                months = months_by_experiment[experiment]
                for scenario, spec, group in scenarios:
                    result = simulate_account(
                        variant["trades"], spec, scenario, starting_balance=STARTING_BALANCE_USD,
                        months=months, start_ts=start_by_experiment[experiment])
                    context = _context(variant, scenario, group)
                    if not result["reconciliation"]["passed"]:
                        raise RuntimeError(f"Accounting reconciliation failed for {context}: {result['reconciliation']}")
                    summary = {**context, **result["summary"]}
                    summaries.append(summary)
                    account_writer.write([{"scenario_group": group, **row} for row in result["rows"]])
                    leg_writer.write([{"scenario_group": group, **row} for row in result["leg_rows"]])
                    monthly_rows.extend([{**context, **row} for row in result["monthly"]])
                    reconciliation_rows.append({**context, **result["reconciliation"]})
                    cohort_rows.extend(_cohort_rows(result, context))
                    if group == "primary" and scenario.cost_multiplier == 1.0 and scenario.winner_removal == 0:
                        equity_rows.extend([{**context, **point} for point in result["equity_points"]])
                print(f"completed experiment {experiment} variant {variant['key']}", flush=True)
    finally:
        for account_writer, leg_writer in writers.values():
            account_writer.close()
            leg_writer.close()

    capital = capital_requirements(sources, specs)
    _write_csv(output_dir / "account_summary.csv", summaries)
    _dump(output_dir / "account_summary.json", summaries)
    _write_csv(output_dir / "monthly_balances.csv", monthly_rows)
    _write_csv(output_dir / "accounting_reconciliation.csv", reconciliation_rows)
    _write_csv(output_dir / "cohort_account_summary.csv", cohort_rows)
    _write_csv(output_dir / "capital_requirements.csv", capital)
    equity_path = output_dir / "equity_curves.csv.gz"
    equity_writer = _GzipCsvWriter(equity_path)
    equity_writer.write(equity_rows)
    equity_writer.close()

    comparison_fields = [
        "experiment", "variant", "label", "scenario_group", "risk_mode", "risk_percentage", "fixed_risk_usd",
        "starting_balance", "final_balance", "net_profit_loss", "return_pct", "max_drawdown_pct",
        "blow_ups", "survived_complete_period", "cost_multiplier", "winner_removal", "broker_scenario",
    ]
    _write_csv(output_dir / "master_comparison.csv", summaries, comparison_fields + [
        key for key in summaries[0] if key not in comparison_fields])
    primary = [row for row in summaries if row["scenario_group"] == "primary"
               and row["cost_multiplier"] == 1.0 and row["winner_removal"] == 0]
    _write_csv(output_dir / "master_comparison_primary.csv", primary, comparison_fields + [
        key for key in primary[0] if key not in comparison_fields])
    for experiment in EXPERIMENT_ORDER:
        subset = [row for row in summaries if row["experiment"] == experiment]
        _write_csv(output_dir / "tables" / f"exp{experiment}_account_summary.csv", subset)
        _write_csv(output_dir / "tables" / f"exp{experiment}_master_comparison.csv", subset,
                   comparison_fields + [key for key in subset[0] if key not in comparison_fields])

    if make_charts:
        _make_charts(output_dir, equity_rows)
    _write_report(output_dir, summaries, sources, audit, monthly_rows, capital)
    (output_dir / "reproduction_command.txt").write_text(
        "PYTHONPATH=backend backend/.venv/Scripts/python.exe "
        "backend/scripts/run_master_rerun.py "
        "--output-dir backend/experiments/master_rerun_003_007\n",
        encoding="utf-8")
    results = {
        "meta": {"experiment_id": "MASTER_RERUN_003_007", "created_at": datetime.now(timezone.utc).isoformat(),
                 "starting_balance_usd": STARTING_BALANCE_USD, "research_only": True},
        "source_audit": audit, "config": _source_config(metadata["metadata"]),
        "broker_assumptions": _broker_payload(BACKEND_ROOT, specs),
        "variant_count": len(sources), "scenario_count": len(summaries),
        "summary_metrics": summaries, "capital_requirements": capital,
        "accounting_reconciliation": reconciliation_rows,
        "outputs": {
            "account_summary": "account_summary.csv", "master_comparison": "master_comparison.csv",
            "monthly_balances": "monthly_balances.csv", "equity_curves": "equity_curves.csv.gz",
            "ledgers": "ledgers/", "tables": "tables/", "charts": "charts/",
        },
        "oos_notice": "Previously inspected OOS data is not fresh independent confirmation",
    }
    _dump(output_dir / "results.json", results)
    canonical = dict(results)
    canonical["meta"] = {key: value for key, value in canonical["meta"].items() if key != "created_at"}
    content_hash = hashlib.sha256(json.dumps(_json_safe(canonical), sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    _dump(output_dir / "reproducibility.json", {
        "status": "awaiting_independent_repeat", "results_content_sha256": content_hash,
        "results_content_match": None,
    })
    _manifest(output_dir)
    print(f"Wrote master rerun to {output_dir}", flush=True)
    print(f"Variants: {len(sources)}; account scenarios: {len(summaries)}", flush=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--no-replay-frozen", action="store_true")
    parser.add_argument("--no-charts", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    run(args.output_dir, replay_frozen=not args.no_replay_frozen,
        make_charts=not args.no_charts, force=args.force)


if __name__ == "__main__":
    main()
