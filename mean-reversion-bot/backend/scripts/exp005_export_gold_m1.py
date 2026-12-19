"""Export XAUUSD M1 candles from the local DB to Exp005 day CSV files.

Source: backend/data/local.db, candles table (symbol='XAUUSD'), minute rows
exported from the user's MT5 terminal. Rows are stamped by candle OPEN time.

Writes: backend/data/exp005/gold_m1/{YYYY-MM-DD}.csv
"""

import sqlite3
import sys
from pathlib import Path

import pandas as pd

BACKEND = Path(__file__).resolve().parents[1]
OUT = BACKEND / "data" / "exp005" / "gold_m1"

START = "2021-11-23"
END = "2024-12-31"


def main() -> None:
    con = sqlite3.connect(BACKEND / "data" / "local.db")
    df = pd.read_sql_query(
        "SELECT ts, open, high, low, close FROM candles "
        "WHERE symbol='XAUUSD' AND ts >= ? AND ts <= ? ORDER BY ts",
        con, params=(f"{START} 00:00:00", f"{END} 23:59:59"),
    )
    con.close()
    df["ts"] = pd.to_datetime(df["ts"])
    OUT.mkdir(parents=True, exist_ok=True)
    built = 0
    for day, g in df.groupby(df["ts"].dt.date):
        out = OUT / f"{day.isoformat()}.csv"
        tmp = out.with_suffix(".tmp")
        g.rename(columns={"ts": "timestamp"})[
            ["timestamp", "open", "high", "low", "close"]
        ].to_csv(tmp, index=False)
        tmp.replace(out)
        built += 1
    print(f"gold_m1: exported {built} day files, {len(df)} rows")


if __name__ == "__main__":
    main()
