"""Phase 3 audit: historical data coverage matrix from the connected MT5 terminal.

Read-only: symbol_info, copy_rates_range, copy_ticks_range. No orders.

For every SYMBOL x TIMEFRAME reports:
  - first available candle timestamp, last available candle timestamp
  - total candles retrieved (full history via copy_rates_range — NOT the
    10,000-bar single-request cap)
  - duplicate timestamps
  - missing intervals, classified:
      * weekend (gap contains Saturday and/or Sunday)
      * daily-break (repeated same-time-of-day gap on trading days; also
        reported as its median daily break window, broker schedule)
      * unclassified (potential data outage or broker-specific closure)
  - spread column availability (bars with spread > 0)
  - tick-data availability (copy_ticks_range probes for a recent day and a
    day inside the first available month)

Results -> data/bench/coverage_matrix.json
"""
import argparse
import json
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

try:
    import MetaTrader5 as mt5
except ImportError:
    print("MetaTrader5 package not available", file=sys.stderr)
    sys.exit(1)

SYMBOLS = ("EURUSD", "GBPUSD", "XAUUSD", "Germany 40",
           "Volatility 75 Index", "Crash 1000 Index", "Step Index")
TIMEFRAMES = (("M1", 60), ("M5", 300), ("M15", 900), ("H1", 3600))
OUT = BACKEND_ROOT / "data" / "bench" / "coverage_matrix.json"

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def classify_gaps(stamps, interval):
    """stamps: sorted unique epoch-seconds int list. Returns classification."""
    dups = len(stamps) - len(set(stamps))
    uniq = sorted(set(stamps))
    gaps = []
    for a, b in zip(uniq, uniq[1:]):
        d = b - a
        if d == interval:
            continue
        missing = round(d / interval) - 1
        gap_start, gap_end = a + interval, b - interval  # epoch of missing bars (first..last)
        weekend = daily_break = False
        t = gap_start
        days = set()
        while t <= gap_end:
            days.add(datetime.fromtimestamp(t, tz=timezone.utc).date().weekday())
            t += 86400 - (t % 86400)  # hop to next UTC midnight
        has_sat_sun = 5 in days or 6 in days
        # weekend: gap spans >= ~40h and includes Sat/Sun
        if has_sat_sun and d >= 2 * 86400 - 4 * 3600:
            weekend = True
        else:
            daily_break = not has_sat_sun
        gaps.append({
            "start": gap_start, "end": gap_end, "missing_bars": missing,
            "class": "weekend" if weekend else ("daily_break" if daily_break else "unclassified"),
        })
    kind_count = Counter(g["class"] for g in gaps)
    unclassified = [g for g in gaps if g["class"] == "unclassified"]
    daily_break_hours = Counter()
    for g in gaps:
        if g["class"] == "daily_break":
            s = datetime.fromtimestamp(g["start"], tz=timezone.utc)
            daily_break_hours[s.hour] += 1
    top_break = daily_break_hours.most_common(2)
    return {
        "duplicate_timestamps": dups,
        "gap_instances": len(gaps),
        "gap_missing_bars": sum(g["missing_bars"] for g in gaps),
        "gap_classes": dict(kind_count),
        "unclassified_examples": [
            {"start": datetime.fromtimestamp(g["start"], tz=timezone.utc).isoformat(),
             "end": datetime.fromtimestamp(g["end"], tz=timezone.utc).isoformat(),
             "missing_bars": g["missing_bars"]} for g in unclassified[:8]
        ],
        "daily_break_utc_hours": dict(top_break),
    }


