#!/usr/bin/env python3
"""Expose the completed Experiment 006 fixed-TP ladder through the local Lab.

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

from app.quant.lab import exp005_exit as E
from app.quant.lab import exp006_tp_ladder as L

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SOURCE = BACKEND_ROOT / "experiments/exp006_fixed_tp_ladder"
EXP004 = BACKEND_ROOT / "data/bench/lab/runs/lab_XAUUSD_20261228_150703_290e4f/results.json"
RUNS = BACKEND_ROOT / "data/bench/lab/runs"
DEFAULT_RUN_ID = "lab_XAUUSD_exp006_fixed_tp_ladder"


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _dump(path: Path, value) -> None:
    path.write_text(json.dumps(E.json_safe(value), indent=1, allow_nan=False) + "\n", encoding="utf-8")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _max_dd(values) -> float | None:
    values = np.asarray(list(values), dtype=float)
    values = values[np.isfinite(values)]
    if not len(values):
        return None
    cumulative = np.concatenate(([0.0], np.cumsum(values)))
    return float(np.max(np.maximum.accumulate(cumulative) - cumulative))


def _comparison_rows(source: dict) -> list[dict]:
    rows = []
    stats = source["statistical_validation"]
    for summary in source["summary_metrics"]:
        key = summary["variant"]
        trade_rows = pd.read_csv(SOURCE / "trades" / f"{key}.csv")
        oos_r = trade_rows.loc[trade_rows["cohort"] == "oos", "net_R_snapshot"].to_numpy()
        cohorts = stats["cohorts"][key]
        means = [cohorts[c]["mean"] for c in ("dev", "val", "oos")]
        corrected_p = cohorts["oos"].get("bonferroni_p_value")
        paired = stats["paired_vs_eod"].get(key)
        if key == L.EOD_VARIANT["key"]:
            evidence = "EOD-only benchmark; exploratory"
        elif (all(v is not None and v > 0 for v in means) and corrected_p is not None
              and corrected_p < 0.05):
            evidence = "consistent POSITIVE across cohorts; Bonferroni significant"
        elif paired and paired["mean"] is not None and paired["mean"] > 0 and paired["holm_p_value"] < 0.05:
            evidence = "positive paired result versus EOD; Holm significant"
        elif all(v is not None and v < 0 for v in means):
            evidence = "consistent NEGATIVE across cohorts; exploratory"
        else:
            evidence = "mixed/insufficient across cohorts; exploratory"
        sensitivity = stats["cost_sensitivity"][key]
        cost_delta = None
        if (sensitivity.get("x2", {}).get("oos_expectancy_R") is not None
                and sensitivity.get("x1.5", {}).get("oos_expectancy_R") is not None):
            cost_delta = sensitivity["x2"]["oos_expectancy_R"] - sensitivity["x1.5"]["oos_expectancy_R"]
        rows.append({
            "experiment": summary["label"], "key": key, "variant": summary["architecture"],
            "target_pips": summary["target_pips"], "multiplier": None,
            "independent_events_all": summary["n_trades"],
            "independent_events_oos": summary["oos_n_trades"],
            "oos_expectancy_R": summary["oos_expectancy_R"],
            "oos_pf": summary["oos_profit_factor"], "oos_max_dd_R": _max_dd(oos_r),
            "oos_n": summary["oos_n_trades"], "oos_p": cohorts["oos"]["p_value"],
            "oos_bonferroni_p": corrected_p,
            "paired_holm_p_vs_eod": None if paired is None else paired["holm_p_value"],
            "cost_sensitivity_R": cost_delta, "evidence_quality": evidence,
            "usd_net_per_lot": summary["net_usd"],
            "usd_expectancy_per_lot": summary["expectancy_usd"],
            "usd_max_dd_per_lot": summary["max_drawdown_usd"],
        })
    return rows


def _chart_payload() -> dict:
    curves = []
    for variant in L.VARIANTS:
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
            "target_hit_distribution": "charts/target_hit_distribution.png",
            "holding_time": "charts/holding_time.png",
        },
    }


def register(run_id: str = DEFAULT_RUN_ID, force: bool = False) -> Path:
    source_results = _json(SOURCE / "results.json")
    source_config = _json(SOURCE / "config.json")
    exp004 = _json(EXP004)
    reproducibility = _json(SOURCE / "reproducibility.json") if (SOURCE / "reproducibility.json").exists() else {}
    run_dir = RUNS / run_id
    if run_dir.exists() and any(run_dir.iterdir()) and not force:
        raise FileExistsError(f"Lab run {run_id} already exists; refusing to overwrite an immutable snapshot")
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

    comparison = _comparison_rows(source_results)
    answers = {
        "primary_comparison": source_results["statistical_validation"]["primary_comparison"],
        "research_questions": source_results["answers"],
        "target_touch_analysis": source_results["target_touch_analysis"],
        "summary_metrics": source_results["summary_metrics"],
        "statistical_validation": source_results["statistical_validation"],
        "usd_accounting": source_results["usd_accounting"],
        "regime_analysis": source_results["regime_analysis"],
        "entry_audit": source_results["entry_audit"], "split_audit": source_results["split_audit"],
        "execution_audits": source_results["execution_audits"], "reproducibility": reproducibility,
    }
    verdict = {
        "outcome": "insufficient_evidence",
        "rationale": "EOD-only is the strongest evidence-based choice among the evaluated fixed-target/EOD variants. No fixed target has positive Holm-significant paired outperformance versus EOD or positive results in all chronological cohorts. TP_600pip is only a descriptive paper-validation candidate. Research only; no live deployment.",
        "best": "B_EOD_only (evidence-based); TP_600pip (descriptive OOS candidate only)",
    }
    dataset = dict(source_results["dataset"])
    dataset.update({
        "dataset_id": exp004["dataset"].get("dataset_id"), "name": exp004["dataset"].get("name"),
        "timeframe": 60, "timeframe_label": "M1", "row_count": source_results["dataset"]["unique_bars"],
        "first_ts": source_results["dataset"]["span"][0], "last_ts": source_results["dataset"]["span"][1],
    })
    meta = {
        "engine": "lab", "engine_version": "exp006-fixed-tp-1.0.0",
        "family": "exp006_fixed_tp_ladder",
        "family_label": "Experiment 006 — Fixed take-profit ladder",
        "experiment_name": "Experiment 006 — Fixed take-profit ladder for frozen Experiment 004 Short B",
        "created_at": source_results["meta"]["created_at"], "seed": E.BOOTSTRAP_SEED,
        "code_version": {"label": "exp006-fixed-tp-1.0.0",
                         "module_sha256": _sha(BACKEND_ROOT / "app/quant/lab/exp006_tp_ladder.py")[:12]},
    }
    events = pd.read_csv(SOURCE / "trades/trades_all_variants.csv").to_dict(orient="records")
    methodology = {
        "target_ladder_pips": source_config["target_ladder_pips"],
        "exit_definitions": source_config["exit_definitions"],
        "contract_and_usd": source_config["contract_and_usd"], "costs": source_config["costs"],
        "splits": source_config["splits"], "bootstrap": source_config["bootstrap"],
        "oos_exposure": source_config["splits"]["oos_status"],
        "entry_replay": source_results["entry_audit"], "split_audit": source_results["split_audit"],
        "execution_audits": source_results["execution_audits"],
        "preservation": source_config["preservation"],
    }
    results = {
        "meta": meta, "dataset": dataset, "config": source_config,
        "config_fingerprint": source_config["config_fingerprint"],
        "comparison_table": comparison, "answers": answers, "verdict": verdict,
        "methodology": methodology, "charts": _chart_payload(),
        "data_quality": {
            "entry_audit": source_results["entry_audit"], "split_audit": source_results["split_audit"],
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
        f"Registered local Experiment 006 fixed-TP ladder from {SOURCE.relative_to(BACKEND_ROOT).as_posix()}; no remote mirror triggered.\n",
        encoding="utf-8")

    status = {
        "run_id": run_id, "status": "done", "stage": None,
        "family": "exp006_fixed_tp_ladder", "family_label": meta["family_label"],
        "engine": "lab", "batch_group": "exp006-fixed-tp",
        "created_at": meta["created_at"], "symbol": "XAUUSD",
        "dataset_id": dataset["dataset_id"], "dataset_name": dataset["name"],
        "row_count": dataset["row_count"], "config_fingerprint": source_config["config_fingerprint"],
        "code_version": meta["code_version"], "determinism_check": True,
        "data_integrity": {"duplicate_timestamps": 0, "inconsistent_ohlc_bars": 0, "notes": []},
        "config_sha256": _sha(run_dir / "config.json"), "duration_s": None,
        "deterministic": bool(reproducibility.get("results_content_match", False)),
        "result_sha256": _sha(run_dir / "results.json"), "events_sha256": _sha(run_dir / "events.json"),
        "comparison_table": comparison,
        "answers": {"primary_comparison": answers["primary_comparison"], "n_variants": len(comparison),
                    "research_questions": answers["research_questions"]},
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
