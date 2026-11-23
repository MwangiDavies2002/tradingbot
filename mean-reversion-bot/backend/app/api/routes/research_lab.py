"""research_lab.py
────────────────────────────────────────────────────────────────────────────────
API routes for the generalized Experiments Lab (research only — no orders,
no live trading, no strategy registration).

Endpoints (prefix /api/research-lab):
  GET  /datasets                    — lab metadata for every uploaded dataset
  GET  /families                    — registered strategy families
  GET  /families/{key}/schema       — parameter schema + default config
  GET  /indicators                  — indicator library docs
  POST /validate                    — validate a config against a dataset
  POST /runs                        — start a run (dedupe by config fingerprint)
  GET  /runs                        — lab run history (immutable snapshots)
  GET  /runs/{run_id}               — run status (+ ?full=true for results/config)
  GET  /runs/{run_id}/report        — markdown report
  GET  /templates                   — reusable experiment templates
  POST /templates                   — save current config as a template
  DELETE /templates/{template_id}   — delete a user template

Long runs execute on a worker thread (one at a time — CPU/pandas bound),
status persisted to data/bench/lab/runs/<run_id>/status.json exactly like the
predeclared families' convention; historical runs stay accessible forever.
"""
from __future__ import annotations

import json
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Candle, CsvDataset
from app.database.session import get_db
from app.quant.lab import families as F
from app.quant.lab import indicators as I
from app.quant.lab import service as SVC
from app.quant.lab.metadata import config_fingerprint, dataset_json, resolve_instrument

router = APIRouter()

_global_lock = threading.Lock()
_running = False            # one lab run at a time (CPU + pandas bound)


# ── schemas ───────────────────────────────────────────────────────────────────

class ValidateRequest(BaseModel):
    dataset_id: str
    config: dict


class RunRequest(BaseModel):
    dataset_id: str
    config: dict
    determinism_check: bool = True
    force: bool = False


