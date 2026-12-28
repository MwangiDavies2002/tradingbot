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

import asyncio
import json
import gzip
import io
import os
import threading
import time
import traceback
import uuid
from dataclasses import fields
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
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
from app.quant.gold_liquidity_comparison import run_comparison as run_gold_liquidity_comparison
from app.quant.gold_liquidity_comparison import build_report as build_gold_liquidity_report
from app.quant.gold_liquidity_trading_v3 import run_study as run_gold_liquidity_trading_v3
from app.quant.gold_liquidity_trading_v3 import build_report as build_gold_liquidity_trading_v3_report
from app.quant import gold_market_data as GOLD_DATA
from app.quant.level_limit_gold import LevelLimitGold, LevelLimitGoldConfig

router = APIRouter()

_global_lock = threading.Lock()
_running = False            # one lab run at a time (CPU + pandas bound)
GOLD_MT5_DATASET_ID = "connected-mt5-xauusd-m1"
GOLD_CACHE_PATH = GOLD_DATA.CACHE_PATH


@lru_cache(maxsize=64)
def _payload_hash_matches(path: str, expected_hash: str, size: int, modified_ns: int) -> bool:
    source = Path(path)
    stat = source.stat()
    if stat.st_size != size or stat.st_mtime_ns != modified_ns:
        return False
    return SVC._sha256_file(source) == expected_hash


def _verify_payload_integrity(path: Path, expected_hash: str | None) -> None:
    if not expected_hash:
        return
    stat = path.stat()
    if not _payload_hash_matches(str(path.resolve()), expected_hash, stat.st_size, stat.st_mtime_ns):
        raise HTTPException(500, "Stored records failed their SHA-256 integrity check")


# ── schemas ───────────────────────────────────────────────────────────────────

class ValidateRequest(BaseModel):
    dataset_id: str
    config: dict


class RunRequest(BaseModel):
    dataset_id: str | None = None
    dataset_ids: list[str] | None = None      # batch: same config, one run per dataset
    configs: list[dict] | None = None         # batch: one config (own family) per strategy family
    config: dict | None = None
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
    volume_by_series: dict[tuple[str, int], bool] = {}
    for ds in rows:
        series_key = (ds.symbol, ds.timeframe)
        if series_key not in volume_by_series:
            volume_by_series[series_key] = await _probe_volume(db, ds.symbol, ds.timeframe)
        has_volume = volume_by_series[series_key]
        desc = dataset_json(ds, extra={
            "has_volume": has_volume,
            "span_days": _span_days(ds),
            "instrument_spec": resolve_instrument(ds.symbol).to_dict(),
        })
        out.append(desc)
    cache = GOLD_DATA.read_cache_metadata(GOLD_CACHE_PATH)
    if cache:
        first_ts = datetime.fromtimestamp(cache["first_time"], timezone.utc).isoformat()
        last_ts = datetime.fromtimestamp(cache["last_time"], timezone.utc).isoformat()
        row_count = int(cache["row_count"])
        span_days = round((cache["last_time"] - cache["first_time"]) / 86400, 2)
        name = "Stored XAUUSD M1 · MT5 local cache"
        warning = (
            f"{row_count:,} bars are stored locally ({span_days} calendar days; "
            "reused when they cover the requested history). The cache does not auto-refresh."
        )
    else:
        first_ts, last_ts, row_count, span_days = None, None, 0, None
        name = "XAUUSD M1 · MT5 (saved locally after first load)"
        warning = "No local gold history is cached yet. A successful MT5 history load is saved for later runs."
    out.insert(0, {"dataset_id": GOLD_MT5_DATASET_ID, "name": name,
                   "symbol": "XAUUSD", "timeframe": 60, "timeframe_label": "M1",
                   "row_count": row_count, "first_ts": first_ts, "last_ts": last_ts,
                   "provider": "connected MT5 demo + persistent local cache",
                   "price_type": "bid OHLC; ask-touch proxy for Level Limit model",
                   "currency": "USD", "has_volume": True, "span_days": span_days,
                   "warnings": [warning, "One-year studies require at least 365 calendar days; M1 bars are not tick replay."],
                   "instrument_spec": resolve_instrument("XAUUSD").to_dict()})
    return out


def _gold_descriptor() -> dict:
    cache = GOLD_DATA.read_cache_metadata(GOLD_CACHE_PATH)
    row_count = int(cache["row_count"]) if cache else 0
    span_days = round((cache["last_time"] - cache["first_time"]) / 86400, 2) if cache else None
    return {"dataset_id": GOLD_MT5_DATASET_ID,
            "name": "Stored XAUUSD M1 · MT5 local cache" if cache else "XAUUSD M1 · MT5 local cache",
            "symbol": "XAUUSD", "timeframe": 60, "timeframe_label": "M1",
            "row_count": row_count,
            "provider": "connected MT5 demo + persistent local cache",
            "price_type": "bid OHLC; ask-touch proxy for Level Limit model",
            "has_volume": True, "span_days": span_days}


def _json_safe(value):
    if isinstance(value, np.generic): return _json_safe(value.item())
    if isinstance(value, np.ndarray): return _json_safe(value.tolist())
    if isinstance(value, float) and not np.isfinite(value): return None
    if isinstance(value, dict): return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list): return [_json_safe(v) for v in value]
    return value


