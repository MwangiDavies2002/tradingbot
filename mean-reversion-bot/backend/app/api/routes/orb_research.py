"""
orb_research.py
────────────────────────────────────────────────────────────────────────────────
ORB Experiments Lab — self-service re-runs of the five predeclared GER40
Opening-Range-Breakout experiments (S1..S5) from
`backend/tests/ger40_orb_research.py`, executed against any M1 dataset
imported through the CSV Data Library (or the original npy cache baseline).

The study pipeline is loaded BY FILE PATH and the data loaders are monkey-
patched to read candles from the `candles` table (dataset symbol + M1), with
M5 derived by deterministic 5-minute resampling. Experiment logic, costs,
splits and statistics remain EXACTLY the script's — no parameter is touched.

Research-only: no orders, no runner activation, no eligibility promotion.
────────────────────────────────────────────────────────────────────────────────
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Candle, CsvDataset
from app.database.session import get_db

router = APIRouter()

BACKEND_ROOT = Path(__file__).resolve().parents[3]
STUDY_SCRIPT = BACKEND_ROOT / "tests" / "ger40_orb_research.py"
BASELINE_DIR = BACKEND_ROOT / "data" / "bench" / "ger40_orb"
RUNS_DIR = BASELINE_DIR / "runs"
M1_TF = 60

_global_lock = threading.Lock()
_running = False            # one study at a time (CPU + pandas bound)


# ── requests / helpers ────────────────────────────────────────────────────────

class OrbRunRequest(BaseModel):
    dataset_id: str
    determinism_check: bool = True


def _load_study():
    """Import the frozen experiment pipeline by file path (fresh module copy)."""
    spec = importlib.util.spec_from_file_location(f"ger40_orb_research_{uuid.uuid4().hex[:8]}",
                                                  STUDY_SCRIPT)
    if spec is None or spec.loader is None:
        raise HTTPException(500, f"Study script missing: {STUDY_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _status_path(run_id: str) -> Path:
    return RUNS_DIR / run_id / "status.json"


def _persist_status(run: dict) -> None:
    p = _status_path(run["run_id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(run, indent=1, default=str), encoding="utf-8")


def run_summary(run_id: str, dir_path: Path) -> Optional[dict]:
    """Load a persisted run summary/status; None if absent."""
    status_file = dir_path / "status.json"
    if not status_file.exists():
        return None
    try:
        return json.loads(status_file.read_text(encoding="utf-8"))
    except Exception:
        return None


def list_runs() -> list[dict]:
    """All persisted runs (newest first), plus the original npy-cache baseline."""
    out: list[dict] = []
    if RUNS_DIR.exists():
        for d in sorted(RUNS_DIR.iterdir(), reverse=True):
            s = run_summary(d.name, d)
            if s:
                out.append(s)
    baseline = BASELINE_DIR / "orb_results.json"
    if baseline.exists():
        try:
            res = json.loads(baseline.read_text(encoding="utf-8"))
            meta = res.get("meta") or {}
            dq = res.get("data_quality") or {}
            out.append({
                "run_id": "baseline_npy_cache",
                "status": "done",
                "is_baseline": True,
                "symbol": meta.get("symbol"),
                "dataset_name": "original study cache (npy, Deriv-demo download)",
                "m1_unique_bars": dq.get("m1_unique_bars"),
                "m1_span": dq.get("m1_span"),
                "created_at": meta.get("generated_at", "2026-11-22"),
                "deterministic": (res.get("rerun_verification") or {}).get("deterministic"),
                "comparison_table": res.get("comparison_table"),
                "answers": res.get("answers"),
            })
        except Exception:
            pass
    out.sort(key=lambda s: str(s.get("created_at") or ""), reverse=True)
    return out


# ── data builders (deterministic, mirroring the script's loaders) ─────────────

def _m1_from_records(records, tz=None):
    """records: list of (epoch_seconds, open, high, low, close, volume).
    Returns the same frame shape the study's load_m1() produces."""
    from zoneinfo import ZoneInfo
    tz = tz or ZoneInfo("Europe/Berlin")
    df = pd.DataFrame(records, columns=["time", "open", "high", "low", "close", "tick_volume"])
    n_raw = len(df)
    df = df.drop_duplicates(subset="time").sort_values("time").reset_index(drop=True)
    # pin ns resolution (pandas >= 3 would build datetime64[us] for unit="s"; the study's
    # ns-based minute math silently shrinks by 1000x otherwise — see integrity audit)
    df["ts"] = pd.to_datetime(df["time"], unit="s", utc=True).astype("datetime64[ns, UTC]")  # label-UTC == true UTC
    df["bt"] = df["ts"].dt.tz_convert(tz)
    df["mod"] = df["bt"].dt.hour * 60 + df["bt"].dt.minute
    df["date"] = df["bt"].dt.date
    return df, n_raw - len(df)


