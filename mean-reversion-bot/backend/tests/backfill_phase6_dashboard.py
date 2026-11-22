"""Backfill Phase 6 bench experiments into the dashboard's saved-analyses store.

The Phase 6 runner (tests/run_phase6_experiments.py) wrote results only to
data/bench/phase6/*.json + summary.jsonl. The dashboard's "Saved analyses"
list reads the durable job store data/analysis.sqlite3 (table `analyses`)
via GET /api/analysis/runs, so those runs never appeared.

This script imports each bench run as a complete, read-only analysis row:

- status 'complete', input.source 'import' (matches the dashboard's
  "Imported candles" data source, so nothing fakes a live MT5 run);
- one asset per run with the FULL unchanged validation dict (walk-forward
  folds, holdout, sensitivity, monte carlo, checks, note);
- demo_candidate False, candidates [] and explicit no_trade_reasons, so a
  bench import can never be loaded as an MT5 candidate (mutators guard);
- cost gate preserved: cost_unverified -> eligible_for_execution False.

Insert-only and idempotent (INSERT OR REPLACE on a stable id). Takes the
same process lock as the analysis worker, so it refuses to run while a real
analysis is in progress. It never touches live tables other than inserting
its own rows.

Usage: ./.venv-mt5/Scripts/python.exe tests/backfill_phase6_dashboard.py
"""
import json
import os
import sys
from datetime import datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ["SECRET_KEY"] = os.environ.get("SECRET_KEY", "test")
os.environ["ENVIRONMENT"] = os.environ.get("ENVIRONMENT", "development")
# The interactive shell may export DEBUG=release, which pydantic rejects.
os.environ["DEBUG"] = "false"

from app.quant.jobs import AnalysisJobs  # noqa: E402

BENCH_DIR = BACKEND_ROOT / "data" / "bench" / "phase6"

CHECK_LABELS = {
    "training_has_trades": "training window has trades",
    "all_walk_forward_folds_tested": "all walk-forward folds tested",
    "at_least_100_walk_forward_trades": "at least 100 walk-forward trades",
    "walk_forward_positive": "walk-forward P&L positive",
    "walk_forward_profit_factor_1_2": "walk-forward profit factor >= 1.2",
    "holdout_at_least_20_trades": "holdout has at least 20 trades",
    "holdout_positive": "holdout P&L positive",
    "holdout_profit_factor_1_2": "holdout profit factor >= 1.2",
    "holdout_drawdown_below_20_percent": "holdout drawdown below 20%",
    "doubled_cost_holdout_positive": "doubled-cost holdout positive",
}


def build_row(path: Path) -> tuple:
    payload = json.loads(path.read_text())
    summary, full_validation = payload["summary"], payload["full_validation"]
    symbol, tf, candles = summary["symbol"], summary["timeframe"], summary["candles"]
    created = datetime.fromisoformat(summary["captured_at"]).timestamp()
    run_id = f"phase6-{symbol}-{tf}-{candles}"

    checks = full_validation.get("checks", {})
    reasons = [CHECK_LABELS[k] for k, v in checks.items() if v is False]
    reasons.append(
        "Costs unverified: commission and slippage unknown, phase 4 gate forbids execution"
    )
    reasons.append("Bench import: phase 6 offline experiment, not a live analysis run")

    asset = {
        "status": "complete",
        "timeframe": tf,
        "asset_class": "bench-import",
        "demo_candidate": False,
        "eligible_for_execution": False,
        "cost_unverified": True,
        "costs_confirmed": summary["costs_confirmed"],
        "slippage_confirmed": summary["slippage_confirmed"],
        "no_trade_reasons": reasons,
        "validation": full_validation,
    }
    report = {
        "assets": {symbol: asset},
        "relationships": None,
        "candidates": [],
        "decision_summary": {
            "total_assets": 1,
            "demo_candidates": 0,
            "no_trade": 1,
            "failed": 0,
            "overall_decision": "no_trade",
        },
        "bench": {
            "bench_run": "phase6",
            "bench_file": str(path.relative_to(BACKEND_ROOT.parent)),
            "candles": candles,
            "captured_at": summary["captured_at"],
            "prep_sec": summary["prep_sec"],
            "simulation_sec": summary["simulation_sec"],
            "runtime_sec": summary["runtime_sec"],
            "cost_unverified": summary["cost_unverified"],
            "eligible_for_execution": summary["eligible_for_execution"],
            "selected_strategy": full_validation.get("selected_strategy"),
        },
    }
    data_input = {
        "source": "import",
        "bench": True,
        "bench_run": "phase6",
        "assets": [
            {"symbol": symbol, "timeframe": tf, "candles": candles, "profile": {}}
        ],
    }
    return run_id, created, data_input, report


def main() -> int:
    files = sorted(p for p in BENCH_DIR.glob("*.json") if p.name != "summary.jsonl")
    if not files:
        print(f"No bench files found under {BENCH_DIR}")
        return 1

    store = AnalysisJobs()
    handle = store.process_lock()  # refuse while a live analysis worker runs
    try:
        with store.db() as db:
            running = db.execute(
                "SELECT COUNT(*) FROM analyses WHERE status='running'"
            ).fetchone()[0]
        if running:
            print("Refusing: analysis rows still marked running; recover first")
            return 1

        inserted = []
        for path in files:
            run_id, created, data_input, report = build_row(path)
            with store.db() as db:
                db.execute(
                    "INSERT OR REPLACE INTO analyses "
                    "(id, created, updated, status, stage, progress, input, report, artifacts, cancel) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, 0)",
                    (
                        run_id,
                        created,
                        created,
                        "complete",
                        "phase6 bench import",
                        1.0,
                        json.dumps(data_input),
                        json.dumps(report),
                    ),
                )
            inserted.append(run_id)
        print(f"Imported {len(inserted)} bench runs:")
        for run_id in inserted:
            print(f"  {run_id}")
        return 0
    finally:
        handle.close()


if __name__ == "__main__":
    raise SystemExit(main())
