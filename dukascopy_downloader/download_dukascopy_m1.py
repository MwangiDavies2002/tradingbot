"""Download Dukascopy tick data and build resumable M1 bid candles.

Downloads tick data in monthly chunks. Each completed month is saved as its
own cached CSV under ~/Downloads/TradingData/cache/<symbol>/ and written
atomically (tmp file + rename), so re-running the script skips finished
months and only redownloads the one that was interrupted.
"""

import argparse
import lzma
import struct
import time
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

# 5 years of history
END = datetime.now(timezone.utc).date()
START = END - timedelta(days=1826)

OUTPUT = Path.home() / "Downloads" / "TradingData"
OUTPUT.mkdir(parents=True, exist_ok=True)

INSTRUMENTS = {
    "EURUSD": "EURUSD",
    "GBPUSD": "GBPUSD",
    "XAUUSD": "XAUUSD",
}

BASE_URL = "https://www.dukascopy.com/datafeed"

# Cloudflare rejects requests without a browser-like User-Agent (403)
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
}


def month_chunks(start, end):
    """Yield (first_day, last_day) for each month in [start, end]."""
    cur = date(start.year, start.month, 1)
    while cur <= end:
        last = date(cur.year, cur.month, monthrange(cur.year, cur.month)[1])
        yield max(cur, start), min(last, end)
        cur = (last + timedelta(days=1))


def download_hour(symbol, day, hour):
    url = (
        f"{BASE_URL}/{symbol}/"
        f"{day.year}/{day.month - 1:02d}/{day.day:02d}/"
        f"{hour:02d}h_ticks.bi5"
    )

    response = requests.get(url, timeout=30, headers=HEADERS)

    if response.status_code != 200 or not response.content:
        return []

    try:
        raw = lzma.decompress(response.content)
    except lzma.LZMAError:
        return []

    # Dukascopy tick record: milliseconds, ask, bid, ask volume, bid volume
    records = []
    record_size = 20

    for offset in range(0, len(raw) - record_size + 1, record_size):
        ms, ask, bid, ask_vol, bid_vol = struct.unpack(
            ">IIIff", raw[offset:offset + record_size]
        )

        timestamp = datetime(
            day.year, day.month, day.day, hour,
            tzinfo=timezone.utc
        ) + timedelta(milliseconds=ms)

        records.append((timestamp, bid, ask, bid_vol, ask_vol))

    return records


def ticks_to_m1(all_ticks):
    df = pd.DataFrame(
        all_ticks,
        columns=["timestamp", "bid", "ask", "bid_volume", "ask_volume"]
    )
    df = df.sort_values("timestamp").drop_duplicates("timestamp")

    # Build one-minute BID OHLC candles.
    bid = df.set_index("timestamp")["bid"]

    candles = bid.resample("1min").ohlc()
    candles["tick_volume"] = bid.resample("1min").count()

    return candles.dropna().reset_index()


def download_month(symbol, first_day, last_day, cache_dir):
    """Download one month of ticks, cache its M1 candles atomically."""
    all_ticks = []
    day = first_day

    while day <= last_day:
        for hour in range(24):
            try:
                all_ticks.extend(download_hour(symbol, day, hour))
            except Exception as error:
                print(f"Warning: {symbol} {day} {hour}: {error}")

            time.sleep(0.05)

        print(f"{symbol}: completed {day}", flush=True)
        day += timedelta(days=1)

    if not all_ticks:
        print(f"{symbol}: no data for {first_day:%Y-%m}")
        return

    candles = ticks_to_m1(all_ticks)

    tmp = cache_dir / "_tmp_month.csv"
    final = cache_dir / f"{first_day:%Y-%m}.csv"

    candles.to_csv(tmp, index=False)
    tmp.replace(final)  # atomic: resume never sees a partial month

    print(f"{symbol}: cached {first_day:%Y-%m} ({len(candles):,} M1 candles)", flush=True)


def combine_symbol(symbol, start, end, cache_dir):
    """Combine all cached month files into the final CSV."""
    frames = []
    for first_day, _ in month_chunks(start, end):
        month_file = cache_dir / f"{first_day:%Y-%m}.csv"
        if month_file.exists():
            frames.append(pd.read_csv(month_file, parse_dates=["timestamp"]))

    if not frames:
        print(f"{symbol}: nothing cached, skipping combine")
        return

    df = pd.concat(frames, ignore_index=True)
    df = df.sort_values("timestamp").drop_duplicates("timestamp")

    filename = OUTPUT / f"{symbol.lower()}_m1_{start}_{end}.csv"
    df.to_csv(filename, index=False)

    print(f"Saved: {filename}", flush=True)
    print(f"M1 candles: {len(df):,}")
    print(f"Period: {df.timestamp.min()} to {df.timestamp.max()}", flush=True)


def download_symbol(symbol, start, end):
    print(f"\nDownloading {symbol}...", flush=True)

    cache_dir = OUTPUT / "cache" / symbol.lower()
    cache_dir.mkdir(parents=True, exist_ok=True)

    for first_day, last_day in month_chunks(start, end):
        if (cache_dir / f"{first_day:%Y-%m}.csv").exists():
            print(f"{symbol}: {first_day:%Y-%m} already cached, skipping", flush=True)
            continue
        download_month(symbol, first_day, last_day, cache_dir)

    combine_symbol(symbol, start, end, cache_dir)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--days", type=int, default=None,
        help="Override history length in days (e.g. --days 3 for a quick test); "
             "default is the full 1826-day window."
    )
    args = parser.parse_args()

    global START
    if args.days is not None:
        START = END - timedelta(days=args.days)
        print(f"Test run: last {args.days} days ({START} to {END})", flush=True)

    for symbol in INSTRUMENTS.values():
        download_symbol(symbol, START, END)

    print("\nAll downloads completed.", flush=True)


if __name__ == "__main__":
    main()