class TemplateSave(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    description: str = Field("", max_length=2000)
    config: dict


# ── dataset metadata ──────────────────────────────────────────────────────────

async def _lab_datasets(db: AsyncSession) -> list[dict]:
    result = await db.execute(select(CsvDataset).order_by(CsvDataset.created_at.desc()))
    rows = result.scalars().all()
    out = []
    for ds in rows:
        has_volume = await _probe_volume(db, ds.symbol, ds.timeframe)
        desc = dataset_json(ds, extra={
            "has_volume": has_volume,
            "span_days": _span_days(ds),
            "instrument_spec": resolve_instrument(ds.symbol).to_dict(),
        })
        out.append(desc)
    return out


async def _probe_volume(db: AsyncSession, symbol: str, timeframe: int) -> bool:
    """Cheap volume probe: any bar with volume > 0 in a small sample."""
    try:
        result = await db.execute(
            select(Candle.volume).where(Candle.symbol == symbol,
                                        Candle.timeframe == timeframe).limit(5000))
        vals = [float(v) for (v,) in result.all()]
        return any(v > 0 for v in vals)
    except Exception:
        return False


def _span_days(ds: CsvDataset) -> float | None:
    try:
        return round((ds.last_ts - ds.first_ts).total_seconds() / 86400.0, 1)
    except Exception:
        return None


# ── routes: discovery ─────────────────────────────────────────────────────────

@router.get("/datasets")
async def get_datasets(db: AsyncSession = Depends(get_db)):
    return {"datasets": await _lab_datasets(db)}


@router.get("/families")
async def get_families():
    return {"families": F.family_list()}


@router.get("/families/{key}/schema")
async def get_family_schema(key: str):
    try:
        return F.family_schema(key)
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.get("/indicators")
async def get_indicators():
    from app.quant.lab.conditions import OPS
    return {
        "indicators": [
            {"name": name,
             "params": I.PARAM_SPECS.get(name, {}),
             "doc": I.DOCS.get(name, ""),
             "inputs": I.INPUT_REQUIREMENTS.get(name)}
            for name in sorted(I.SERIES)
        ],
        "raw_series": I.RAW_SERIES,
        "condition_ops": sorted(OPS),
        "notes": "All indicators are causal (value at bar i depends only on bars ≤ i); "
                 "decisions are evaluated on completed bars and orders enter at the next "
                 "bar's open. POC/VAH/VAL value-area series are session-final only and "
                 "cannot be used in intrabar conditions.",
    }


# ── routes: validation ────────────────────────────────────────────────────────

@router.post("/validate")
async def validate(body: ValidateRequest, db: AsyncSession = Depends(get_db)):
    ds = await db.get(CsvDataset, body.dataset_id)
    if not ds:
        raise HTTPException(404, "Dataset not found")
    desc = dataset_json(ds, extra={"has_volume": await _probe_volume(db, ds.symbol, ds.timeframe),
                                   "span_days": _span_days(ds)})
    try:
        out = SVC.validate_config(body.config, desc, ds.timeframe)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return out


# ── routes: runs ──────────────────────────────────────────────────────────────

@router.get("/runs")
async def get_runs():
    return {"runs": SVC.load_runs()}


@router.get("/runs/{run_id}")
async def get_run(run_id: str, full: bool = False):
    status = SVC.load_run(run_id, full=full)
    if not status:
        raise HTTPException(404, "Lab run not found")
    return status


@router.get("/runs/{run_id}/report")
async def get_report(run_id: str):
    path = SVC.run_dir(run_id) / "report.md"
    if not path.exists():
        raise HTTPException(404, "Report not available for this run yet")
    return {"report_md": path.read_text(encoding="utf-8")}


@router.post("/runs")
async def start_run(body: RunRequest, db: AsyncSession = Depends(get_db)):
    global _running
    with _global_lock:
        if _running:
            raise HTTPException(409, "A lab run is already in progress — wait for it to finish")
        _running = True

    try:
        ds = await db.get(CsvDataset, body.dataset_id)
        if not ds:
            raise HTTPException(404, "Dataset not found")

        desc = dataset_json(ds, extra={
            "has_volume": await _probe_volume(db, ds.symbol, ds.timeframe),
            "span_days": _span_days(ds)})
        config = SVC.normalize_config(body.config)
        timeframes_ok = SVC.validate_config(config, desc, ds.timeframe)
        if not timeframes_ok["ready"]:
            raise HTTPException(422, {
                "message": "Configuration is not ready to run",
                **timeframes_ok})

        # load all M1 records for the dataset's symbol up-front (worker thread
        # is pure-compute); naive-UTC timestamps per this codebase's convention
        result = await db.execute(
            select(Candle.ts, Candle.open, Candle.high, Candle.low, Candle.close, Candle.volume)
            .where(Candle.symbol == ds.symbol, Candle.timeframe == ds.timeframe)
            .order_by(Candle.ts))
        records = [
            (int(r.ts.replace(tzinfo=timezone.utc).timestamp())
             if r.ts.tzinfo is None else int(r.ts.timestamp()),
             float(r.open), float(r.high), float(r.low), float(r.close), float(r.volume))
            for r in result.all()
        ]
        if len(records) < 2000:
            raise HTTPException(422, f"Dataset has {len(records)} candles in the store — "
                                     "the lab needs several thousand bars.")

        fp = config_fingerprint(SVC.fingerprintable_view(config))
        dup = SVC.find_duplicate_run(fp)
        if dup and not body.force:
            raise HTTPException(409, {
                "message": "This exact configuration has already completed successfully on this "
                           "dataset — duplicate submission blocked.",
                "existing_run_id": dup["run_id"], "config_fingerprint": fp,
                "hint": "pass force=true to run anyway (e.g. after a code change)"})

        run_id = f"lab_{ds.symbol.replace(' ', '_')[:24]}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        run = {
            "run_id": run_id,
            "status": "running",
            "stage": "validating + loading candles",
            "family": config["family"],
            "family_label": F.get_family(config["family"])["label"],
            "engine": "lab",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "symbol": ds.symbol,
            "dataset_id": ds.id,
            "dataset_name": ds.name,
            "row_count": len(records),
            "config": config,
            "config_fingerprint": fp,
            "code_version": SVC.code_version(),
            "determinism_check": body.determinism_check,
        }
        SVC.persist_run_pre(run)
        run.pop("config", None)     # status.json stays small; config lives in config.json
        SVC._persist_status(run)
    except HTTPException:
        with _global_lock:
            _running = False
        raise
    except Exception as exc:
        with _global_lock:
            _running = False
        raise HTTPException(500, f"Failed to start the lab run: {type(exc).__name__}: {exc}")

    threading.Thread(target=_execute_run,
                     args=(run, records, body.determinism_check, ds.timeframe, desc),
                     name=f"lab-run-{run_id}", daemon=True).start()
    return run


