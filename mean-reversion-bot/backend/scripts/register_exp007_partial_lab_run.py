#!/usr/bin/env python3
"""Expose the completed Experiment 007 partial-exit study through the local Lab.

This writes only data/bench/lab/runs. It does not call SVC.persist_status or
mirror_run, so no remote database or deployed environment is modified.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from app.quant.lab import exp007_partial as P

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SOURCE = BACKEND_ROOT / "experiments/exp007_partial_profit_taking"
EXP006_LAB = BACKEND_ROOT / "data/bench/lab/runs/lab_XAUUSD_exp006_fixed_tp_ladder"
RUNS = BACKEND_ROOT / "data/bench/lab/runs"
DEFAULT_RUN_ID = "lab_XAUUSD_exp007_partial_profit_taking"


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _dump(path: Path, value) -> None:
    path.write_text(json.dumps(P.json_safe(value), indent=1, allow_nan=False) + "\n", encoding="utf-8")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _max_dd(values) -> float | None:
    values = np.asarray(list(values), dtype=float)
    values = values[np.isfinite(values)]
    if not len(values):
        return None
    cumulative = np.concatenate(([0.0], np.cumsum(values)))
    return float(np.max(np.maximum.accumulate(cumulative) - cumulative))


def _comparison_rows(source: dict, source_config: dict) -> list[dict]:
    rows = []
    stats = source["statistical_validation"]
    variants = {v["key"]: v for v in source_config["architecture_variants"]}
    candidates = {c["variant"]: c for c in source["decision"]["candidates"]}
    for summary in source["summary_metrics"]:
        key = summary["variant"]
        trade_rows = pd.read_csv(SOURCE / "trades" / f"{key}.csv")
        oos_r = trade_rows.loc[trade_rows["cohort"] == "oos", "net_R_snapshot"].to_numpy()
        cohorts = stats["cohorts"][key]
        means = [cohorts[c]["mean"] for c in ("dev", "val", "oos")]
        corrected_p = cohorts["oos"].get("bonferroni_p_value")
        paired = stats["paired_vs_eod"].get(key)
        candidate = candidates.get(key)
        if key == "B_EOD_only":
            evidence = "EOD-only benchmark; exploratory"
        elif candidate and candidate["meets_all_decision_rules"]:
            evidence = "meets all prespecified robustness gates"
        elif all(v is not None and v > 0 for v in means) and corrected_p is not None and corrected_p < 0.05:
            evidence = "consistent POSITIVE across cohorts; Bonferroni significant"
        elif paired and paired["mean"] is not None and paired["mean"] > 0 and paired["holm_p_value"] < 0.05:
            evidence = "positive paired result versus EOD; Holm significant"
        elif all(v is not None and v < 0 for v in means):
            evidence = "consistent NEGATIVE across cohorts; exploratory"
        else:
            evidence = "mixed/insufficient across cohorts; exploratory"
        sensitivity = stats["cost_sensitivity"][key]
        cost_delta = None
        if (sensitivity.get("x2", {}).get("oos", {}).get("expectancy_R") is not None
                and sensitivity.get("x1.5", {}).get("oos", {}).get("expectancy_R") is not None):
            cost_delta = (sensitivity["x2"]["oos"]["expectancy_R"]
                          - sensitivity["x1.5"]["oos"]["expectancy_R"])
        variant = variants[key]
        rows.append({
            "experiment": summary["label"], "key": key, "variant": summary["architecture"],
            "target_pips": variant.get("target_pips"),
            "partial_targets": variant.get("partial_targets"),
            "break_even_after_first": variant.get("break_even_after_first", False),
            "independent_events_all": summary["n_trades"],
            "independent_events_oos": summary["oos_n_trades"],
            "oos_expectancy_R": summary["oos_expectancy_R"],
            "oos_pf": summary["oos_profit_factor"], "oos_max_dd_R": _max_dd(oos_r),
            "oos_n": summary["oos_n_trades"], "oos_p": cohorts["oos"]["p_value"],
            "oos_bonferroni_p": corrected_p,
            "paired_holm_p_vs_eod": None if paired is None else paired["holm_p_value"],
            "cost_sensitivity_R": cost_delta, "evidence_quality": evidence,
            "meets_all_decision_rules": None if candidate is None else candidate["meets_all_decision_rules"],
            "usd_net_per_lot": summary["net_usd"],
            "usd_expectancy_per_lot": summary["expectancy_usd"],
            "usd_max_dd_per_lot": summary["max_drawdown_usd"],
        })
    return rows


def _chart_payload() -> dict:
    curves = []
    for variant in P.VARIANTS:
        key = variant["key"]
        rows = pd.read_csv(SOURCE / "trades" / f"{key}.csv")
        cumulative_r = cumulative_usd = peak_r = peak_usd = 0.0
        points = []
        for row in rows.to_dict(orient="records"):
            cumulative_r += float(row["net_R_snapshot"])
            cumulative_usd += float(row["net_usd_per_lot_snapshot"])
            peak_r = max(peak_r, cumulative_r)
            peak_usd = max(peak_usd, cumulative_usd)
            points.append({
                "time": row["entry_ts"], "equity_r": cumulative_r, "equity_usd": cumulative_usd,
                "drawdown_r": peak_r - cumulative_r, "drawdown_usd": peak_usd - cumulative_usd,
            })
        curves.append({"label": key, "points": points})
    return {
        "equity_curves": curves,
        "png": {
            "equity_curves": "charts/equity_curves.png", "drawdowns": "charts/drawdowns.png",
            "partial_targets": "charts/partial_targets.png",
            "cohort_expectancy": "charts/cohort_expectancy.png",
        },
    }


def _validate_source(source: dict, reproducibility: dict) -> None:
    assert source["entry_audit"]["passed"]
    assert source["exp004_audit"]["passed"]
    assert source["split_audit"]["passed"]
    assert source["execution_audits"]["all_volume_and_usd_reconciled"]
    assert all(row["reconciled"] for row in source["usd_reconciliation"])
    assert source["verdict"]["outcome"] == "no_robust_improvement"
    assert reproducibility["results_content_match"] is True


def register(run_id: str = DEFAULT_RUN_ID, force: bool = False) -> Path:
    source_results = _json(SOURCE / "results.json")
    source_config = _json(SOURCE / "config.json")
    exp006_results = _json(EXP006_LAB / "results.json")
    exp006_status = _json(EXP006_LAB / "status.json")
    reproducibility = _json(SOURCE / "reproducibility.json")
    _validate_source(source_results, reproducibility)

    run_dir = RUNS / run_id
    if run_dir.exists() and any(run_dir.iterdir()):
        if not force:
            raise FileExistsError(f"Lab run {run_id} already exists; refusing to overwrite an immutable snapshot")
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    for path in SOURCE.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(SOURCE)
        if relative.as_posix() in {"results.json", "config.json", "report.md", "manifest.json"}:
            continue
        destination = run_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    shutil.copy2(SOURCE / "manifest.json", run_dir / "source_manifest.json")
    shutil.copy2(SOURCE / "report.md", run_dir / "report.md")
    shutil.copy2(SOURCE / "config.json", run_dir / "config.json")

    comparison = _comparison_rows(source_results, source_config)
    answers = {
        "primary_comparison": source_results["statistical_validation"]["primary_comparison"],
        "decision": source_results["decision"],
        "summary_metrics": source_results["summary_metrics"],
        "statistical_validation": source_results["statistical_validation"],
        "usd_accounting": source_results["usd_accounting"],
        "entry_audit": source_results["entry_audit"],
        "exp004_audit": source_results["exp004_audit"],
        "split_audit": source_results["split_audit"],
        "execution_audits": source_results["execution_audits"],
        "reproducibility": reproducibility,
    }
    verdict = dict(source_results["verdict"])
    verdict["research_only"] = True
    verdict["deployment_note"] = "Do not deploy live; this is exploratory research."

    dataset = dict(source_results["dataset"])
    dataset.update({
        "dataset_id": exp006_results["dataset"].get("dataset_id"),
        "name": exp006_results["dataset"].get("name"),
        "timeframe": 60, "timeframe_label": "M1",
        "row_count": source_results["dataset"]["unique_bars"],
        "first_ts": source_results["dataset"]["span"][0], "last_ts": source_results["dataset"]["span"][1],
    })
    meta = {
        "engine": "lab", "engine_version": "exp007-partial-1.0.0",
        "family": "exp007_partial_profit_taking",
        "family_label": "Experiment 007 — Partial profit-taking and runner management",
        "experiment_name": "Experiment 007 — Partial profit-taking for frozen Experiment 006 Short B",
        "created_at": source_results["meta"]["created_at"], "seed": source_results["meta"]["seed"],
        "code_version": {"label": "exp007-partial-1.0.0",
                         "module_sha256": _sha(BACKEND_ROOT / "app/quant/lab/exp007_partial.py")[:12]},
    }
    events = pd.read_csv(SOURCE / "trades/trades_all_variants.csv").to_dict(orient="records")
    methodology = {
        "frozen_entry": source_config["frozen_entry"],
        "exit_definitions": source_config["exit_definitions"],
        "contract_and_usd": source_config["contract_and_usd"], "costs": source_config["costs"],
        "splits": source_config["splits"], "bootstrap": source_config["bootstrap"],
        "statistical_testing": source_config["statistical_testing"],
        "decision_rules": source_config["decision_rules"],
        "oos_exposure": source_config["splits"]["oos_status"],
        "entry_replay": source_results["entry_audit"], "exp004_audit": source_results["exp004_audit"],
        "split_audit": source_results["split_audit"],
        "execution_audits": source_results["execution_audits"],
        "preservation": source_config["preservation"],
    }
    results = {
        "meta": meta, "dataset": dataset, "config": source_config,
        "config_fingerprint": source_config["config_fingerprint"],
        "comparison_table": comparison, "answers": answers, "verdict": verdict,
        "methodology": methodology, "charts": _chart_payload(),
        "data_quality": {
            "entry_audit": source_results["entry_audit"], "exp004_audit": source_results["exp004_audit"],
            "split_audit": source_results["split_audit"],
            "execution_audits": source_results["execution_audits"], "dataset": source_results["dataset"],
        },
        "rerun_verification": {
            "deterministic": bool(reproducibility.get("results_content_match", False)),
            "sha256_results_content": reproducibility.get("primary_results_content_sha256"),
            "repeat_verification": reproducibility,
        },
        "detailed_results": source_results, "events": events,
        "event_records": {
            "count": len(events), "api": f"/api/research-lab/runs/{run_id}/events",
            "format": "JSON array in events.json; paginated by the Lab events endpoint",
            "pagination": {"offset": 0, "limit": 1000, "maximum_limit": 5000},
        },
    }
    _dump(run_dir / "results.json", results)
    _dump(run_dir / "events.json", events)
    _dump(run_dir / "charts.json", results["charts"])
    (run_dir / "execution.log").write_text(
        f"Registered local Experiment 007 partial-exit study from {SOURCE.relative_to(BACKEND_ROOT).as_posix()}; no remote mirror triggered.\n",
        encoding="utf-8")

    status = {
        "run_id": run_id, "status": "done", "stage": None,
        "family": "exp007_partial_profit_taking", "family_label": meta["family_label"],
        "engine": "lab", "batch_group": "exp007-partial-profit",
        "created_at": meta["created_at"], "symbol": "XAUUSD",
        "dataset_id": dataset["dataset_id"], "dataset_name": dataset["name"],
        "row_count": dataset["row_count"], "config_fingerprint": source_config["config_fingerprint"],
        "code_version": meta["code_version"], "determinism_check": True,
        "data_integrity": exp006_status["data_integrity"],
        "config_sha256": _sha(run_dir / "config.json"), "duration_s": None,
        "deterministic": bool(reproducibility.get("results_content_match", False)),
        "result_sha256": _sha(run_dir / "results.json"), "events_sha256": _sha(run_dir / "events.json"),
        "comparison_table": comparison,
        "answers": {"primary_comparison": answers["primary_comparison"], "n_variants": len(comparison),
                    "decision": answers["decision"]},
        "verdict": verdict, "events_n": source_results["entry_audit"]["replayed_trades"],
        "independent_event_dates": source_results["entry_audit"]["replayed_trades"],
        "event_records_n": len(events), "data_fingerprint": dataset["fingerprint"],
        "report_location": f"data/bench/lab/runs/{run_id}/report.md",
        "results_location": f"data/bench/lab/runs/{run_id}/results.json",
        "charts_location": f"data/bench/lab/runs/{run_id}/charts.json",
        "execution_log_location": f"data/bench/lab/runs/{run_id}/execution.log",
        "event_records": results["event_records"],
    }
    _dump(run_dir / "status.json", status)
    return run_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default=DEFAULT_RUN_ID)
    parser.add_argument("--force", action="store_true", help="Replace this script's generated local snapshot")
    args = parser.parse_args()
    run_dir = register(args.run_id, force=args.force)
    print(f"Registered {run_dir}")
    print("Lab history: /api/research-lab/runs")
    print(f"Full results: /api/research-lab/runs/{args.run_id}?full=true")
    print(f"Report: /api/research-lab/runs/{args.run_id}/report")
    print(f"Events: /api/research-lab/runs/{args.run_id}/events")


if __name__ == "__main__":
    main()
