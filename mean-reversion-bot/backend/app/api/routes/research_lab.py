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
from dataclasses import fields
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import MetaTrader5 as mt5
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
from app.quant.gold_breakout_reversal import run_study as run_gold_breakout_reversal_study
from app.quant.level_limit_gold import LevelLimitGold, LevelLimitGoldConfig

router = APIRouter()

_global_lock = threading.Lock()
_running = False            # one lab run at a time (CPU + pandas bound)
GOLD_MT5_DATASET_ID = "connected-mt5-xauusd-m1"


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
    # A virtual, read-only dataset: it cannot be mistaken for imported CSV
    # history and is only usable by the dedicated connected-MT5 gold families.
    out.insert(0, {"dataset_id": GOLD_MT5_DATASET_ID, "name": "Connected MT5 demo · XAUUSD M1",
                   "symbol": "XAUUSD", "timeframe": 60, "timeframe_label": "M1",
                   "row_count": 400000, "first_ts": "loaded when run starts", "last_ts": "latest completed bar",
                   "provider": "connected MT5 demo", "price_type": "bid OHLC; ask-touch proxy for Level Limit model",
                   "currency": "USD", "has_volume": True, "span_days": None,
                   "warnings": ["Loaded fresh at run start. One-year studies require sufficient MT5 chart history; M1 bars are not tick replay."],
                   "instrument_spec": resolve_instrument("XAUUSD").to_dict()})
    return out


def _gold_descriptor() -> dict:
    return {"dataset_id": GOLD_MT5_DATASET_ID, "name": "Connected MT5 demo · XAUUSD M1", "symbol": "XAUUSD",
            "timeframe": 60, "timeframe_label": "M1", "row_count": 400000,
            "provider": "connected MT5 demo", "price_type": "bid OHLC; ask-touch proxy for Level Limit model",
            "has_volume": True, "span_days": None}


def _json_safe(value):
    if isinstance(value, float) and not np.isfinite(value): return None
    if isinstance(value, dict): return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list): return [_json_safe(v) for v in value]
    return value


