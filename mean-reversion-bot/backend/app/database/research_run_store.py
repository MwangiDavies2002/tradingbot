"""research_run_store.py
────────────────────────────────────────────────────────────────────────────────
Cloud mirror for file-persisted research runs (lab + ORB families).

Run artifacts are written to the local filesystem (data/bench/lab/runs/<id>/…,
data/bench/ger40_asian/<id>/…). The Vercel deployment never sees those files
and its own filesystem is ephemeral, so every persist_status call mirrors the
run snapshot into the research_run_snapshots table; read endpoints fall back
to this table when local files are absent.

Design rules:
    - Never raises: mirroring must not break a running experiment, and read
      fallbacks must degrade to the plain 404 path when the DB is unreachable.
    - Oversized artifacts are skipped, not truncated: results.json / charts.json
      over MAX_*_BYTES and gz bundles over MAX_GZ_BYTES are simply not stored
      and the omission is recorded in artifacts_stored.
    - Uses the sync SQLAlchemy session (service code runs on worker threads).
────────────────────────────────────────────────────────────────────────────────
"""
from __future__ import annotations

import json
import logging
import math
from datetime import datetime
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import ResearchRunSnapshot
from app.database.sync_session import SyncSessionLocal

logger = logging.getLogger(__name__)

MAX_RESULTS_BYTES = 12 * 1024 * 1024   # results.json (largest tracked: ~90 MB — skipped)
MAX_CHARTS_BYTES = 6 * 1024 * 1024     # charts.json
MAX_GZ_BYTES = 24 * 1024 * 1024        # events.jsonl.gz / signals.jsonl.gz
MAX_REPORT_BYTES = 4 * 1024 * 1024     # report.md


def _parse_created_at(status: dict) -> Optional[datetime]:
    raw = status.get("created_at")
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


def _sanitize(value):
    """Replace non-finite floats (JSON-illegal Infinity/NaN, emitted by Python's
    json for e.g. an infinite profit_factor) — Postgres JSONB rejects them."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _sanitize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize(v) for v in value]
    return value


def mirror_run(
    run_id: str,
    source: str,
    run_dir: Path,
    status: dict,
    results_file: str = "results.json",
    charts_file: str | None = None,
    report_file: str | None = None,
    events_file: str | None = None,
    signals_file: str | None = None,
) -> None:
    """Upsert one run snapshot from its run directory. Never raises."""
    try:
        status = dict(status)
        status.pop("config", None)  # config is stored separately below
        config_snapshot = None
        cfg_path = run_dir / "config.json"
        if cfg_path.exists():
            try:
                config_snapshot = json.loads(cfg_path.read_text(encoding="utf-8"))
            except Exception:
                config_snapshot = None

        results = _read_json_if_small(run_dir / results_file, MAX_RESULTS_BYTES) \
            if results_file else None
        charts = _read_json_if_small(run_dir / charts_file, MAX_CHARTS_BYTES) \
            if charts_file else None
        report_md = _read_text_if_small(run_dir / report_file, MAX_REPORT_BYTES) \
            if report_file else None
        events_gz = _read_bytes_if_small(run_dir / events_file, MAX_GZ_BYTES) \
            if events_file else None
        signals_gz = _read_bytes_if_small(run_dir / signals_file, MAX_GZ_BYTES) \
            if signals_file else None

        stored = [name for name, value in (
            ("results", results), ("charts", charts), ("report", report_md),
            ("events", events_gz), ("signals", signals_gz),
        ) if value is not None]

        db: Session = SyncSessionLocal()
        try:
            row = db.get(ResearchRunSnapshot, run_id)
            if row is None:
                row = ResearchRunSnapshot(run_id=run_id)
                db.add(row)
            row.source = source
            row.family = status.get("family")
            row.status = status.get("status")
            row.symbol = status.get("symbol")
            row.created_at = _parse_created_at(status)
            row.status_payload = _sanitize(status)
            row.config_snapshot = _sanitize(config_snapshot)
            row.results = _sanitize(results)
            row.charts = _sanitize(charts)
            row.report_md = report_md
            row.events_gz = events_gz
            row.signals_gz = signals_gz
            row.artifacts_stored = stored
            db.commit()
        finally:
            db.close()
    except Exception as exc:  # mirror must never break the run pipeline
        logger.warning("Run snapshot mirror failed for %s: %s", run_id, exc)


def _read_json_if_small(path: Path, cap: int):
    try:
        if not path.exists() or path.stat().st_size > cap:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _read_text_if_small(path: Path, cap: int):
    try:
        if not path.exists() or path.stat().st_size > cap:
            return None
        return path.read_text(encoding="utf-8")
    except Exception:
        return None


def _read_bytes_if_small(path: Path, cap: int):
    try:
        if not path.exists() or path.stat().st_size > cap:
            return None
        return path.read_bytes()
    except Exception:
        return None


def load_status_payloads(source: str) -> list[dict]:
    """All mirrored status payloads for a source, newest first. Never raises."""
    try:
        db: Session = SyncSessionLocal()
        try:
            rows = db.scalars(
                select(ResearchRunSnapshot)
                .where(ResearchRunSnapshot.source == source)
                .order_by(ResearchRunSnapshot.created_at.desc().nullslast())
            ).all()
            return [dict(r.status_payload) for r in rows]
        finally:
            db.close()
    except Exception as exc:
        logger.warning("Run snapshot read failed: %s", exc)
        return []


def load_snapshot(run_id: str) -> Optional[ResearchRunSnapshot]:
    """One mirrored run with its artifacts, or None. Never raises."""
    try:
        db: Session = SyncSessionLocal()
        try:
            return db.get(ResearchRunSnapshot, run_id)
        finally:
            db.close()
    except Exception as exc:
        logger.warning("Run snapshot read failed for %s: %s", run_id, exc)
        return None


def snapshot_to_status(row: ResearchRunSnapshot, full: bool = False) -> dict:
    """Rebuild a status dict (load_run shape) from a mirrored row."""
    status = dict(row.status_payload or {})
    if full:
        if row.results is not None:
            status["results"] = row.results
        if row.config_snapshot is not None:
            status["config_snapshot"] = row.config_snapshot
    return status
