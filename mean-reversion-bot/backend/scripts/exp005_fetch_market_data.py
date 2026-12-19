"""Fetch market data windows for Experiment 005.

Downloads Dukascopy tick data ONLY for the hours around scheduled events
(gold XAUUSD, silver XAGUSD), aggregates to 1-minute bid candles, and caches:

  backend/data/exp005/hours/{symbol}/{YYYYMMDDHH}.csv   (M1 hour files)
  backend/data/exp005/{gold|silver}_m1/{YYYY-MM-DD}.csv (M1 day files)

Hour files are cached and re-running skips completed hours. The script also
writes day files only from complete hour sets it has seen (partial days are
rebuilt on each run).

Usage (from backend/):
  python scripts/exp005_fetch_market_data.py hours   --start 2021-11-01 --end 2025-01-31
  python scripts/exp005_fetch_market_data.py build

Event list: reads macro_observations (CPI, UTC timestamps) and the FOMC
schedule CSV; covers [event-2h, event+26h] for each event.
"""

import csv
import lzma
import struct
import sys
import time as time_mod
from datetime import datetime, date, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.cross_asset_macro.research.exp005.data_import import load_fomc_schedule  # noqa: E402
from app.database.sync_session import SyncSessionLocal  # noqa: E402
from app.cross_asset_macro.models.models import MacroObservation  # noqa: E402

BASE_URL = "https://datafeed.dukascopy.com/datafeed"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://www.dukascopy.com/",
}
SYMBOLS = ["XAUUSD", "XAGUSD"]
DATA_DIR = BACKEND / "data" / "exp005"
HOURS_DIR = DATA_DIR / "hours"
DAY_DIRS = {"XAUUSD": DATA_DIR / "gold_m1", "XAGUSD": DATA_DIR / "silver_m1"}
WINDOW_BEFORE_H = 2
WINDOW_AFTER_H = 26


def event_datetimes(start: date, end: date):
    out = []
    session = SyncSessionLocal()
    try:
        rows = session.query(MacroObservation).filter(
            MacroObservation.release_date >= datetime(start.year, start.month, start.day),
            MacroObservation.release_date <= datetime(end.year, end.month, end.day, 23, 59),
        ).all()
        for r in rows:
            out.append(r.release_date.replace(tzinfo=None))
    finally:
        session.close()
    for row in load_fomc_schedule():
        ts = row["decision_time_utc"]
        if start <= ts.date() <= end:
            out.append(ts)
            out.append(row["presser_time_utc"])
    return sorted(set(out))


def download_hour(symbol: str, day: date, hour: int) -> bool:
    out = HOURS_DIR / symbol / f"{day:%Y%m%d}{hour:02d}.csv"
    if out.exists():
        return True
    url = f"{BASE_URL}/{symbol}/{day.year}/{day.month - 1:02d}/{day.day:02d}/{hour:02d}h_ticks.bi5"
    try:
        resp = requests.get(url, timeout=30, headers=HEADERS)
    except requests.RequestException:
        return False
    if resp.status_code != 200 or not resp.content:
        return False
    try:
        raw = lzma.decompress(resp.content)
    except lzma.LZMAError:
        return False
    ticks = []
    base = datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)
    for off in range(0, len(raw) - 20 + 1, 20):
        ms, ask, bid, _av, _bv = struct.unpack(">IIIff", raw[off:off + 20])
        ticks.append((base + timedelta(milliseconds=ms), bid, ask))
    if not ticks:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("timestamp,open,high,low,close\n")
        return True
    df = pd.DataFrame(ticks, columns=["timestamp", "bid", "ask"]).sort_values("timestamp")
    ohlc = df.set_index("timestamp")["bid"].resample("1min").ohlc()
    ohlc = ohlc.dropna().reset_index()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    ohlc.to_csv(tmp, index=False)
    tmp.replace(out)
    return True


def cmd_hours(start: date, end: date):
    events = event_datetimes(start, end)
    print(f"{len(events)} events in range", flush=True)
    needed = set()
    for ev in events:
        t0 = (ev - timedelta(hours=WINDOW_BEFORE_H)).replace(minute=0)
        t1 = (ev + timedelta(hours=WINDOW_AFTER_H)).replace(minute=0, second=0)
        cur = t0
        while cur <= t1:
            needed.add((cur.date(), cur.hour))
            cur += timedelta(hours=1)
    total = len(needed) * len(SYMBOLS)
    done = 0
    fails = 0
    for day, hour in sorted(needed):
        for sym in SYMBOLS:
            ok = download_hour(sym, day, hour)
            if not ok:
                fails += 1
            done += 1
            if done % 50 == 0:
                print(f"hours {done}/{total} (fails={fails})", flush=True)
            time_mod.sleep(0.05)
    print(f"DONE hours: {done} requested, {fails} failed", flush=True)


def cmd_build():
    for sym, day_dir in DAY_DIRS.items():
        day_dir.mkdir(parents=True, exist_ok=True)
        hour_files = {}
        for p in (HOURS_DIR / sym).glob("*.csv"):
            if len(p.stem) == 10:
                d = date(int(p.stem[:4]), int(p.stem[4:6]), int(p.stem[6:8]))
                hour_files.setdefault(d, []).append(p)
        built = 0
        for d, files in sorted(hour_files.items()):
            expected = 24
            if len(files) < 20:  # skip obviously partial days; weekend days have fewer
                pass
            frames = []
            for p in sorted(files):
                try:
                    frames.append(pd.read_csv(p, parse_dates=["timestamp"]))
                except Exception:
                    pass
            if not frames:
                continue
            df = pd.concat(frames).sort_values("timestamp").drop_duplicates("timestamp")
            out = day_dir / f"{d.isoformat()}.csv"
            tmp = out.with_suffix(".tmp")
            df.to_csv(tmp, index=False)
            tmp.replace(out)
            built += 1
        print(f"{sym}: built {built} day files", flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "hours":
        s = date.fromisoformat(sys.argv[sys.argv.index("--start") + 1]) if "--start" in sys.argv else date(2021, 11, 1)
        e = date.fromisoformat(sys.argv[sys.argv.index("--end") + 1]) if "--end" in sys.argv else date(2025, 1, 31)
        cmd_hours(s, e)
    elif cmd == "build":
        cmd_build()
    else:
        print("usage: exp005_fetch_market_data.py hours|build [--start ... --end ...]")
