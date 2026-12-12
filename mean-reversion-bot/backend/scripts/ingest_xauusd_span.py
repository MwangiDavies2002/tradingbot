"""Stage 2B: build one continuous multi-month XAUUSD M1 dataset from the
verified Dukascopy source parquets and upload it through the existing
/api/csv-data/datasets endpoint. Upserts mean no candle data is duplicated.

Run: ./.venv/Scripts/python.exe scripts/ingest_xauusd_span.py 2021-11 2022-04
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

BASE = "http://127.0.0.1:8000/api/csv-data/datasets"
SRC = Path(r"C:/Users/win/Downloads/TradingData/data/m1/Forex/Metals/XAU-USD/BID")


def main() -> None:
    start, end = sys.argv[1], sys.argv[2]
    months = sorted(p.stem for p in SRC.glob("*.parquet"))
    selected = [m for m in months if start <= m <= end]
    if not selected:
        sys.exit(f"no parquet months between {start} and {end}")
    frames = []
    for m in selected:
        df = pd.read_parquet(SRC / f"{m}.parquet")
        df["time"] = df["time"].dt.strftime("%Y-%m-%d %H:%M:%S")
        frames.append(df)
    full = pd.concat(frames, ignore_index=True)
    full = full.sort_values("time").drop_duplicates(subset="time", keep="first")
    span = f"XAUUSD {start}..{end} M1"
    body = {
        "name": span,
        "symbol": "XAUUSD",
        "timeframe": "auto",
        "notes": (f"Continuous {start}..{end} span built from Dukascopy XAU-USD "
                  "BID monthlies (Stage 2B), uploaded via the guarded csv-data "
                  "endpoint; candles upsert onto the existing XAUUSD store"),
        "filename": f"{start}_{end}.parquet",
        "csv_content": full.to_csv(index=False),
    }
    req = urllib.request.Request(
        BASE, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    try:
        resp = json.loads(urllib.request.urlopen(req, timeout=290).read())
        ds = resp["dataset"]
        print(json.dumps({"dataset_id": ds["id"], "name": ds["name"],
                          "row_count": ds["row_count"],
                          "first_ts": ds["first_ts"], "last_ts": ds["last_ts"]}))
    except urllib.error.HTTPError as e:
        sys.exit(f"{e.code}: {e.read().decode()[:300]}")


if __name__ == "__main__":
    main()
