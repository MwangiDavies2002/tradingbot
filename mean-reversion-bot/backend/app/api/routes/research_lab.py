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
    dataset_id: str | None = None
    dataset_ids: list[str] | None = None      # batch: same config, one run per dataset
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
        out = SVC.validate_config(SVC.normalize_config(body.config), desc, ds.timeframe)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return out


@router.post("/validate-batch")
async def validate_batch(body: dict, db: AsyncSession = Depends(get_db)):
    """Validate one configuration against several datasets at once.
    Returns a per-dataset verdict — incompatible datasets come back with an
    explicit reason instead of being silently skipped."""
    dataset_ids = body.get("dataset_ids") or []
    config = SVC.normalize_config(body.get("config") or {})
    out = []
    for ds_id in dataset_ids:
        ds = await db.get(CsvDataset, ds_id)
        if not ds:
            out.append({"dataset_id": ds_id, "ready": False,
                        "errors": [], "blockers": ["dataset not found"], "warnings": [],
                        "summary": []})
            continue
        desc = dataset_json(ds, extra={"has_volume": await _probe_volume(db, ds.symbol, ds.timeframe),
                                       "span_days": _span_days(ds)})
        try:
            verdict = SVC.validate_config(_effective_config(config, desc), desc, ds.timeframe)
        except ValueError as e:
            verdict = {"ready": False, "errors": [str(e)], "blockers": [],
                       "warnings": [], "summary": []}
        out.append({"dataset_id": ds_id, "name": ds.name, "symbol": ds.symbol, **verdict})
    return {"results": out, "usable": sum(1 for r in out if r["ready"]),
            "n_datasets": len(out)}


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

    # ── batch expansion: one or many datasets, same configuration ──
    dataset_ids = list(dict.fromkeys((body.dataset_ids or []) +
                                     ([body.dataset_id] if body.dataset_id else [])))
    if not dataset_ids:
        with _global_lock:
            _running = False
        raise HTTPException(422, "Provide dataset_id or dataset_ids")

    try:
        config = SVC.normalize_config(body.config)
        prepared: list[dict] = []
        rejected: list[dict] = []

        # per-dataset validation — incompatible datasets are rejected with an
        # explicit explanation, never silently skipped, and their data is
        # NEVER merged with another instrument's series
        for ds_id in dataset_ids:
            ds = await db.get(CsvDataset, ds_id)
            if not ds:
                rejected.append({"dataset_id": ds_id, "reason": "dataset not found"})
                continue
            desc = dataset_json(ds, extra={
                "has_volume": await _probe_volume(db, ds.symbol, ds.timeframe),
                "span_days": _span_days(ds)})
            eff_config = _effective_config(config, desc)
            verdict = SVC.validate_config(eff_config, desc, ds.timeframe)
            if not verdict["ready"]:
                rejected.append({"dataset_id": ds_id, "name": ds.name,
                                 "symbol": ds.symbol, "reason": "incompatible",
                                 **verdict})
                continue
            records = await _load_records(db, ds)
            if len(records) < 2000:
                rejected.append({
                    "dataset_id": ds_id, "name": ds.name, "symbol": ds.symbol,
                    "reason": f"incompatible: only {len(records)} candles in the store — "
                              "the lab needs several thousand bars"})
                continue
            fp = config_fingerprint(SVC.fingerprintable_view(eff_config))
            dup = SVC.find_duplicate_run(fp)
            if dup and not body.force:
                rejected.append({
                    "dataset_id": ds_id, "name": ds.name, "symbol": ds.symbol,
                    "reason": "duplicate: this exact configuration has already "
                              "completed successfully on this dataset",
                    "existing_run_id": dup["run_id"], "config_fingerprint": fp,
                    "hint": "pass force=true to run anyway"})
                continue
            prepared.append({"ds": ds, "desc": desc, "config": eff_config,
                             "records": records, "fp": fp})

        if not prepared:
            raise HTTPException(422, {
                "message": "No selected dataset is usable for this configuration",
                "rejected": rejected})

        batch_group = uuid.uuid4().hex[:8]
        runs = []
        for p in prepared:
            ds, desc, eff_config = p["ds"], p["desc"], p["config"]
            run_id = (f"lab_{ds.symbol.replace(' ', '_')[:24]}_"
                      f"{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}")
            runs.append({
                "run_id": run_id,
                "status": "running",
                "stage": "validating + loading candles",
                "family": eff_config["family"],
                "family_label": F.get_family(eff_config["family"])["label"],
                "engine": "lab",
                "batch_group": batch_group,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "symbol": ds.symbol,
                "dataset_id": ds.id,
                "dataset_name": ds.name,
                "row_count": len(p["records"]),
                "config": eff_config,
                "config_fingerprint": p["fp"],
                "code_version": SVC.code_version(),
                "determinism_check": body.determinism_check,
                "data_integrity": _integrity_warnings(p["records"]),
            })
        for run in runs:
            SVC.persist_run_pre(run)
            run.pop("config", None)
            SVC._persist_status(run)
    except HTTPException:
        with _global_lock:
            _running = False
        raise
    except Exception as exc:
        with _global_lock:
            _running = False
        raise HTTPException(500, f"Failed to start the lab run: {type(exc).__name__}: {exc}")

    # execute every selected dataset's run sequentially in one worker thread —
    # each run keeps its own records, config and results (batch isolation)
    def _worker() -> None:
        for i, (run, p) in enumerate(zip(runs, prepared)):
            _execute_run(run, p["records"], body.determinism_check,
                         p["ds"].timeframe, p["desc"], release_lock=(i == len(runs) - 1))

    threading.Thread(target=_worker, name=f"lab-batch-{batch_group}",
                     daemon=True).start()
    return {"runs": runs, "rejected": rejected, "batch_group": batch_group}