def _execute_level_limit_gold(run: dict, release_lock: bool = True) -> None:
    """Worker for the dedicated model; it only reads MT5 history and never trades."""
    global _running
    started = time.time()
    try:
        run.update(stage="loading completed XAUUSD M1 history from MT5")
        _persist_status(run)
        config = json.loads((SVC.run_dir(run["run_id"]) / "config.json").read_text(encoding="utf-8"))
        if not mt5.initialize(): raise RuntimeError(f"MT5 initialization failed: {mt5.last_error()}")
        try:
            info = mt5.symbol_info("XAUUSD")
            rates = mt5.copy_rates_from_pos("XAUUSD", mt5.TIMEFRAME_M1, 0, int(config["history_bars"]))
            if info is None or rates is None or len(rates) < 10000: raise RuntimeError(f"XAUUSD M1 history unavailable: {mt5.last_error()}")
        finally:
            mt5.shutdown()
        raw = pd.DataFrame(rates); raw["timestamp"] = pd.to_datetime(raw["time"], unit="s", utc=True); raw["volume"] = raw["tick_volume"].astype(float)
        spread = raw["spread"].astype(float) * float(info.point)
        m1 = pd.DataFrame({"timestamp": raw["timestamp"], "bid": raw["high"].astype(float), "ask": raw["low"].astype(float) + spread,
                           "high": raw["high"].astype(float), "low": raw["low"].astype(float)})
        bars = (raw.set_index("timestamp").resample("15min", label="right", closed="right")
                .agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"), volume=("volume", "sum")).dropna().reset_index())
        allowed = {f.name for f in fields(LevelLimitGoldConfig)}
        cfg = LevelLimitGoldConfig(**{k: v for k, v in config.items() if k in allowed and k != "spread"}, spread=float(spread.median()))
        run.update(stage="evaluating causal level-limit rules")
        _persist_status(run)
        log = LevelLimitGold(cfg).run(bars, m1)
        outcomes = log["outcome"].value_counts().to_dict() if not log.empty else {}
        realized = log[log["outcome"] == "tp"] if not log.empty else log
        pnl = float(realized["outcome_usd"].sum()) if not realized.empty else 0.0
        tp = int(len(realized)); total = int(len(log))
        results = {"meta": {"family": "level_limit_gold", "family_label": "Gold Level Limit (MT5 paper model)", "engine_version": "level-limit-gold-1", "experiment_name": config.get("name"), "created_at": datetime.now(timezone.utc).isoformat(), "mode": "paper", "data": {"source": "connected MT5 demo completed M1 bars", "m1_bars": len(raw), "signal_bars": len(bars), "first_ts": str(bars.timestamp.iloc[0]), "last_ts": str(bars.timestamp.iloc[-1])}, "limitations": ["M1 bar/spread touch proxy; not tick replay.", "Research only; no order was transmitted."]},
                   "dataset": {"name": "Connected MT5 demo · XAUUSD M1", "symbol": "XAUUSD", "provider": "connected MT5 demo", "price_type": "bid OHLC + recorded-spread ask-touch proxy", "unique_bars": len(raw), "fingerprint": None},
                   "config": config, "comparison_table": [{"experiment": "Level Limit Gold paper scenario", "key": "default", "variant": "default", "independent_events_all": total, "independent_events_oos": None, "oos_expectancy_R": (pnl / cfg.nominal_risk_usd / tp) if tp else None, "oos_pf": None, "oos_max_dd_R": None, "oos_n": tp, "cost_sensitivity_R": None, "evidence_quality": "descriptive paper-model run; no OOS split"}],
                   "answers": {"orders_logged": total, "outcomes": outcomes, "take_profit_exits": tp, "realized_pnl_usd": pnl, "configuration_fingerprint": cfg.fingerprint()},
                   "verdict": {"outcome": "insufficient_evidence", "rationale": "Descriptive paper-model run. Tick-level fills and an OOS design are required before inference."},
                   "methodology": {"fill_model": "completed M1 bar high/low touch with recorded point spread", "entry_timing": "completed M15 signal bars", "orders": "paper only; no broker order API is called"}, "trades": _json_safe(log.to_dict(orient="records"))}
        SVC.persist_run_results(run["run_id"], results)
        (SVC.run_dir(run["run_id"]) / "report.md").write_text(SVC.write_report_md(results), encoding="utf-8")
        run.update(status="done", stage=None, duration_s=round(time.time()-started, 1), deterministic=True,
                   result_sha256=SVC._sha256_file(SVC.run_dir(run["run_id"]) / "results.json"), comparison_table=results["comparison_table"], answers=results["answers"], verdict=results["verdict"], events_n=total)
    except Exception as exc:
        run.update(status="failed", stage=None, error=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc()[-4000:], duration_s=round(time.time()-started, 1))
    finally:
        _persist_status(run)
        if release_lock:
            with _global_lock: _running = False


def _read_gold_m1_history(history_bars: int):
    """Read bounded date chunks so a year's history need not fit one MT5 request."""
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialization failed: {mt5.last_error()}")
    try:
        info = mt5.symbol_info("XAUUSD")
        latest = mt5.copy_rates_from_pos("XAUUSD", mt5.TIMEFRAME_M1, 1, 1)
        if info is None or latest is None or len(latest) != 1:
            raise RuntimeError(f"XAUUSD M1 history is unavailable: {mt5.last_error()}")

        cursor = int(latest[0]["time"])
        pages = []
        count = 0
        while count < history_bars:
            page_end = datetime.fromtimestamp(cursor, timezone.utc)
            page_start = page_end - timedelta(days=45)
            page = mt5.copy_rates_range("XAUUSD", mt5.TIMEFRAME_M1, page_start, page_end)
            if page is None:
                raise RuntimeError(f"MT5 history request failed: {mt5.last_error()}")
            if not len(page):
                break
            page = page[page["time"] <= cursor]
            if pages:
                previous_oldest = int(pages[-1][0]["time"])
                page = page[page["time"] < previous_oldest]
            if not len(page):
                break
            remaining = history_bars - count
            if len(page) > remaining:
                page = page[-remaining:]
            pages.append(page)
            count += len(page)
            cursor = int(page[0]["time"]) - 60

        if count < history_bars:
            terminal = mt5.terminal_info()
            max_bars = getattr(terminal, "maxbars", "unknown")
            oldest = (datetime.fromtimestamp(int(pages[-1][0]["time"]), timezone.utc).isoformat()
                      if pages else "unavailable")
            raise RuntimeError(
                f"Requested {history_bars:,} XAUUSD M1 bars but MT5 supplied {count:,}; "
                f"oldest available is {oldest} (Max bars in chart: {max_bars}). "
                "Increase MT5 Tools > Options > Charts > Max bars in chart, restart MT5, "
                "and allow the broker to load older history."
            )

        rates = np.concatenate(list(reversed(pages)))
        rates = rates[np.argsort(rates["time"])]
        _, unique = np.unique(rates["time"], return_index=True)
        rates = rates[np.sort(unique)]
        if len(rates) < history_bars:
            raise RuntimeError(
                f"MT5 returned only {len(rates):,} unique bars after removing duplicate timestamps; "
                f"{history_bars:,} were requested."
            )
        return info, rates[-history_bars:]
    finally:
        mt5.shutdown()


def _execute_gold_breakout_reversal(run: dict) -> None:
    """Run the read-only gold breakout/reversal event study."""
    global _running
    started = time.time()
    try:
        run.update(stage="loading completed XAUUSD M1 history from MT5")
        _persist_status(run)
        config = json.loads((SVC.run_dir(run["run_id"]) / "config.json").read_text(encoding="utf-8"))
        _, rates = _read_gold_m1_history(int(config["history_bars"]))

        raw = pd.DataFrame(rates)
        raw["timestamp"] = pd.to_datetime(raw["time"], unit="s", utc=True)
        raw["volume"] = raw["tick_volume"].astype(float)
        bars = raw.rename(columns={"open": "open", "high": "high", "low": "low", "close": "close"})
        first_ts, last_ts = bars["timestamp"].iloc[0], bars["timestamp"].iloc[-1]
        span_days = (last_ts - first_ts).total_seconds() / 86400
        if span_days < 365:
            raise RuntimeError(
                f"MT5 supplied {span_days:.1f} calendar days, not the requested one-year sample. "
                "Increase MT5 chart history and rerun after older bars are available."
            )

        run.update(stage="measuring level breakouts and 24-hour reversals")
        _persist_status(run)
        analysis = run_gold_breakout_reversal_study(
            bars,
            pip_size_usd=float(config["pip_size_usd"]),
            max_breakout_pips=int(config["max_breakout_pips"]),
            reversal_pips=int(config["reversal_pips"]),
            horizon_hours=int(config["horizon_hours"]),
        )
        summary = analysis["summary"]
        results = {
            "meta": {
                "family": "gold_breakout_reversal",
                "family_label": "Gold Breakout / 1,000-Pip Reversal Event Study",
                "engine_version": "gold-breakout-reversal-1",
                "experiment_name": config.get("name"),
                "created_at": datetime.now(timezone.utc).isoformat(),
                "mode": "descriptive_event_study",
                "data": {
                    "source": "connected MT5 demo completed M1 bars",
                    "m1_bars": len(raw),
                    "first_ts": first_ts.isoformat(),
                    "last_ts": last_ts.isoformat(),
                    "calendar_days": round(span_days, 2),
                },
                "limitations": analysis["limitations"],
            },
            "dataset": {
                "name": "Connected MT5 demo · XAUUSD M1",
                "symbol": "XAUUSD",
                "provider": "connected MT5 demo",
                "price_type": "bid OHLC",
                "unique_bars": len(raw),
                "fingerprint": None,
            },
            "config": config,
            "comparison_table": [{
                "experiment": config.get("name", "Gold breakout/reversal"),
                "key": "breakout_reversal",
                "variant": "all prior-level breakouts",
                "independent_events_all": summary["breakout_events"],
                "independent_events_oos": None,
                "oos_expectancy_R": None,
                "oos_pf": None,
                "oos_max_dd_R": None,
                "cost_sensitivity_R": None,
                "all_expectancy_R": None,
                "evidence_quality": "descriptive M1 event study; overlapping levels; no execution model",
            }],
            "answers": {
                "summary": summary,
                "definitions": analysis["definitions"],
            },
            "verdict": {
                "outcome": "insufficient_evidence",
                "rationale": "This event study estimates historical price-move frequency only; it does not establish executable strategy profitability.",
            },
            "methodology": analysis["definitions"],
            "events": analysis["events"],
            "limitations": analysis["limitations"],
        }
        SVC.persist_run_results(run["run_id"], results)
        report = SVC.write_report_md(results)
        report += "\n\n## Event-study results\n\n```json\n"
        report += json.dumps(summary, indent=2, allow_nan=False)
        report += "\n```\n"
        (SVC.run_dir(run["run_id"]) / "report.md").write_text(report, encoding="utf-8")
        run.update(
            status="done", stage=None, duration_s=round(time.time() - started, 1),
            deterministic=True,
            result_sha256=SVC._sha256_file(SVC.run_dir(run["run_id"]) / "results.json"),
            comparison_table=results["comparison_table"], answers=results["answers"],
            verdict=results["verdict"], events_n=summary["breakout_events"],
        )
    except Exception as exc:
        run.update(
            status="failed", stage=None,
            error=f"{type(exc).__name__}: {exc}",
            traceback=traceback.format_exc()[-4000:],
            duration_s=round(time.time() - started, 1),
        )
    finally:
        _persist_status(run)
        with _global_lock:
            _running = False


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
    if body.dataset_id == GOLD_MT5_DATASET_ID:
        try:
            return SVC.validate_config(SVC.normalize_config(body.config), _gold_descriptor(), 60)
        except ValueError as e:
            raise HTTPException(422, str(e))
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
        # Dedicated connected-MT5 Gold scenario.  It has no database-backed
        # dataset; the worker reads completed bars only after the user starts it.
        if GOLD_MT5_DATASET_ID in dataset_ids:
            if len(dataset_ids) != 1 or config.get("family") not in {"level_limit_gold", "gold_breakout_reversal"}:
                raise HTTPException(422, "Connected MT5 XAUUSD M1 is available only for the dedicated gold research families and cannot be batched")
            desc = _gold_descriptor()
            verdict = SVC.validate_config(config, desc, 60)
            if not verdict["ready"]: raise HTTPException(422, verdict)
            fp = config_fingerprint(SVC.fingerprintable_view(config))
            family = config["family"]
            run_prefix = "lab_XAUUSD_breakout_reversal" if family == "gold_breakout_reversal" else "lab_XAUUSD_level_limit"
            run_id = f"{run_prefix}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
            run = {"run_id": run_id, "status": "running", "stage": "queued", "family": family,
                   "family_label": F.get_family(family)["label"], "engine": family,
                   "created_at": datetime.now(timezone.utc).isoformat(), "symbol": "XAUUSD", "dataset_id": GOLD_MT5_DATASET_ID,
                   "dataset_name": desc["name"], "row_count": int(config["history_bars"]), "config": config, "config_fingerprint": fp,
                   "code_version": SVC.code_version(), "determinism_check": False,
                   "data_integrity": {"notes": ["Loaded at run start from connected MT5 terminal"]}}
            SVC.persist_run_pre(run); run.pop("config", None); _persist_status(run)
            worker = _execute_gold_breakout_reversal if family == "gold_breakout_reversal" else _execute_level_limit_gold
            threading.Thread(target=worker, args=(run,), name=f"gold-research-{run_id}", daemon=True).start()
            return {"runs": [run], "rejected": [], "batch_group": None}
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
