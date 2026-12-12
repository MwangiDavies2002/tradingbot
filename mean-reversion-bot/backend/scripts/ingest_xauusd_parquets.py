"""Stage 2B: re-ingest XAUUSD M1 monthly parquets through the existing
/api/csv-data/datasets upload endpoint (the same guarded path the UI uses,
with the C6 recurrence guard active). Symbol is stated explicitly; source
files are the verified Dukascopy XAU-USD BID monthlies.

Run: ./.venv/Scripts/python.exe scripts/ingest_xauusd_parquets.py [N_MONTHS]
"""
import json
import sys
import time
import urllib.error
import urllib.request

import pandas as pd

BASE = "http://127.0.0.1:8000/api/csv-data/datasets"
SRC = r"C:/Users/win/Downloads/TradingData/data/m1/Forex/Metals/XAU-USD/BID"


def upload(month: str) -> dict:
    df = pd.read_parquet(f"{SRC}/{month}.parquet")
    df["time"] = df["time"].dt.strftime("%Y-%m-%d %H:%M:%S")
    body = {
        "name": f"XAUUSD {month} M1",
        "symbol": "XAUUSD",
        "timeframe": "auto",
        "notes": ("Re-ingested from Dukascopy source parquet (Stage 2B): "
                  "restores XAUUSD candle store lost in the pre-Stage-1 C6 "
                  "overwrite; uploaded via the guarded csv-data endpoint"),
        "filename": f"{month}.parquet",
        "csv_content": df.to_csv(index=False),
    }
    req = urllib.request.Request(
        BASE, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    try:
        resp = json.loads(urllib.request.urlopen(req, timeout=290).read())
        return {"month": month, "ok": True,
                "rows": resp["dataset"]["row_count"],
                "dataset_id": resp["dataset"]["id"]}
    except urllib.error.HTTPError as e:
        return {"month": month, "ok": False, "error": f"{e.code}: {e.read().decode()[:200]}"}


def main() -> None:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
    months = sorted(p.stem for p in pd.io.common.stringify_path(SRC).__class__ and __import__("pathlib").Path(SRC).glob("*.parquet"))
    if limit:
        months = months[:limit]
    results = []
    for i, m in enumerate(months, 1):
        t0 = time.time()
        r = upload(m)
        r["seconds"] = round(time.time() - t0, 1)
        results.append(r)
        print(f"[{i}/{len(months)}] {m}: {'OK ' + str(r['rows']) + ' rows' if r['ok'] else r['error']}", flush=True)
    ok = [r for r in results if r["ok"]]
    print(f"DONE: {len(ok)}/{len(results)} uploaded, total rows {sum(r['rows'] for r in ok)}", flush=True)
    with open("scripts/xauusd_ingest_log.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)


if __name__ == "__main__":
    main()
