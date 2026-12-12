"""Persistent store for external (non-broker) data series in data/local.db.

Fetched series — FRED substitutes, macro releases, index quotes — are stored
in a dedicated `external_observations` table so they survive restarts and can
be re-read offline.  They must NEVER be written into `candles` with a fake
symbol (that is how the historical 'PARQUET' contamination happened).

Schema:
    external_observations(
        source     TEXT,   -- 'treasury', 'yahoo', ...
        series     TEXT,   -- 'ust_real_yield_10y', 'DX-Y.NYB', '^GVZ'
        ts         TEXT,   -- ISO date (UTC) of the observation
        value      REAL,
        fetched_at TEXT,   -- ISO datetime when ingested
        PRIMARY KEY (source, series, ts))
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

BACKEND = Path(__file__).resolve().parents[1]
DB_PATH = BACKEND / "data" / "local.db"

_DDL = """
create table if not exists external_observations (
    source text not null,
    series text not null,
    ts text not null,
    value real,
    fetched_at text,
    primary key (source, series, ts)
)
"""
_IDX = "create index if not exists ix_external_series on external_observations (source, series, ts)"


def _connect():
    import sqlite3
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.execute(_DDL)
    con.execute(_IDX)
    con.commit()
    return con


def upsert_series(source: str, series: str, data: pd.Series) -> int:
    """Insert/update observations; returns the number of rows written."""
    if data is None or not len(data):
        return 0
    if data.index.tz is None:
        data.index = data.index.tz_localize("UTC")
    fetched = datetime.now(timezone.utc).isoformat()
    rows = [(source, series, str(ts.date() if hasattr(ts, "date") else ts),
             None if pd.isna(v) else float(v), fetched)
            for ts, v in data.items()]
    con = _connect()
    try:
        con.executemany(
            "insert or replace into external_observations"
            " (source, series, ts, value, fetched_at) values (?,?,?,?,?)", rows)
        con.commit()
        return len(rows)
    finally:
        con.close()


def read_series(source: str, series: str,
                start: str | None = None, end: str | None = None) -> pd.Series:
    """Load a stored series as a UTC-dated float Series (may be empty)."""
    con = _connect()
    try:
        q = ("select ts, value from external_observations"
             " where source = ? and series = ?")
        args: list = [source, series]
        if start:
            q += " and ts >= ?"
            args.append(str(start)[:10])
        if end:
            q += " and ts <= ?"
            args.append(str(end)[:10])
        q += " order by ts"
        rows = con.execute(q, args).fetchall()
    finally:
        con.close()
    if not rows:
        return pd.Series(dtype=float)
    idx = pd.to_datetime([r[0] for r in rows], utc=True)
    return pd.Series([r[1] for r in rows], index=idx, dtype=float, name=series)


def coverage(source: str, series: str) -> dict:
    s = read_series(source, series)
    return {"rows": int(len(s)),
            "first": str(s.index[0].date()) if len(s) else None,
            "last": str(s.index[-1].date()) if len(s) else None}


def list_series() -> list[dict]:
    con = _connect()
    try:
        rows = con.execute(
            "select source, series, count(*), min(ts), max(ts)"
            " from external_observations group by source, series order by series"
        ).fetchall()
    finally:
        con.close()
    return [{"source": r[0], "series": r[1], "rows": r[2],
             "first": r[3], "last": r[4]} for r in rows]