def _m5_resample_from_records(records):
    """Deterministic M5 frame with ATR, mirroring load_m5_atr() but resampling
    the M1 records on the epoch grid (original M5 cache unavailable for CSV data)."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Berlin")
    df = pd.DataFrame(records, columns=["time", "open", "high", "low", "close", "tick_volume"])
    df = df.drop_duplicates(subset="time").sort_values("time").reset_index(drop=True)
    g = df.groupby(df["time"] // 300 * 300, sort=True).agg(
        open=("open", "first"), high=("high", "max"),
        low=("low", "min"), close=("close", "last"),
        tick_volume=("tick_volume", "sum")).reset_index().rename(columns={"time": "time"})
    prev = g["close"].shift(1)
    tr = pd.concat([g["high"] - g["low"], (g["high"] - prev).abs(),
                    (g["low"] - prev).abs()], axis=1).max(axis=1)
    g["atr"] = tr.rolling(14).mean()
    g["ts_utc"] = pd.to_datetime(g["time"], unit="s", utc=True).astype("datetime64[ns, UTC]")
    g["bt"] = g["ts_utc"].dt.tz_convert(tz)
    # completion time of each M5 candle (open + 5 min, absolute UTC): required by
    # the study's corrected atr_at() so forming candles are never read
    g["comp"] = g["ts_utc"] + pd.Timedelta(minutes=5)
    return g.dropna(subset=["atr"]).reset_index(drop=True)


def _postprocess(results: dict, run: dict, study) -> dict:
    """Dataset metadata / data-quality annotations + headline answers.
    Applied identically to every build_results() output (incl. the determinism
    re-run, which must be post-processed the same way before hashing)."""
    results["meta"]["study"] = "GER40 Opening Range Breakout - five separate strategy experiments"
    results["meta"]["symbol"] = run["symbol"]
    results["meta"]["generated_by"] = "ORB Experiments Lab UI rerun"
    results["meta"]["generated_at"] = datetime.utcnow().isoformat() + "Z"
    results["meta"]["source_dataset"] = run["dataset"]
    results["meta"]["m5_note"] = ("M5 bars resampled deterministically from the "
                                  "imported M1 dataset on the epoch grid (original "
                                  "npy M5 cache not used for CSV sources)")
    # ── provenance: identify the actual data provider behind the CSV import ──
    # Dukascopy export filenames look like:
    #   deuidxeur-m1-bid-2024-11-22-2026-11-22.csv  (feed symbol - tf - price type - window)
    fname = (run["dataset"].get("source_filename") or "").lower()
    dukas_match = None
    m = re.match(r"([a-z]{6,12})-m1-bid-\d{4}-\d{2}-\d{2}", fname)
    if m:
        dukas_match = {"feed_symbol": m.group(1).upper(), "price_type": "bid"}
    if dukas_match:
        results["meta"]["data_provider"] = (f"Dukascopy {dukas_match['feed_symbol']} "
                                            f"({dukas_match['price_type']} prices) CSV export")
        results["meta"]["data_provider_kind"] = "third_party_data_vendor"
        results["meta"]["data_provider_warning"] = (
            "third-party historical candles from Dukascopy; NOT Deriv / Deriv-Demo / MT5 broker "
            "history and not covered by the broker specification — never present these candles "
            "as broker (Deriv) history")
        results["meta"]["price_type"] = "bid"
    dq = results["data_quality"]
    dq["m1_duplicate_timestamps_removed"] = run["dupes_removed"]
    dq["m1_unique_bars"] = run["m1_unique_bars"]
    dq["m1_raw_bars"] = run["dupes_removed"] + run["m1_unique_bars"]
    dq["m1_span"] = run["m1_span"]
    prov_line = results["meta"].get("data_provider") or "CSV import (provider unlabelled)"
    dq["source"] = (f"imported CSV dataset '{run['dataset']['name']}' "
                    f"({run['dataset']['source_filename'] or 'upload'}) — {prov_line}; "
                    f"symbol '{run['symbol']}', {run['m1_unique_bars']:,} unique M1 bars")
    dq["source_dataset_id"] = run["dataset"]["dataset_id"]
    # dataset-aware caveat: Dukascopy exports carry vendor feed volume, NOT MT5 tick volume
    if dukas_match:
        dq["mt5_volume_caveat"] = (
            "the Dukascopy CSV volume column is vendor feed volume of unlabelled units — NOT MT5 "
            "tick volume and NOT verified exchange volume; VWAP / Value-Area results remain "
            "proxies weighted by an unverified volume field")
    else:
        dq["mt5_volume_caveat"] = ("MT5 tick volume is NOT exchange-traded volume; all volume-profile "
                                   "and VWAP results are proxies built from broker tick volume")
    # dataset-specific gap note from the baseline study; the report writer
    # expects the key, so it is kept with a neutral finding
    dq["gap_2026_09_04"] = {
        "finding": ("baseline-study note (original npy cache only, not applicable to "
                    "this imported dataset); see the generic intraday gap scan above"),
        "exclusion_sensitivity": "not applicable to this dataset"}
    results["answers"] = study.answers(results)
    return results


def _execute_run(run: dict, records, determinism_check: bool) -> None:
    """Runs in a worker thread; writes status.json + results into the run dir."""
    global _running
    run_dir = RUNS_DIR / run["run_id"]
    run_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    try:
        study = _load_study()
        study.EXCLUDE_DATE = None                       # dataset-specific gap day
        study.SYMBOL = run["symbol"]
        study.load_m1 = lambda: _m1_from_records(records)
        study.load_m5_atr = lambda: _m5_resample_from_records(records)

        run.update(stage="building days + running S1..S5 experiments (primary, "
                         "secondary OR variants, cohorts, cost scenarios)")
        _persist_status(run)

        results = study.build_results()
        _postprocess(results, run, study)

        run.update(stage="determinism verification + report")
        _persist_status(run)

        if determinism_check:
            results2 = _postprocess(study.build_results(), run, study)

            def fingerprint(res: dict) -> str:
                # identical post-processing, volatile fields (timestamps) removed
                clean = json.loads(json.dumps(res, sort_keys=True, default=str))
                clean.get("meta", {}).pop("generated_at", None)
                clean.pop("rerun_verification", None)
                return hashlib.sha256(json.dumps(clean, sort_keys=True, indent=1,
                                                 default=str).encode()).hexdigest()
            h1, h2 = fingerprint(results), fingerprint(results2)
            results["rerun_verification"] = {
                "deterministic": h1 == h2, "sha256_results_content": h1}
            if h1 != h2:
                results["rerun_verification"]["sha256_second_run"] = h2

        (run_dir / "orb_results.json").write_text(
            json.dumps(results, sort_keys=True, indent=1, default=str) + "\n",
            encoding="utf-8")
        (run_dir / "ORB_RESEARCH_REPORT.md").write_text(
            study.write_report_md(results), encoding="utf-8")

        run.update(
            status="done", stage=None,
            duration_s=round(time.time() - started, 1),
            deterministic=results.get("rerun_verification", {}).get("deterministic"),
            comparison_table=results.get("comparison_table"),
            answers=results.get("answers"),
            days_qualifying=results["data_quality"].get("days_qualifying_primary"),
        )
    except Exception as exc:  # noqa: BLE001 - surface any failure to the UI
        run.update(status="failed", stage=None, error=f"{type(exc).__name__}: {exc}",
                   traceback=traceback.format_exc()[-4000:],
                   duration_s=round(time.time() - started, 1))
    finally:
        _persist_status(run)
        with _global_lock:
            _running = False


# ── routes ────────────────────────────────────────────────────────────────────

@router.get("/runs")
async def get_runs():
    return {"runs": list_runs()}


@router.get("/runs/{run_id}")
async def get_run(run_id: str, full: bool = False):
    dir_path = RUNS_DIR / run_id
    status = run_summary(run_id, dir_path)
    if not status:
        raise HTTPException(404, "Run not found")
    if full:
        res_path = dir_path / "orb_results.json"
        if res_path.exists():
            status["results"] = json.loads(res_path.read_text(encoding="utf-8"))
    return status


@router.get("/runs/{run_id}/report")
async def get_report(run_id: str):
    path = RUNS_DIR / run_id / "ORB_RESEARCH_REPORT.md"
    if not path.exists():
        raise HTTPException(404, "Report not available (the baseline run keeps its report "
                                "in data/bench/ger40_asian/ORB_RESEARCH_REPORT.md)")
    return {"report_md": path.read_text(encoding="utf-8")}


@router.post("/runs")
async def start_run(body: OrbRunRequest, db: AsyncSession = Depends(get_db)):
    """Launch the five ORB experiments against an imported M1 dataset."""
    global _running
    with _global_lock:
        if _running:
            raise HTTPException(409, "A study run is already in progress — wait for it to finish")
        _running = True

    ds = await db.get(CsvDataset, body.dataset_id)
    if not ds:
        with _global_lock:
            _running = False
        raise HTTPException(404, "Dataset not found")
    if ds.timeframe != M1_TF:
        with _global_lock:
            _running = False
        raise HTTPException(422, f"The five experiments run on M1 candles — dataset "
                                 f"'{ds.name}' is {ds.timeframe}s. Import an M1 dataset.")

    result = await db.execute(
        select(Candle.ts, Candle.open, Candle.high, Candle.low, Candle.close, Candle.volume)
        .where(Candle.symbol == ds.symbol, Candle.timeframe == M1_TF)
        .order_by(Candle.ts))
    records = [(int(r.ts.replace(tzinfo=timezone.utc).timestamp())
                if r.ts.tzinfo is None else int(r.ts.timestamp()),  # stored naive-UTC in this codebase
                float(r.open), float(r.high), float(r.low), float(r.close), float(r.volume))
               for r in result.all()]

    if len(records) < 2000:
        with _global_lock:
            _running = False
        raise HTTPException(422, f"Dataset has {len(records)} M1 candles in the store — "
                                 "the study needs several thousand (full trading days).")

    m1, dupes = _m1_from_records(records)
    run_id = f"{ds.symbol.replace(' ', '_')}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    run = {
        "run_id": run_id,
        "status": "running",
        "stage": "loading candles",
        "created_at": datetime.utcnow().isoformat() + "Z",
        "symbol": ds.symbol,
        "dataset": {"dataset_id": ds.id, "name": ds.name,
                    "source_filename": ds.source_filename,
                    "first_ts": str(ds.first_ts), "last_ts": str(ds.last_ts)},
        "dupes_removed": dupes,
        "m1_unique_bars": len(m1),
        "m1_span": [str(m1["ts"].min()), str(m1["ts"].max())],
        "determinism_check": body.determinism_check,
    }
    _persist_status(run)

    threading.Thread(target=_execute_run, args=(run, records, body.determinism_check),
                     name=f"orb-run-{run_id}", daemon=True).start()
    return run
