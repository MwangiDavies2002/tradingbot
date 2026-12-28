#!/usr/bin/env python3
"""Replay original experiment engines into separate directories and compare trade ledgers.

This is a verification utility, not a replacement for the master account simulation.
Original experiment directories are never used as output destinations.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd

from app.quant.lab import exp005_exit as E
from app.quant.lab import service as S
from app.quant.lab.master_rerun import CSV_SOURCES, LAB_SOURCES, read_json

BACKEND_ROOT = Path(__file__).resolve().parents[1]
NUMERIC_FIELDS = (
    "entry_px", "exit_px", "stop_dist", "initial_risk_usd_per_lot",
    "gross_usd_per_lot", "spread_cost_usd_per_lot", "slippage_cost_usd_per_lot",
    "commission_usd_per_lot", "swap_usd_per_lot", "cost_usd_per_lot_snapshot",
    "net_usd_per_lot", "net_usd_per_lot_snapshot", "net_R_snapshot",
)
TEXT_FIELDS = ("entry_ts", "exit_ts", "side", "exit_reason", "variant")


def _dump(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(E.json_safe(value), indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _close(left: Any, right: Any) -> bool:
    if left is None or right is None:
        return left is None and right is None
    try:
        if pd.isna(left) and pd.isna(right):
            return True
    except (TypeError, ValueError):
        pass
    try:
        return math.isclose(float(left), float(right), rel_tol=1e-9, abs_tol=1e-6)
    except (TypeError, ValueError):
        return str(left) == str(right)


def _compare_records(old: list[dict], new: list[dict], label: str) -> dict:
    old = sorted(old, key=lambda row: (str(row.get("entry_ts", "")), str(row.get("variant", ""))))
    new = sorted(new, key=lambda row: (str(row.get("entry_ts", "")), str(row.get("variant", ""))))
    mismatches: list[dict] = []
    if len(old) != len(new):
        mismatches.append({"field": "count", "old": len(old), "new": len(new)})
    for index, (before, after) in enumerate(zip(old, new)):
        for field in TEXT_FIELDS:
            if field in before or field in after:
                if str(before.get(field, "")) != str(after.get(field, "")):
                    mismatches.append({"index": index, "field": field,
                                       "old": before.get(field), "new": after.get(field)})
        for field in NUMERIC_FIELDS:
            if field in before or field in after:
                if not _close(before.get(field), after.get(field)):
                    mismatches.append({"index": index, "field": field,
                                       "old": before.get(field), "new": after.get(field)})
        if "legs_json" in before or "legs_json" in after:
            try:
                old_legs = json.loads(before.get("legs_json") or "[]")
                new_legs = json.loads(after.get("legs_json") or "[]")
            except (TypeError, json.JSONDecodeError):
                old_legs, new_legs = before.get("legs_json"), after.get("legs_json")
            if not _close(old_legs, new_legs):
                mismatches.append({"index": index, "field": "legs_json"})
        if len(mismatches) >= 25:
            break
    return {"label": label, "passed": not mismatches, "old_rows": len(old),
            "new_rows": len(new), "mismatches": mismatches[:25]}


def _compare_lab(experiment: str, output: Path, records: list) -> dict:
    source_path = BACKEND_ROOT / "data/bench/lab/runs" / LAB_SOURCES[experiment] / "results.json"
    original = read_json(source_path)
    # Bootstrap changes statistical summaries, not generated trades. Disable it for
    # the long lab-grid replay; the original statistical artifacts are preserved
    # separately by the master rerun.
    replay_config = json.loads(json.dumps(original["config"]))
    replay_config["bootstrap"] = {**(replay_config.get("bootstrap") or {}), "enabled": False}
    regenerated = S.execute_experiment(replay_config, records, 60, original["dataset"])
    _dump(output / "results.json", regenerated)
    comparisons = []
    new_by_key = {variant["key"]: variant for variant in regenerated["variants"]}
    for old_variant in original["variants"]:
        new_variant = new_by_key.get(old_variant["key"])
        if new_variant is None:
            comparisons.append({"label": old_variant["key"], "passed": False,
                                "mismatches": [{"field": "variant", "old": True, "new": False}]})
            continue
        old_rows = old_variant["usd_accounting"]["ledger"]
        new_rows = (new_variant.get("usd_accounting") or {}).get("ledger") or []
        comparisons.append(_compare_records(old_rows, new_rows, old_variant["key"]))
    return {"experiment": experiment, "passed": all(item["passed"] for item in comparisons),
            "variants": comparisons, "regenerated_results": str(output / "results.json"),
            "bootstrap": "disabled for trade-ledger replay; original statistical artifacts preserved separately"}


def _compare_csv(experiment: str, directory: str, output: Path) -> dict:
    script = {
        "005": "run_exp005_exit_architecture.py",
        "006": "run_exp006_fixed_tp_ladder.py",
        "007": "run_exp007_partial.py",
    }[experiment]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND_ROOT)
    command = [sys.executable, str(BACKEND_ROOT / "scripts" / script),
               "--output-dir", str(output), "--no-charts"]
    completed = subprocess.run(command, cwd=BACKEND_ROOT, env=env,
                               capture_output=True, text=True)
    (output / "runner_stdout.txt").write_text(completed.stdout, encoding="utf-8")
    (output / "runner_stderr.txt").write_text(completed.stderr, encoding="utf-8")
    if completed.returncode:
        return {"experiment": experiment, "passed": False,
                "error": f"runner exited {completed.returncode}", "output": str(output)}
    original_path = BACKEND_ROOT / "experiments" / directory / "trades/trades_all_variants.csv"
    regenerated_path = output / "trades/trades_all_variants.csv"
    old = pd.read_csv(original_path).to_dict(orient="records")
    new = pd.read_csv(regenerated_path).to_dict(orient="records")
    comparison = _compare_records(old, new, "trades_all_variants")
    return {"experiment": experiment, "passed": comparison["passed"],
            "comparison": comparison, "regenerated_directory": str(output)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--lab-only", action="store_true")
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    records = E.load_xauusd_records(BACKEND_ROOT / "data/local.db")
    results = []
    for experiment in ("003", "004"):
        print(f"replaying lab experiment {experiment}", flush=True)
        results.append(_compare_lab(experiment, output / f"exp{experiment}", records))
    if not args.lab_only:
        for experiment, directory in CSV_SOURCES.items():
            print(f"replaying experiment {experiment}", flush=True)
            results.append(_compare_csv(experiment, directory, output / f"exp{experiment}"))
    payload = {"passed": all(item["passed"] for item in results), "results": results,
               "scope": "Original engines replayed into separate verification directories; lab bootstrap is disabled only for trade-ledger comparison, and master account ledgers remain immutable inputs."}
    _dump(output / "source_verification.json", payload)
    print(json.dumps({"passed": payload["passed"],
                      "experiments": [{"experiment": item["experiment"], "passed": item["passed"]}
                                      for item in results]}, indent=2), flush=True)
    if not payload["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