def _effective_config(config: dict, desc: dict) -> dict:
    """Per-dataset effective configuration. For supply_demand, an unset/default
    UTC timezone is replaced by the curated instrument's session timezone where
    one exists (session filters and session labels must use the instrument's
    trading clock). The substitution is recorded, never silent."""
    eff = dict(config)
    if config.get("family") == "supply_demand" and \
            config.get("timezone", "UTC") in (None, "", "UTC"):
        spec = resolve_instrument(desc.get("symbol", ""))
        if getattr(spec, "session_tz", None):
            eff["timezone"] = spec.session_tz
            eff["timezone_source"] = (f"curated instrument spec session_tz "
                                      f"({spec.session_tz}); config default UTC overridden")
    return eff


def _integrity_warnings(records: list) -> dict:
    """Per-dataset OHLC/timestamp integrity (Phase 7 step 1) — informational;
    the engines additionally dedupe and report counts."""
    ts = [r[0] for r in records]
    issues: list[str] = []
    if any(b <= a for a, b in zip(ts, ts[1:])):
        issues.append("non-monotonic or duplicate timestamps present (deduplicated at run)")
    n_dup = len(ts) - len(set(ts))
    bad_ohlc = sum(1 for r in records if not (r[3] <= min(r[1], r[4]) and
                                              max(r[1], r[4]) <= r[2] and
                                              min(r[1], r[3], r[4], r[2]) > 0))
    if bad_ohlc:
        issues.append(f"{bad_ohlc} bars violate low ≤ min(open,close) ≤ max(open,close) ≤ high "
                      "(counted and reported; engines use high/low as given)")
    return {"duplicate_timestamps": n_dup, "inconsistent_ohlc_bars": bad_ohlc,
            "notes": issues}


async def _load_records(db: AsyncSession, ds: CsvDataset) -> list:
    result = await db.execute(
        select(Candle.ts, Candle.open, Candle.high, Candle.low, Candle.close, Candle.volume)
        .where(Candle.symbol == ds.symbol, Candle.timeframe == ds.timeframe)
        .order_by(Candle.ts))
    return [
        (int(r.ts.replace(tzinfo=timezone.utc).timestamp())
         if r.ts.tzinfo is None else int(r.ts.timestamp()),
         float(r.open), float(r.high), float(r.low), float(r.close), float(r.volume))
        for r in result.all()
    ]


# status persistence lives here (module-local helper mirroring orb_research)
def _persist_status(run: dict) -> None:
    SVC._persist_status(run)


def _execute_run(run: dict, records: list, determinism_check: bool,
                 timeframe_sec: int, dataset_desc: dict,
                 release_lock: bool = True) -> None:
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
        if release_lock:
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