def fetch_full_history(symbol, tf_name, chunk=10000, max_chunks=50):
    """Walk the full available history backwards in chunk-sized requests.

    copy_rates_range is refused by the broker for wide windows; paginating
    copy_rates_from_pos distinguishes full-depth coverage from the 10,000-bar
    single-request cap.
    """
    tf = getattr(mt5, f"TIMEFRAME_{tf_name}")
    parts = []
    for k in range(max_chunks):
        pos = k * chunk
        rates = mt5.copy_rates_from_pos(symbol, tf, pos, chunk)
        if rates is None or len(rates) == 0:
            break
        parts.append(rates)
        if len(rates) < chunk:
            break
    if not parts:
        return None
    from numpy import concatenate
    return concatenate(parts[::-1])  # oldest first


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ticks", action="store_true",
                        help="also probe tick-data availability (slow on Deriv)")
    args = parser.parse_args()
    if not mt5.initialize():
        print(f"MT5 initialize failed: {mt5.last_error()}", file=sys.stderr)
        sys.exit(1)
    out = {"captured_at": datetime.now(timezone.utc).isoformat(),
           "account": (mt5.account_info() or None) and mt5.account_info().login,
           "symbols": {}}
    for symbol in SYMBOLS:
        info = mt5.symbol_info(symbol)
        if info is None:
            out["symbols"][symbol] = {"status": "symbol_unavailable"}
            continue
        if not mt5.symbol_select(symbol, True):
            out["symbols"][symbol] = {"status": "select_failed"}
            continue
        sym_row = {"digits": info.digits, "point": info.point,
                   "spread_current_points": info.spread,
                   "trade_mode": info.trade_mode,
                   "timeframes": {}}
        for tf_name, interval in TIMEFRAMES:
            tf = getattr(mt5, f"TIMEFRAME_{tf_name}", None)
            if tf is None:
                continue
            _t0 = time.perf_counter()
            rates = fetch_full_history(symbol, tf_name)
            print(f"  [{symbol} {tf_name}] history fetch {time.perf_counter()-_t0:.1f}s n={0 if rates is None else len(rates)}", flush=True)
            if rates is None or len(rates) == 0:
                sym_row["timeframes"][tf_name] = {"status": "no_history"}
                continue
            stamps = [int(r["time"]) for r in rates]
            gaps = classify_gaps(stamps, interval)
            spread_pos = sum(1 for r in rates if r["spread"] > 0)

            _t1 = time.perf_counter()
            single_req = mt5.copy_rates_from_pos(symbol, tf, 0, 100000)
            single_req_n = 0 if single_req is None else len(single_req)
            print(f"  [{symbol} {tf_name}] single_req {time.perf_counter()-_t1:.1f}s", flush=True)

            # Tick availability probes: optional (broker can take minutes to
            # serve tick history). 1-hour windows, recent + oldest month.
            probes = {}
            if args.ticks:
                last_ts = stamps[-1]
                for label, p_start in (
                    ("recent", datetime.fromtimestamp(last_ts, tz=timezone.utc) - timedelta(hours=1)),
                    ("oldest", datetime.fromtimestamp(stamps[0], tz=timezone.utc)),
                ):
                    try:
                        _t2 = time.perf_counter()
                        ticks = mt5.copy_ticks_range(symbol, p_start, p_start + timedelta(hours=1), mt5.COPY_TICKS_TRADE)
                        print(f"  [{symbol} {tf_name}] tick probe {label} {time.perf_counter()-_t2:.1f}s", flush=True)
                        probes[label] = {"ticks": 0 if ticks is None else len(ticks),
                                         "window": p_start.isoformat()}
                    except Exception as exc:
                        probes[label] = {"error": str(exc)[:120]}
            sym_row["timeframes"][tf_name] = {
                "status": "ok",
                "first_ts": datetime.fromtimestamp(stamps[0], tz=timezone.utc).isoformat(),
                "last_ts": datetime.fromtimestamp(stamps[-1], tz=timezone.utc).isoformat(),
                "total_candles_full_history": len(stamps),
                "max_single_request": single_req_n,
                "reference_interval_sec": interval,
                "spread_bars_positive": spread_pos,
                "spread_ratio": round(spread_pos / len(stamps), 4),
                "tick_probes": probes,
                **gaps,
            }
            print(f"{symbol} {tf_name}: {len(stamps)} candles, dups={gaps['duplicate_timestamps']}, gaps={gaps['gap_classes']}", flush=True)
        out["symbols"][symbol] = sym_row
    mt5.shutdown()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1))
    print(f"saved: {OUT}")


if __name__ == "__main__":
    main()