# status persistence lives here (module-local helper mirroring orb_research)
def _persist_status(run: dict) -> None:
    SVC._persist_status(run)


def _execute_run(run: dict, records: list, determinism_check: bool,
                 timeframe_sec: int, dataset_desc: dict) -> None:
    global _running
    run_dir = SVC.run_dir(run["run_id"])
    run_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    try:
        run.update(stage="computing indicators + running the variant grid")
        _persist_status(run)

        config = json.loads((run_dir / "config.json").read_text(encoding="utf-8"))
        results = SVC.execute_experiment(config, records, timeframe_sec, dataset_desc)

        if determinism_check:
            run.update(stage="determinism verification (full second pass)")
            _persist_status(run)
            results2 = SVC.execute_experiment(config, records, timeframe_sec, dataset_desc)
            h1 = SVC.result_content_fingerprint(results)
            h2 = SVC.result_content_fingerprint(results2)
            results["rerun_verification"] = {"deterministic": h1 == h2,
                                             "sha256_results_content": h1}
            if h1 != h2:
                results["rerun_verification"]["sha256_second_run"] = h2

        run.update(stage="persisting results")
        _persist_status(run)
        SVC.persist_run_results(run["run_id"], results)
        results_sha = SVC._sha256_file(run_dir / "results.json")

        headline_rows = results.get("comparison_table") or []
        run.update(
            status="done", stage=None,
            duration_s=round(time.time() - started, 1),
            deterministic=(results.get("rerun_verification") or {}).get("deterministic"),
            result_sha256=results_sha,
            comparison_table=headline_rows,
            answers=results.get("answers"),
            verdict=results.get("verdict"),
            events_n=sum(r.get("events_n", 0) for r in results.get("variants", [])),
            independent_event_dates=(results.get("variants") or [{}])[0].get("independent_event_dates"),
            data_fingerprint=(results.get("dataset") or {}).get("fingerprint"),
        )
    except Exception as exc:  # noqa: BLE001 — surface any failure to the UI
        run.update(status="failed", stage=None,
                   error=f"{type(exc).__name__}: {exc}",
                   traceback=traceback.format_exc()[-4000:],
                   duration_s=round(time.time() - started, 1))
    finally:
        _persist_status(run)
        with _global_lock:
            _running = False


# ── routes: templates ─────────────────────────────────────────────────────────

@router.get("/templates")
async def get_templates():
    return {"templates": SVC.list_templates()}


@router.post("/templates")
async def post_template(body: TemplateSave):
    if not isinstance(body.config, dict):
        raise HTTPException(422, "config must be an object")
    return SVC.save_template(body.name, body.description, body.config)


@router.delete("/templates/{template_id}")
async def remove_template(template_id: str):
    ok = SVC.delete_template(template_id)
    if not ok:
        raise HTTPException(404, "Template not found (seed templates cannot be deleted)")
    return {"deleted": template_id}
