"""Backfill research_run_snapshots from local run directories.

One-off (rerunnable) migration: pushes every local lab and ORB research run
into the research_run_snapshots database table so the Vercel deployment can
read run history, results, charts and reports. Idempotent — rows are upserted
by run_id, local files always win.

Usage (from mean-reversion-bot/backend, with DATABASE_URL configured):
    python scripts/backfill_research_runs_to_db.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app.database.research_run_store import mirror_run  # noqa: E402
from app.quant.lab import service as SVC  # noqa: E402
from app.api.routes import orb_research as ORB  # noqa: E402


def backfill_lab_runs() -> tuple[int, int]:
    mirrored = skipped = 0
    if not SVC.RUNS_DIR.exists():
        return 0, 0
    for d in sorted(SVC.RUNS_DIR.iterdir()):
        status_path = d / "status.json"
        if not status_path.exists():
            continue
        try:
            status = json.loads(status_path.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"  skip {d.name}: unreadable status.json ({exc})")
            skipped += 1
            continue
        mirror_run(d.name, "lab", d, status,
                   results_file="results.json", charts_file="charts.json",
                   report_file="report.md", events_file="events.jsonl.gz",
                   signals_file="signals.jsonl.gz")
        mirrored += 1
    return mirrored, skipped


def backfill_orb_runs() -> tuple[int, int]:
    mirrored = skipped = 0
    for fam_key, fam in ORB.FAMILIES.items():
        runs_dir = fam["runs_dir"]
        if not runs_dir.exists():
            continue
        for d in sorted(runs_dir.iterdir()):
            status_path = d / "status.json"
            if not status_path.exists():
                continue
            try:
                status = json.loads(status_path.read_text(encoding="utf-8"))
            except Exception as exc:
                print(f"  skip {d.name}: unreadable status.json ({exc})")
                skipped += 1
                continue
            status.setdefault("family", fam_key)
            mirror_run(d.name, "orb", d, status,
                       results_file=fam["results_file"],
                       charts_file="charts.json",
                       report_file=fam["report_file"])
            mirrored += 1
    return mirrored, skipped


def main() -> None:
    # Ensure the snapshot table exists (safe no-op when already present).
    from app.database.models import ResearchRunSnapshot
    from app.database.sync_session import sync_engine
    ResearchRunSnapshot.__table__.create(sync_engine, checkfirst=True)

    print("Backfilling lab runs...")
    m, s = backfill_lab_runs()
    print(f"  lab: {m} mirrored, {s} skipped")
    print("Backfilling ORB-family runs...")
    m, s = backfill_orb_runs()
    print(f"  orb: {m} mirrored, {s} skipped")
    print("Done. Verify with: SELECT source, count(*) FROM research_run_snapshots GROUP BY source;")


if __name__ == "__main__":
    main()