def _execute_level_limit_gold(run: dict, release_lock: bool = True) -> None:
    """Worker for the dedicated model; it only reads MT5 history and never trades."""
    global _running
    started = time.time()
    try:
        run.update(stage="loading cached XAUUSD M1 history or updating it from MT5")
        _persist_status(run)
        config = json.loads((SVC.run_dir(run["run_id"]) / "config.json").read_text(encoding="utf-8"))
        info, rates = _read_gold_m1_history(int(config["history_bars"]))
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
        cache_meta = GOLD_DATA.read_cache_metadata(GOLD_CACHE_PATH)
        results = {"meta": {"family": "level_limit_gold", "family_label": "Gold Level Limit (MT5 paper model)", "engine_version": "level-limit-gold-1", "experiment_name": config.get("name"), "created_at": datetime.now(timezone.utc).isoformat(), "mode": "paper", "data": {"source": "persistent local XAUUSD M1 cache (updated from MT5 when needed)", "m1_bars": len(raw), "signal_bars": len(bars), "first_ts": str(bars.timestamp.iloc[0]), "last_ts": str(bars.timestamp.iloc[-1])}, "limitations": ["M1 bar/spread touch proxy; not tick replay.", "Research only; no order was transmitted."]},
                   "dataset": {"name": "Stored XAUUSD M1 · MT5 local cache", "symbol": "XAUUSD", "provider": "connected MT5 demo + persistent local cache", "price_type": "bid OHLC + recorded-spread ask-touch proxy", "unique_bars": len(raw), "fingerprint": cache_meta["sha256"] if cache_meta else None},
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


def _require_mt5():
    """Import MetaTrader5 lazily: the package is Windows-only, so importing it at
    module level would prevent the API from starting on other platforms.
    Raises a controlled RuntimeError (surfaced as a 503 by the run executor)
    when the package or its terminal is unavailable instead of faking data."""
    try:
        import MetaTrader5 as mt5
    except ImportError as exc:
        raise RuntimeError(
            "MetaTrader5 is not available on this platform. "
            "The gold M1 history source requires a local MT5 terminal (Windows); "
            "no substitute data source was used."
        ) from exc
    return mt5


def _read_gold_m1_history(history_bars: int):
    """Reuse the persistent cache, fetching and merging MT5 history only as needed."""
    cached = GOLD_DATA.load_cached_rates(GOLD_CACHE_PATH)
    if cached and len(cached[0]) >= history_bars:
        rates, metadata = cached
        return SimpleNamespace(point=float(metadata["point"])), rates[-history_bars:]

    mt5 = _require_mt5()
    if not mt5.initialize():
        cached_count = len(cached[0]) if cached else 0
        raise RuntimeError(
            f"MT5 initialization failed: {mt5.last_error()}. "
            f"The local cache has {cached_count:,} bars; {history_bars:,} are required."
        )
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

        terminal = mt5.terminal_info()
        max_bars = getattr(terminal, "maxbars", "unknown")
    finally:
        mt5.shutdown()

    if pages:
        fetched = np.concatenate(list(reversed(pages)))
        fetched = fetched[np.argsort(fetched["time"])]
        _, unique = np.unique(fetched["time"], return_index=True)
        fetched = fetched[np.sort(unique)]
        rates, metadata = GOLD_DATA.store_rates(
            fetched,
            point=float(info.point),
            path=GOLD_CACHE_PATH,
        )
    elif cached:
        rates, metadata = cached
    else:
        rates = np.empty(0)
        metadata = None

    if len(rates) < history_bars:
        cached_count = len(rates)
        oldest = (datetime.fromtimestamp(int(rates[0]["time"]), timezone.utc).isoformat()
                  if cached_count else "unavailable")
        raise RuntimeError(
            f"Requested {history_bars:,} XAUUSD M1 bars but only {cached_count:,} unique bars "
            f"are available locally and from MT5; oldest available is {oldest} "
            f"(Max bars in chart: {max_bars}). The available bars have been saved locally. "
            "Increase MT5 Tools > Options > Charts > Max bars in chart, restart MT5, "
            "and allow the broker to load older history."
        )
    return SimpleNamespace(point=float(metadata["point"])), rates[-history_bars:]


def _execute_gold_breakout_reversal(run: dict, release_lock: bool = True) -> None:
    """Run the read-only gold breakout/reversal event study."""
    global _running
    started = time.time()
    try:
        run.update(stage="loading cached XAUUSD M1 history or updating it from MT5")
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
                    "source": "persistent local XAUUSD M1 cache (updated from MT5 when needed)",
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
                "fingerprint": GOLD_DATA.read_cache_metadata(GOLD_CACHE_PATH)["sha256"],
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
        if release_lock:
            with _global_lock:
                _running = False


def _execute_gold_liquidity_comparison(run: dict, release_lock: bool = True) -> None:
    """Run the six-category XAUUSD liquidity comparison in the existing Lab store."""
    global _running
    started = time.time()
    run_dir = SVC.run_dir(run["run_id"])
    execution_log = run_dir / "execution.log"

    def log(message: str) -> None:
        with execution_log.open("a", encoding="utf-8") as handle:
            handle.write(f"{datetime.now(timezone.utc).isoformat()} {message}\n")

    try:
        run.update(stage="loading cached XAUUSD M1 history or updating it from MT5")
        _persist_status(run)
        log("Started; loading cached XAUUSD M1 history or updating it from MT5.")
        config = json.loads((run_dir / "config.json").read_text(encoding="utf-8"))
        _, rates = _read_gold_m1_history(int(config["history_bars"]))

        raw = pd.DataFrame(rates)
        raw["timestamp"] = pd.to_datetime(raw["time"], unit="s", utc=True)
        raw["volume"] = raw["tick_volume"].astype(float)
        bars = raw.loc[:, ["timestamp", "open", "high", "low", "close", "volume"]].copy()
        first_ts, last_ts = bars["timestamp"].iloc[0], bars["timestamp"].iloc[-1]
        span_days = (last_ts - first_ts).total_seconds() / 86400
        if span_days < 365:
            raise RuntimeError(
                f"MT5 supplied {span_days:.1f} calendar days, not the requested one-year sample. "
                "Increase MT5 chart history and rerun after older bars are available."
            )
        cache_metadata = GOLD_DATA.read_cache_metadata(GOLD_CACHE_PATH)
        run.update(stage="classifying causal liquidity levels and measuring reversals",
                   row_count=len(raw))
        _persist_status(run)
        log(f"Loaded {len(raw)} M1 bars from {first_ts.isoformat()} through {last_ts.isoformat()} ({span_days:.2f} days).")
        analysis = run_gold_liquidity_comparison(bars, config=config)
        completed_at = datetime.now(timezone.utc).isoformat()
        report_location = f"data/bench/lab/runs/{run['run_id']}/report.md"
        results_location = f"data/bench/lab/runs/{run['run_id']}/results.json"
        charts_location = f"data/bench/lab/runs/{run['run_id']}/charts.json"
        log_location = f"data/bench/lab/runs/{run['run_id']}/execution.log"
        result_categories = analysis["categories"]
        results = {
            "meta": {
                "experiment_id": run["run_id"],
                "experiment_name": config.get("name"),
                "family": "gold_liquidity_comparison",
                "family_label": F.get_family("gold_liquidity_comparison")["label"],
                "engine_version": "gold-liquidity-comparison-1",
                "status": "done",
                "started_at": run["created_at"],
                "completed_at": completed_at,
                "created_at": run["created_at"],
                "mode": "descriptive_event_study",
                "report_location": report_location,
                "results_location": results_location,
                "charts_location": charts_location,
                "execution_log_location": log_location,
                "data": {
                    "source": "persistent local XAUUSD M1 cache (updated from connected MT5 when needed)",
                    "cache_path": str(GOLD_CACHE_PATH.relative_to(SVC.BACKEND_ROOT)),
                    "cache_sha256": cache_metadata["sha256"],
                    "m1_bars": len(raw),
                    "first_ts": first_ts.isoformat(),
                    "last_ts": last_ts.isoformat(),
                    "calendar_days": round(span_days, 2),
                    "duplicate_timestamps": int(raw["timestamp"].duplicated().sum()),
                    "invalid_ohlc_rows": 0,
                    "volume_source": "MT5 tick_volume",
                },
            },
            "dataset": {
                "dataset_id": GOLD_MT5_DATASET_ID,
                "name": "Connected MT5 demo · XAUUSD M1",
                "symbol": "XAUUSD",
                "timeframe": 60,
                "provider": "connected MT5 demo / persistent local cache",
                "price_type": "bid OHLC",
                "unique_bars": len(raw),
                "fingerprint": cache_metadata["sha256"],
                "first_ts": first_ts.isoformat(),
                "last_ts": last_ts.isoformat(),
                "calendar_days": round(span_days, 2),
                "cache_path": str(GOLD_CACHE_PATH.relative_to(SVC.BACKEND_ROOT)),
            },
            "config": config,
            "summary": analysis["summary"],
            "categories": result_categories,
            "comparisons_vs_control": analysis["comparisons_vs_control"],
            "out_of_sample": analysis["out_of_sample"],
            "sensitivity": analysis["sensitivity"],
            "market_regimes": analysis["market_regimes"],
            "statistics": analysis["statistics"],
            "charts": analysis["charts"],
            "definitions": analysis["definitions"],
            "limitations": analysis["limitations"],
            "events": analysis["events"],
            "comparison_table": [
                {
                    "key": key,
                    "experiment": result_categories[key]["label"],
                    "variant": "event-frequency",
                    "multiplier": None,
                    "independent_events_all": result_categories[key]["observed_breakouts"],
                    "independent_events_oos": analysis["out_of_sample"]["out_of_sample"][key]["observed_breakouts"],
                    "oos_expectancy_R": None,
                    "oos_pf": None,
                    "oos_max_dd_R": None,
                    "oos_n": analysis["out_of_sample"]["out_of_sample"][key]["observed_breakouts"],
                    "oos_p": None,
                    "cost_sensitivity_R": None,
                    "all_expectancy_R": None,
                    "evidence_quality": "descriptive event-frequency comparison; no execution model",
                }
                for key in result_categories
            ],
            "answers": {
                "summary": analysis["summary"],
                "categories": result_categories,
                "comparisons_vs_control": analysis["comparisons_vs_control"],
                "out_of_sample": analysis["out_of_sample"],
                "sensitivity": analysis["sensitivity"],
                "market_regimes": analysis["market_regimes"],
                "statistics": analysis["statistics"],
            },
            "verdict": {
                "outcome": "insufficient_evidence",
                "rationale": "This event study estimates historical reversal frequency, not executable strategy profitability. Liquidity information is only supported if the time-block uncertainty and untouched chronological results agree.",
            },
        }
        results = _json_safe(results)
        event_rows = results.pop("events")
        event_path = run_dir / "events.jsonl.gz"
        with gzip.open(event_path, "wt", encoding="utf-8", compresslevel=6) as handle:
            for event in event_rows:
                handle.write(json.dumps(event, separators=(",", ":"), allow_nan=False) + "\n")
        events_location = f"data/bench/lab/runs/{run['run_id']}/events.jsonl.gz"
        events_sha256 = SVC._sha256_file(event_path)
        results["meta"]["events_location"] = events_location
        results["meta"]["events_count"] = len(event_rows)
        results["meta"]["events_sha256"] = events_sha256
        results["event_records"] = {
            "location": events_location,
            "count": len(event_rows),
            "sha256": events_sha256,
            "format": "gzip-compressed JSON Lines",
            "api": f"/api/research-lab/runs/{run['run_id']}/events",
            "pagination": {"offset": 0, "limit": 1000, "maximum_limit": 5000},
        }
        run.update(stage="persisting structured results, charts, report, and execution log")
        _persist_status(run)
        (run_dir / "charts.json").write_text(
            json.dumps(results["charts"], indent=2, allow_nan=False), encoding="utf-8"
        )
        SVC.persist_run_results(run["run_id"], results)
        report = build_gold_liquidity_report(results)
        (run_dir / "report.md").write_text(report, encoding="utf-8")
        log(f"Completed successfully; results and report persisted. {results['summary']['qualifying_breakouts']} qualifying events.")
        run.update(
            status="done", stage=None, duration_s=round(time.time() - started, 1),
            deterministic=False,
            result_sha256=SVC._sha256_file(run_dir / "results.json"),
            report_location=report_location,
            results_location=results_location,
            charts_location=charts_location,
            execution_log_location=log_location,
            events_location=events_location,
            events_sha256=events_sha256,
            event_records_n=len(event_rows),
            comparison_table=results["comparison_table"],
            answers=results["answers"],
            verdict=results["verdict"],
            events_n=results["summary"]["qualifying_breakouts"],
            completed_at=completed_at,
        )
    except Exception as exc:
        log(f"Failed: {type(exc).__name__}: {exc}")
        run.update(
            status="failed", stage=None,
            error=f"{type(exc).__name__}: {exc}",
            traceback=traceback.format_exc()[-4000:],
            execution_log_location=f"data/bench/lab/runs/{run['run_id']}/execution.log",
            duration_s=round(time.time() - started, 1),
        )
    finally:
        _persist_status(run)
        if release_lock:
            with _global_lock:
                _running = False


def _execute_gold_liquidity_trading_v3(run: dict, release_lock: bool = True) -> None:
    """Run and persist the pre-registered M15 liquidity trading study."""
    global _running
    started = time.time()
    run_dir = SVC.run_dir(run["run_id"])
    execution_log = run_dir / "execution.log"

    def log(message: str) -> None:
        with execution_log.open("a", encoding="utf-8") as handle:
            handle.write(f"{datetime.now(timezone.utc).isoformat()} {message}\n")

    try:
        run.update(stage="loading cached XAUUSD M1 history or updating it from MT5")
        _persist_status(run)
        log("Started; loading cached XAUUSD M1 history or updating it from MT5.")
        config = json.loads((run_dir / "config.json").read_text(encoding="utf-8"))
        instrument_info, rates = _read_gold_m1_history(int(config["history_bars"]))
        spread_price = np.asarray(rates["spread"], dtype=float) * float(instrument_info.point)
        if not len(spread_price) or not np.isfinite(spread_price).all() or np.any(spread_price < 0):
            raise RuntimeError(
                "Historical MT5 spread observations are missing or invalid; "
                "refusing to label cost-adjusted results."
            )
        cost_assumptions = {
            "availability": "Observed in the MT5 M1 rate records for the same sample.",
            "spread_source": "MT5 recorded spread points multiplied by the stored/current MT5 symbol point.",
            "point_size_usd": float(instrument_info.point),
            "median_spread_price": float(np.median(spread_price)),
            "p90_spread_price": float(np.quantile(spread_price, 0.90)),
            "broker_spec_snapshot": {
                "trade_contract_size": getattr(instrument_info, "trade_contract_size", None),
                "trade_tick_size": getattr(instrument_info, "trade_tick_size", None),
                "trade_tick_value": getattr(instrument_info, "trade_tick_value", None),
                "volume_min": getattr(instrument_info, "volume_min", None),
                "volume_step": getattr(instrument_info, "volume_step", None),
                "trade_calc_mode": getattr(instrument_info, "trade_calc_mode", None),
                "status": (
                    "current MT5 symbol snapshot; not verified for all historical periods"
                    if getattr(instrument_info, "trade_contract_size", None) is not None
                    else "unavailable from local cache metadata"
                ),
            },
            "slippage": "Assumed: 1 pip per fill in median-spread case; 2 pips per fill in p90-spread case.",
            "commission": "Unavailable; excluded.",
            "swap": "Historical financing rates unavailable; excluded.",
            "contract_and_margin": "Current broker contract/margin terms are not verified for the entire historical sample.",
        }

        raw = pd.DataFrame(rates)
        raw["timestamp"] = pd.to_datetime(raw["time"], unit="s", utc=True)
        raw["volume"] = raw["tick_volume"].astype(float)
        bars = raw.loc[:, ["timestamp", "open", "high", "low", "close", "volume"]].copy()
        first_ts, last_ts = bars["timestamp"].iloc[0], bars["timestamp"].iloc[-1]
        span_days = (last_ts - first_ts).total_seconds() / 86400
        if span_days < 365:
            raise RuntimeError(
                f"MT5 supplied {span_days:.1f} calendar days, not the required one-year sample. "
                "Increase MT5 chart history and rerun after older bars are available."
            )
        cache_metadata = GOLD_DATA.read_cache_metadata(GOLD_CACHE_PATH)
        run.update(stage="building causal levels, event flags, and trade chains", row_count=len(raw))
        _persist_status(run)
        log(
            f"Loaded {len(raw)} M1 bars from {first_ts.isoformat()} through "
            f"{last_ts.isoformat()} ({span_days:.2f} calendar days); "
            f"cache SHA-256 {cache_metadata['sha256']}."
        )

        signal_path = run_dir / "signals.jsonl.gz"
        trade_path = run_dir / "events.jsonl.gz"
        signal_count = 0
        trade_count = 0

        def write_signal(record: dict) -> None:
            nonlocal signal_count
            signal_handle.write(
                json.dumps(_json_safe(record), separators=(",", ":"), allow_nan=False, default=str) + "\n"
            )
            signal_count += 1

        def write_trade(record: dict) -> None:
            nonlocal trade_count
            trade_handle.write(
                json.dumps(_json_safe(record), separators=(",", ":"), allow_nan=False, default=str) + "\n"
            )
            trade_count += 1

        with gzip.open(signal_path, "wt", encoding="utf-8", compresslevel=6) as signal_handle:
            with gzip.open(trade_path, "wt", encoding="utf-8", compresslevel=6) as trade_handle:
                results = run_gold_liquidity_trading_v3(
                    bars,
                    config=config,
                    signal_writer=write_signal,
                    trade_writer=write_trade,
                    cost_assumptions=cost_assumptions,
                )

        completed_at = datetime.now(timezone.utc).isoformat()
        report_location = f"data/bench/lab/runs/{run['run_id']}/report.md"
        results_location = f"data/bench/lab/runs/{run['run_id']}/results.json"
        charts_location = f"data/bench/lab/runs/{run['run_id']}/charts.json"
        log_location = f"data/bench/lab/runs/{run['run_id']}/execution.log"
        events_location = f"data/bench/lab/runs/{run['run_id']}/events.jsonl.gz"
        signals_location = f"data/bench/lab/runs/{run['run_id']}/signals.jsonl.gz"
        results["meta"].update({
            "experiment_id": run["run_id"],
            "experiment_name": config.get("name"),
            "status": "done",
            "started_at": run["created_at"],
            "completed_at": completed_at,
            "code_version": run.get("code_version"),
            "report_location": report_location,
            "results_location": results_location,
            "charts_location": charts_location,
            "execution_log_location": log_location,
        })
        results["dataset"].update({
            "dataset_id": GOLD_MT5_DATASET_ID,
            "name": "Connected MT5 demo · XAUUSD M1",
            "provider": "connected MT5 demo / persistent local cache",
            "price_type": "bid OHLC",
            "fingerprint": cache_metadata["sha256"],
            "cache_path": str(GOLD_CACHE_PATH.relative_to(SVC.BACKEND_ROOT)),
            "first_ts": first_ts.isoformat(),
            "last_ts": last_ts.isoformat(),
            "calendar_days": round(span_days, 2),
            "unique_bars": len(bars),
            "volume_source": "MT5 tick_volume",
        })
        results["execution"] = {
            "started_at": run["created_at"],
            "completed_at": completed_at,
            "status": "done",
            "log_location": log_location,
            "signals_location": signals_location,
            "events_location": events_location,
            "signal_records": signal_count,
            "trade_leg_records": trade_count,
            "errors": [],
        }
        results["event_records"] = {
            "location": events_location,
            "count": trade_count,
            "sha256": SVC._sha256_file(trade_path),
            "format": "gzip-compressed JSON Lines; one row per filled trade leg and scenario",
            "api": f"/api/research-lab/runs/{run['run_id']}/events",
            "pagination": {"offset": 0, "limit": 1000, "maximum_limit": 5000},
        }
        results["signal_records"] = {
            "location": signals_location,
            "count": signal_count,
            "sha256": SVC._sha256_file(signal_path),
            "format": "gzip-compressed JSON Lines; one row per deduplicated breakout event",
            "api": f"/api/research-lab/runs/{run['run_id']}/signals",
        }
        results = _json_safe(results)
        charts_path = run_dir / "charts.json"
        charts_path.write_text(
            json.dumps(results["charts"], indent=2, allow_nan=False), encoding="utf-8"
        )
        run.update(stage="persisting structured results, charts, report, and event files")
        _persist_status(run)
        SVC.persist_run_results(run["run_id"], results)
        report = build_gold_liquidity_trading_v3_report(results)
        (run_dir / "report.md").write_text(report, encoding="utf-8")
        log(
            f"Completed successfully; {signal_count} signal records and "
            f"{trade_count} filled trade-leg records persisted. Verdict: "
            f"{results['verdict']['outcome']}."
        )
        run.update(
            status="done",
            stage=None,
            duration_s=round(time.time() - started, 1),
            deterministic=False,
            result_sha256=SVC._sha256_file(run_dir / "results.json"),
            report_location=report_location,
            results_location=results_location,
            charts_location=charts_location,
            execution_log_location=log_location,
            events_location=events_location,
            events_sha256=results["event_records"]["sha256"],
            event_records_n=trade_count,
            signals_location=signals_location,
            signals_sha256=results["signal_records"]["sha256"],
            signals_records_n=signal_count,
            comparison_table=results["risk_table"][:30],
            answers={"summary": results["summary"], "verdict": results["verdict"]},
            verdict=results["verdict"],
            events_n=signal_count,
            completed_at=completed_at,
            data_integrity={
                "sha256": cache_metadata["sha256"],
                "first_ts": first_ts.isoformat(),
                "last_ts": last_ts.isoformat(),
                "unique_bars": len(bars),
            },
        )
    except Exception as exc:
        log(f"Failed: {type(exc).__name__}: {exc}")
        run.update(
            status="failed",
            stage=None,
            error=f"{type(exc).__name__}: {exc}",
            traceback=traceback.format_exc()[-4000:],
            execution_log_location=f"data/bench/lab/runs/{run['run_id']}/execution.log",
            duration_s=round(time.time() - started, 1),
        )
    finally:
        _persist_status(run)
        if release_lock:
            with _global_lock:
                _running = False


# dedicated gold families: bespoke engines that load/update the persistent
# local XAUUSD M1 cache themselves (never the generic lab engine)
GOLD_FAMILIES = {
    "level_limit_gold", "gold_breakout_reversal",
    "gold_liquidity_comparison", "gold_liquidity_trading_v3",
}
GOLD_RUN_PREFIXES = {
    "gold_breakout_reversal": "lab_XAUUSD_breakout_reversal",
    "gold_liquidity_comparison": "lab_XAUUSD_liquidity_comparison",
    "gold_liquidity_trading_v3": "lab_XAUUSD_liquidity_trading_v3",
    "level_limit_gold": "lab_XAUUSD_level_limit",
}
GOLD_WORKERS = {
    "gold_breakout_reversal": _execute_gold_breakout_reversal,
    "gold_liquidity_comparison": _execute_gold_liquidity_comparison,
    "gold_liquidity_trading_v3": _execute_gold_liquidity_trading_v3,
    "level_limit_gold": _execute_level_limit_gold,
}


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
async def get_family_schema(key: str, template: str | None = None):
    try:
        return F.family_schema(key, template=template)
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
        if ds_id == GOLD_MT5_DATASET_ID:
            descriptor = _gold_descriptor()
            out.append({
                "dataset_id": ds_id,
                "name": descriptor["name"],
                "symbol": "XAUUSD",
                "ready": False,
                "errors": [],
                "blockers": ["Connected MT5 XAUUSD M1 is a dedicated single-dataset source and cannot be batch validated"],
                "warnings": [],
                "summary": [],
            })
            continue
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

def _paged_gz_records(run_id: str, gz_bytes: bytes, offset: int, limit: int,
                      expected_total, key: str) -> dict:
    """Slice paginated JSON-lines records out of an in-memory gzip bundle
    (mirrored run artifacts)."""
    events = []
    stop = offset + limit
    complete_scan = expected_total is None or stop >= expected_total
    actual_total = 0
    try:
        with gzip.open(io.BytesIO(gz_bytes), "rt", encoding="utf-8") as handle:
            for index, line in enumerate(handle):
                if not complete_scan and index >= stop:
                    break
                actual_total = index + 1
                if offset <= index < stop:
                    events.append(json.loads(line))
    except (OSError, EOFError, json.JSONDecodeError) as exc:
        raise HTTPException(500, f"Stored {key} records are unreadable: {exc}")
    total = actual_total if expected_total is None else int(expected_total)
    return {"run_id": run_id, "total": int(total or 0),
            "offset": offset, "limit": limit, key: events}


@router.get("/runs")
async def get_runs():
    return {"runs": SVC.load_runs()}


@router.get("/runs/{run_id}")
async def get_run(run_id: str, full: bool = False):
    status = SVC.load_run(run_id, full=full)
    if not status:
        raise HTTPException(404, "Lab run not found")
    return status


@router.get("/runs/{run_id}/events")
async def get_run_events(run_id: str, offset: int = 0, limit: int = 1000):
    if offset < 0 or not 1 <= limit <= 5000:
        raise HTTPException(422, "offset must be nonnegative and limit must be between 1 and 5,000")
    run_dir = SVC.run_dir(run_id)
    status = SVC.load_run(run_id)
    if not status:
        raise HTTPException(404, "Lab run not found")
    compressed_path = run_dir / "events.jsonl.gz"
    events_path = run_dir / "events.json"
    if not compressed_path.exists() and not events_path.exists():
        # Cloud mirror fallback (no local files in this environment, e.g. Vercel)
        from app.database.research_run_store import load_snapshot
        row = load_snapshot(run_id)
        if row is None or row.events_gz is None:
            raise HTTPException(404, "Event records are not available for this run")
        return _paged_gz_records(run_id, row.events_gz, offset, limit,
                                 expected_total=status.get("event_records_n"),
                                 key="events")
    if compressed_path.exists():
        status = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        expected_hash = status.get("events_sha256")
        _verify_payload_integrity(compressed_path, expected_hash)
        start = offset
        stop = offset + limit
        events = []
        expected_total = status.get("event_records_n")
        total = int(expected_total) if expected_total is not None else None
        if total is not None and offset >= total:
            return {"run_id": run_id, "total": total, "offset": offset, "limit": limit, "events": events}
        complete_scan = total is None or stop >= total
        actual_total = 0
        try:
            with gzip.open(compressed_path, "rt", encoding="utf-8") as handle:
                for index, line in enumerate(handle):
                    if not complete_scan and index >= stop:
                        break
                    actual_total = index + 1
                    if start <= index < stop:
                        events.append(json.loads(line))
        except (OSError, EOFError, json.JSONDecodeError) as exc:
            raise HTTPException(500, f"Stored event records are unreadable: {exc}") from exc
        if total is not None and complete_scan and total != actual_total:
            raise HTTPException(500, "Stored event record count does not match run metadata")
        total = actual_total if total is None else total
        return {
            "run_id": run_id,
            "total": int(total or 0),
            "offset": offset,
            "limit": limit,
            "events": events,
        }
    if events_path.exists():
        status = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
        expected_hash = status.get("events_sha256")
        _verify_payload_integrity(events_path, expected_hash)
        events = json.loads(events_path.read_text(encoding="utf-8"))
    else:
        results_path = run_dir / "results.json"
        if not results_path.exists():
            raise HTTPException(404, "Event records are not available for this run")
        results = json.loads(results_path.read_text(encoding="utf-8"))
        events = results.get("events")
        if events is None:
            raise HTTPException(404, "Event records are not available for this run")
    return {
        "run_id": run_id,
        "total": len(events),
        "offset": offset,
        "limit": limit,
        "events": events[offset:offset + limit],
    }


@router.get("/runs/{run_id}/events/file")
async def download_run_events_file(run_id: str):
    run_dir = SVC.run_dir(run_id)
    status_path = run_dir / "status.json"
    events_path = run_dir / "events.jsonl.gz"
    if not events_path.exists():
        # Cloud mirror fallback (no local files in this environment, e.g. Vercel)
        from app.database.research_run_store import load_snapshot
        row = load_snapshot(run_id)
        if row is None or row.events_gz is None:
            raise HTTPException(404, "Compressed event records are not available for this run")
        from fastapi.responses import Response
        return Response(
            content=row.events_gz,
            media_type="application/gzip",
            headers={"Content-Disposition": f'attachment; filename="{run_id}-events.jsonl.gz"'},
        )
    status = json.loads(status_path.read_text(encoding="utf-8"))
    _verify_payload_integrity(events_path, status.get("events_sha256"))
    return FileResponse(
        events_path,
        media_type="application/gzip",
        filename=f"{run_id}-events.jsonl.gz",
    )


@router.get("/runs/{run_id}/signals")
async def get_run_signals(run_id: str, offset: int = 0, limit: int = 1000):
    if offset < 0 or not 1 <= limit <= 5000:
        raise HTTPException(422, "offset must be nonnegative and limit must be between 1 and 5,000")
    run_dir = SVC.run_dir(run_id)
    status = SVC.load_run(run_id)
    if not status:
        raise HTTPException(404, "Lab run not found")
    path = run_dir / "signals.jsonl.gz"
    if not path.exists():
        # Cloud mirror fallback (no local files in this environment, e.g. Vercel)
        from app.database.research_run_store import load_snapshot
        row = load_snapshot(run_id)
        if row is None or row.signals_gz is None:
            raise HTTPException(404, "Signal records are not available for this run")
        return _paged_gz_records(run_id, row.signals_gz, offset, limit,
                                 expected_total=status.get("signals_records_n"),
                                 key="signals")
    if not path.exists():
        raise HTTPException(404, "Signal records are not available for this run")
    status = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
    expected_hash = status.get("signals_sha256")
    _verify_payload_integrity(path, expected_hash)
    signals = []
    expected_total = status.get("signals_records_n")
    total = int(expected_total) if expected_total is not None else None
    if total is not None and offset >= total:
        return {"run_id": run_id, "total": total, "offset": offset, "limit": limit, "signals": signals}
    stop = offset + limit
    complete_scan = total is None or stop >= total
    actual_total = 0
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            for index, line in enumerate(handle):
                if not complete_scan and index >= stop:
                    break
                actual_total = index + 1
                if offset <= index < stop:
                    signals.append(json.loads(line))
    except (OSError, EOFError, json.JSONDecodeError) as exc:
        raise HTTPException(500, f"Stored signal records are unreadable: {exc}") from exc
    if total is not None and complete_scan and total != actual_total:
        raise HTTPException(500, "Stored signal record count does not match run metadata")
    total = actual_total if total is None else total
    return {
        "run_id": run_id,
        "total": total,
        "offset": offset,
        "limit": limit,
        "signals": signals,
    }


@router.get("/runs/{run_id}/report")
async def get_report(run_id: str):
    path = SVC.run_dir(run_id) / "report.md"
    if not path.exists():
        # Cloud mirror fallback (no local files in this environment, e.g. Vercel)
        from app.database.research_run_store import load_snapshot
        row = load_snapshot(run_id)
        if row is None or row.report_md is None:
            raise HTTPException(404, "Report not available for this run yet")
        return {"report_md": row.report_md}
    return {"report_md": path.read_text(encoding="utf-8")}


@router.post("/runs")
async def start_run(body: RunRequest, db: AsyncSession = Depends(get_db)):
    global _running
    with _global_lock:
        if _running:
            raise HTTPException(409, "A lab run is already in progress — wait for it to finish")
        _running = True

    # ── batch expansion: one or many datasets, one or many strategy families ──
    dataset_ids = list(dict.fromkeys((body.dataset_ids or []) +
                                     ([body.dataset_id] if body.dataset_id else [])))
    if not dataset_ids:
        with _global_lock:
            _running = False
        raise HTTPException(422, "Provide dataset_id or dataset_ids")

    try:
        # multi-family batch: each config carries its own family and parameters;
        # the single `config` field stays the one-family path
        if not body.configs and not body.config:
            with _global_lock:
                _running = False
            raise HTTPException(422, "Provide config or configs")
        raw_configs = list(body.configs) if body.configs else [body.config]
        configs: list[dict] = []
        for raw in raw_configs:
            cfg = SVC.normalize_config(raw)
            if cfg.get("family") == "gold_liquidity_trading_v3":
                cfg["preregistration_locked_at"] = datetime.now(timezone.utc).isoformat()
            configs.append(cfg)
        # Dedicated connected-MT5 Gold scenario.  It has no database-backed
        # dataset; the worker reads completed bars only after the user starts it.
        # This exclusive path (only the MT5 cache selected, only gold families)
        # keeps the dedicated gold engines with their MT5-refresh behaviour; any
        # other combination involving the cache falls through to the generic lab
        # path below, which reads the verified local cache as a normal dataset.
        gold_families = GOLD_FAMILIES
        non_gold = [c.get("family") for c in configs if c.get("family") not in gold_families]
        if GOLD_MT5_DATASET_ID in dataset_ids and dataset_ids == [GOLD_MT5_DATASET_ID] \
                and not non_gold:
            desc = _gold_descriptor()
            gold_workers = GOLD_WORKERS
            run_prefixes = GOLD_RUN_PREFIXES
            runs = []
            for cfg in configs:
                verdict = SVC.validate_config(cfg, desc, 60)
                if not verdict["ready"]: raise HTTPException(422, verdict)
                family = cfg["family"]
                fp = config_fingerprint(SVC.fingerprintable_view(cfg))
                run_id = (f"{run_prefixes[family]}_"
                          f"{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}")
                code_version = SVC.code_version()
                if family == "gold_liquidity_trading_v3":
                    quant_root = SVC.BACKEND_ROOT / "app" / "quant"
                    for source_name in (
                        "gold_liquidity_trading_v3.py",
                        "gold_liquidity_comparison.py",
                        "level_limit_gold.py",
                    ):
                        source_path = quant_root / source_name
                        code_version["files"][source_name] = SVC._sha256_file(source_path)[:12]
                runs.append({"run_id": run_id, "status": "running", "stage": "queued", "family": family,
                             "family_label": F.get_family(family)["label"], "engine": family,
                             "created_at": datetime.now(timezone.utc).isoformat(), "symbol": "XAUUSD", "dataset_id": GOLD_MT5_DATASET_ID,
                             "dataset_name": desc["name"], "row_count": int(cfg["history_bars"]), "config": cfg, "config_fingerprint": fp,
                             "code_version": code_version, "determinism_check": False,
                             "data_integrity": {"notes": ["Loaded at run start from connected MT5 terminal"]}})
            batch_group = uuid.uuid4().hex[:8]
            for run in runs:
                SVC.persist_run_pre(run); run.pop("config", None); _persist_status(run)

            # execute the selected gold families sequentially in one worker
            # thread — every worker but the last keeps the global run lock held
            def _gold_worker() -> None:
                for i, run in enumerate(runs):
                    gold_workers[run["family"]](run, release_lock=(i == len(runs) - 1))

            threading.Thread(target=_gold_worker, name=f"gold-batch-{batch_group}", daemon=True).start()
            return {"runs": runs, "rejected": [], "batch_group": batch_group if len(runs) > 1 else None}
        prepared: list[dict] = []
        rejected: list[dict] = []

        # per-(config, dataset) validation — incompatible combinations are
        # rejected with an explicit explanation, never silently skipped, and
        # their data is NEVER merged with another instrument's series.
        # The connected MT5 XAUUSD M1 cache is a first-class dataset here: it
        # has no CsvDataset row, so its descriptor comes from the cache
        # metadata and its candles are loaded lazily in the worker thread.
        loaded: dict[str, tuple] = {}
        missing: set[str] = set()
        for cfg in configs:
            for ds_id in dataset_ids:
                if ds_id in missing:
                    continue
                if ds_id in loaded:
                    ds, desc, records = loaded[ds_id]
                elif ds_id == GOLD_MT5_DATASET_ID:
                    meta = GOLD_DATA.read_cache_metadata(GOLD_CACHE_PATH)
                    if not meta or int(meta.get("row_count") or 0) < 2000:
                        rejected.append({
                            "dataset_id": ds_id,
                            "reason": "the connected MT5 XAUUSD M1 cache is empty or holds fewer "
                                      "than 2,000 bars — run a dedicated gold family once to "
                                      "populate it from MT5"})
                        missing.add(ds_id)
                        continue
                    ds = None
                    desc = {**_gold_descriptor(),
                            "instrument_spec": resolve_instrument("XAUUSD").to_dict()}
                    records = None            # loaded in the worker thread
                    loaded[ds_id] = (ds, desc, records)
                else:
                    ds = await db.get(CsvDataset, ds_id)
                    if not ds:
                        rejected.append({"dataset_id": ds_id, "reason": "dataset not found"})
                        missing.add(ds_id)
                        continue
                    desc = dataset_json(ds, extra={
                        "has_volume": await _probe_volume(db, ds.symbol, ds.timeframe),
                        "span_days": _span_days(ds)})
                    records = await _load_records(db, ds)
                    loaded[ds_id] = (ds, desc, records)
                name = ds.name if ds else desc["name"]
                symbol = ds.symbol if ds else desc["symbol"]
                timeframe_sec = ds.timeframe if ds else 60
                eff_config = _effective_config(cfg, desc)
                if eff_config.get("family") in GOLD_FAMILIES and ds_id != GOLD_MT5_DATASET_ID:
                    rejected.append({
                        "dataset_id": ds_id, "name": name, "symbol": symbol,
                        "family": eff_config.get("family"),
                        "reason": f"{F.get_family(eff_config['family'])['label']} is a dedicated "
                                  "gold study and runs only on the connected MT5 XAUUSD M1 cache"})
                    continue
                verdict = SVC.validate_config(eff_config, desc, timeframe_sec)
                if not verdict["ready"]:
                    rejected.append({"dataset_id": ds_id, "name": name,
                                     "symbol": symbol,
                                     "family": eff_config.get("family"),
                                     "reason": "incompatible",
                                     **verdict})
                    continue
                if records is not None and len(records) < 2000:
                    rejected.append({
                        "dataset_id": ds_id, "name": name, "symbol": symbol,
                        "family": eff_config.get("family"),
                        "reason": f"incompatible: only {len(records)} candles in the store — "
                                  "the lab needs several thousand bars"})
                    continue
                fp = config_fingerprint(SVC.fingerprintable_view(eff_config))
                dup = SVC.find_duplicate_run(fp)
                if dup and not body.force:
                    rejected.append({
                        "dataset_id": ds_id, "name": name, "symbol": symbol,
                        "family": eff_config.get("family"),
                        "reason": "duplicate: this exact configuration has already "
                                  "completed successfully on this dataset",
                        "existing_run_id": dup["run_id"], "config_fingerprint": fp,
                        "hint": "pass force=true to run anyway"})
                    continue
                prepared.append({"ds": ds, "desc": desc, "config": eff_config,
                                 "records": records, "fp": fp,
                                 "timeframe_sec": timeframe_sec,
                                 "dataset_id": ds_id,
                                 "gold_worker": eff_config["family"]
                                 if eff_config["family"] in GOLD_FAMILIES else None,
                                 "row_count": len(records) if records is not None
                                              else int(desc["row_count"])})

        if not prepared:
            raise HTTPException(422, {
                "message": "No selected dataset is usable for this configuration",
                "rejected": rejected})

        batch_group = uuid.uuid4().hex[:8]
        runs = []
        for p in prepared:
            ds, desc, eff_config = p["ds"], p["desc"], p["config"]
            symbol = ds.symbol if ds else desc["symbol"]
            gw = p["gold_worker"]
            if gw:
                run_id = (f"{GOLD_RUN_PREFIXES[gw]}_"
                          f"{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}")
            else:
                run_id = (f"lab_{symbol.replace(' ', '_')[:24]}_"
                          f"{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}")
            code_version = SVC.code_version()
            if gw == "gold_liquidity_trading_v3":
                quant_root = SVC.BACKEND_ROOT / "app" / "quant"
                for source_name in (
                    "gold_liquidity_trading_v3.py",
                    "gold_liquidity_comparison.py",
                    "level_limit_gold.py",
                ):
                    source_path = quant_root / source_name
                    code_version["files"][source_name] = SVC._sha256_file(source_path)[:12]
            runs.append({
                "run_id": run_id,
                "status": "running",
                "stage": "validating + loading candles",
                "family": eff_config["family"],
                "family_label": F.get_family(eff_config["family"])["label"],
                "engine": gw or "lab",
                "batch_group": batch_group,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "symbol": symbol,
                "dataset_id": p["dataset_id"],
                "dataset_name": desc["name"],
                "row_count": p["row_count"],
                "config": eff_config,
                "config_fingerprint": p["fp"],
                "code_version": code_version,
                "determinism_check": body.determinism_check,
                "data_integrity": (
                    {"notes": ["Dedicated gold engine — loads/updates the persistent "
                               "local XAUUSD M1 cache at run start"]}
                    if gw else
                    ({"duplicate_timestamps": 0, "inconsistent_ohlc_bars": 0,
                      "notes": ["Candles load at run start from the persistent local "
                                "XAUUSD M1 cache (SHA-256 verified on read)"]}
                     if p["records"] is None else _integrity_warnings(p["records"]))),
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
    # each run keeps its own records, config and results (batch isolation);
    # connected-MT5-cache runs load their candles here, off the request path;
    # dedicated gold engines run via their own workers (cache/MT5 access)
    def _worker() -> None:
        for i, (run, p) in enumerate(zip(runs, prepared)):
            try:
                if p.get("gold_worker"):
                    GOLD_WORKERS[p["gold_worker"]](run, release_lock=(i == len(runs) - 1))
                    continue
                records = p["records"] if p["records"] is not None else _gold_cache_records()
            except Exception as exc:
                run.update(status="failed", stage=None,
                           error=f"{type(exc).__name__}: {exc}",
                           duration_s=0.0)
                _persist_status(run)
                if i == len(runs) - 1:
                    with _global_lock:
                        _running = False
                continue
            _execute_run(run, records, body.determinism_check,
                         p["timeframe_sec"], p["desc"], release_lock=(i == len(runs) - 1))

    if os.environ.get("VERCEL") == "1":
        # Serverless: a daemon thread dies when the request returns, so run
        # synchronously inside the request (maxDuration must cover the batch).
        await asyncio.to_thread(_worker)
    else:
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


def _gold_cache_records() -> list:
    """Candles from the persistent local XAUUSD M1 cache in the lab's record
    shape (ts, open, high, low, close, volume) — cache only, never MT5."""
    loaded = GOLD_DATA.load_cached_rates(GOLD_CACHE_PATH)
    if not loaded or not len(loaded[0]):
        raise RuntimeError(
            "The connected MT5 XAUUSD M1 cache is empty — start a dedicated gold "
            "family run once to populate it from MT5")
    rates = loaded[0]
    return [(int(r["time"]), float(r["open"]), float(r["high"]),
             float(r["low"]), float(r["close"]), float(r["tick_volume"]))
            for r in rates]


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
    # restrict to the dataset's declared window: imports keep first_ts/last_ts
    # in sync with the upserted candle rows, and combined/windowed dataset rows
    # (e.g. a 1-year slice over a longer candle history) load exactly their span
    result = await db.execute(
        select(Candle.ts, Candle.open, Candle.high, Candle.low, Candle.close, Candle.volume)
        .where(Candle.symbol == ds.symbol, Candle.timeframe == ds.timeframe,
               Candle.ts >= ds.first_ts, Candle.ts <= ds.last_ts)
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
