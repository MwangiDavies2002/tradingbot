"""Data loading and integrity checks for Experiment 005.

Sources and provenance (all reviewed, verifiable):
- CPI: macro_observations table, originally imported from the reviewed CSV
  cpi_history_verified.csv / cpi_history_2015_2024.csv (BLS actuals,
  consensus from Investing.com historical calendar; reviewed by hand in
  Experiments 001-004). Consensus source recorded as "reviewed_csv".
- FOMC: exp005/data/fomc_schedule_2021_2024.csv - decision dates, target
  range changes and release schedule from the Federal Reserve's public
  statements/implementation notes. No market-implied expectations exist in
  this dataset -> FOMC events are NOT surprise-eligible.
- NFP: NO verifiable historical consensus source was reachable (BLS/FRED
  publish actuals only; historical consensus providers were not accessible).
  NFP observations are therefore excluded from surprise-based testing and
  reported as a data limitation, per the experiment spec.
- Confirmation series: FRED daily DGS2, DGS10, DTWEXBGS (downloaded CSVs in
  backend/data/exp005/). Gold XAUUSD M1 candles come from the user's local
  broker export (DB candles table, backend/data/local.db, ts = candle open
  time UTC), written as day CSVs by scripts/exp005_export_gold_m1.py.
  Silver XAGUSD M1 is NOT available from any reachable source (Dukascopy
  unreachable, MT5 broker has no XAGUSD M1 history); silver confirmation
  signals are therefore None and this is reported as a limitation.

Timestamps: event times are converted to UTC using America/New_York rules
(FOMC 14:00 ET decision, 14:30 ET press conference). CPI/NFP releases are
already stored in UTC.
"""

import csv
import hashlib
import os
from datetime import datetime, date, time
from pathlib import Path
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(__file__).resolve().parents[4] / "data" / "exp005"
FOMC_CSV = BASE_DIR / "data" / "fomc_schedule_2021_2024.csv"

CONSENSUS_SOURCE_CPI = "reviewed_csv(cpi_history_verified.csv; BLS actuals, Investing.com consensus)"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_fomc_schedule() -> List[Dict]:
    """FOMC rows with UTC timestamps for decision and press conference."""
    rows = []
    with open(FOMC_CSV, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = date.fromisoformat(r["meeting_date"])
            dec_et = time.fromisoformat(r["decision_et_time"])
            pre_et = time.fromisoformat(r["presser_et_time"])
            dec_utc = datetime.combine(d, dec_et, tzinfo=ET).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
            pre_utc = datetime.combine(d, pre_et, tzinfo=ET).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
            rows.append({
                "meeting_date": r["meeting_date"],
                "decision": r["decision"],
                "target_range_before": r["target_range_before"],
                "target_range_after": r["target_range_after"],
                "change_bps": int(r["change_bps"]),
                "sep_published": r["sep_published"].lower() == "true",
                "decision_time_utc": dec_utc,
                "presser_time_utc": pre_utc,
                "scheduled_ts": dec_utc,
                "component": "FOMC_DECISION",
            })
    return rows


def load_fred_series(name: str) -> Dict[str, list]:
    """Load a FRED daily CSV -> {"dates": [date...], "values": [float|None...]}"""
    path = DATA_DIR / f"{name}.csv"
    if not path.exists():
        return {"dates": [], "values": []}
    dates, values = [], []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)
        col = 1 if len(header) > 1 else 0
        for row in reader:
            if not row or not row[0]:
                continue
            try:
                d = date.fromisoformat(row[0])
            except ValueError:
                continue  # malformed/truncated row (e.g. partial download) -> skip, counted as missing
            dates.append(d)
            v = row[col].strip() if len(row) > col else ""
            values.append(float(v) if v not in ("", ".", "NA") else None)
    return {"dates": dates, "values": values}


def load_silver_m1_window(release: datetime, hours_before: int = 2, hours_after: int = 26) -> Optional[Dict[str, list]]:
    """Load cached silver M1 candles covering [release - hours_before, release + hours_after].

    Cache files: silver_m1/{YYYY-MM-DD}.csv with columns timestamp,open,high,low,close
    covering the full UTC day (produced by the fetch script).
    """
    import pandas as pd

    start = (release - __import__("datetime").timedelta(hours=hours_before)).date()
    end = (release + __import__("datetime").timedelta(hours=hours_after)).date()
    frames = []
    d = start
    while d <= end:
        p = DATA_DIR / "silver_m1" / f"{d.isoformat()}.csv"
        if p.exists():
            frames.append(pd.read_csv(p, parse_dates=["timestamp"]))
        d = date.fromordinal(d.toordinal() + 1)
    if not frames:
        return None
    df = pd.concat(frames).sort_values("timestamp").drop_duplicates("timestamp")
    return {
        "ts": [t.to_pydatetime() for t in df["timestamp"]],
        "open": df["open"].tolist(),
        "high": df["high"].tolist(),
        "low": df["low"].tolist(),
        "close": df["close"].tolist(),
    }


def load_gold_m1_window(release: datetime, hours_before: int = 6, hours_after: int = 27) -> Optional[Dict[str, list]]:
    """Local broker XAUUSD M1 candles (from the DB candles table export) around an event."""
    import pandas as pd
    from datetime import timedelta

    start = (release - timedelta(hours=hours_before)).date()
    end = (release + timedelta(hours=hours_after)).date()
    frames = []
    d = start
    while d <= end:
        p = DATA_DIR / "gold_m1" / f"{d.isoformat()}.csv"
        if p.exists():
            frames.append(pd.read_csv(p, parse_dates=["timestamp"]))
        d = date.fromordinal(d.toordinal() + 1)
    if not frames:
        return None
    df = pd.concat(frames).sort_values("timestamp").drop_duplicates("timestamp")
    return {
        "ts": [t.to_pydatetime() for t in df["timestamp"]],
        "open": df["open"].tolist(),
        "high": df["high"].tolist(),
        "low": df["low"].tolist(),
        "close": df["close"].tolist(),
    }


def provenance() -> Dict:
    prov = {
        "cpi": {"source": CONSENSUS_SOURCE_CPI, "record_count": 47, "date_range": "2015-02-26 .. 2024-11-13"},
        "fomc": {"source": "fomc_schedule_2021_2024.csv (Federal Reserve public record)", "sha256": file_sha256(FOMC_CSV)},
        "nfp": {"source": None, "limitation": "No verifiable historical consensus available; excluded from surprise testing"},
        "confirmation": {},
    }
    for name in ("DGS2", "DGS10", "DTWEXBGS"):
        p = DATA_DIR / f"{name}.csv"
        prov["confirmation"][name] = {
            "source": f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={name}",
            "sha256": file_sha256(p) if p.exists() else None,
            "granularity": "daily",
        }
    return prov
