"""Benchmark harness for the research engine.

Read-only: fetches candles once from MT5 (or reuses a disk cache), then
times validate_strategy() end to end. Never places orders.

Usage:
    python tests/bench_research.py --candles 300 --candles 3000 --candles 10000
        [--symbol EURUSD] [--timeframe M5] [--label baseline] [--profile]

Writes results to data/bench/<label>.json and a cProfile text dump alongside.
"""
import argparse
import cProfile
import io
import json
import pstats
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

try:
    import MetaTrader5 as mt5
except ImportError:
    mt5 = None

from app.quant.schemas import Bar, Profile, AnalysisRequest, Asset
from app.quant.validation import validate_strategy
from app.quant.instruments import specification_fingerprint, classify_instrument

CACHE_DIR = BACKEND_ROOT / "data" / "bench"


def profile_for(info):
    return Profile(
        contract_size=info.trade_contract_size,
        tick_size=info.trade_tick_size,
        tick_value=getattr(info, "trade_tick_value", None),
        point=info.point,
        digits=info.digits,
        volume_min=info.volume_min,
        volume_max=info.volume_max,
        volume_step=info.volume_step,
        profit_currency=getattr(info, "currency_profit", None),
        account_currency="USD",
        calculation_mode=info.trade_calc_mode,
        order_mode=info.order_mode,
        trade_mode=info.trade_mode,
        minimum_stop=getattr(info, "trade_stops_level", 0) * info.point,
        commission_per_lot=0,
        financing_long=0,
        financing_short=0,
        slippage_ticks=0,
        market_impact_ticks_per_lot=0,
        spread_price=None,
        price_basis="bid",
        costs_confirmed=False,
        slippage_confirmed=False,
        specification_confirmed=True,
        specification_source=f"MT5 symbol_info; {getattr(info, 'path', '')}",
        specification_fingerprint=specification_fingerprint(info),
        asset_class=classify_instrument(info, mt5),
        broker_group=getattr(info, "path", "") or "",
    )


def fetch_candles(symbol, timeframe, count):
    """Fetch once, then reuse the immutable disk cache."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = CACHE_DIR / f"{symbol.replace(' ', '_').replace('/', '_')}_{timeframe}_{count}.npz"
    if cache_path.exists():
        with np.load(cache_path) as data:
            raw = data["bars"]
        return [Bar(timestamp=int(r[0]), open=float(r[1]), high=float(r[2]), low=float(r[3]),
                    close=float(r[4]), volume=float(r[5]), spread=float(r[6])) for r in raw]
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    info = mt5.symbol_info(symbol)
    if info is None:
        raise RuntimeError(f"Unknown symbol: {symbol}")
    mt5.symbol_select(symbol, True)
    period = getattr(mt5, f"TIMEFRAME_{timeframe}")
    raw = mt5.copy_rates_from_pos(symbol, period, 0, count)
    mt5.shutdown()
    if raw is None or len(raw) < count:
        raise RuntimeError(f"Need {count} candles for {symbol} {timeframe}; got {0 if raw is None else len(raw)}")
    raw = raw[:count]  # chronological, oldest first
    bars = np.array([[int(r["time"]), float(r["open"]), float(r["high"]), float(r["low"]),
                      float(r["close"]), float(r["tick_volume"]), float(r["spread"]) * info.point]
                     for r in raw])
    np.savez(cache_path, bars=bars)
    return [Bar(timestamp=int(r[0]), open=float(r[1]), high=float(r[2]), low=float(r[3]),
                close=float(r[4]), volume=float(r[5]), spread=float(r[6])) for r in bars]


def fetch_spec(symbol):
    """Fetch the specification once (tiny ID probe) without keeping a terminal session."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = CACHE_DIR / f"{symbol.replace(' ', '_').replace('/', '_')}_spec.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text())
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    info = mt5.symbol_info(symbol)
    if info is None:
        raise RuntimeError(f"Unknown symbol: {symbol}")
    spec = {
        "contract_size": info.trade_contract_size,
        "tick_size": info.trade_tick_size,
        "tick_value": getattr(info, "trade_tick_value", None),
        "point": info.point,
        "digits": info.digits,
        "volume_min": info.volume_min,
        "volume_max": info.volume_max,
        "volume_step": info.volume_step,
        "profit_currency": getattr(info, "currency_profit", None),
        "calculation_mode": info.trade_calc_mode,
        "order_mode": info.order_mode,
        "trade_mode": info.trade_mode,
        "minimum_stop": getattr(info, "trade_stops_level", 0) * info.point,
        "spread_points_snapshot": info.spread,
        "specification_fingerprint": specification_fingerprint(info),
        "asset_class": classify_instrument(info, mt5),
        "broker_group": getattr(info, "path", "") or "",
    }
    cache_path.write_text(json.dumps(spec))
    mt5.shutdown()
    return spec


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candles", type=int, action="append", default=[300])
    parser.add_argument("--symbol", default="EURUSD")
    parser.add_argument("--timeframe", default="M5")
    parser.add_argument("--label", default="run")
    parser.add_argument("--profile", action="store_true", help="cProfile the largest candle count")
    args = parser.parse_args()

    # rebuild from spec dict cleanly
    spec = fetch_spec(args.symbol)
    profile = Profile(
        contract_size=spec["contract_size"], tick_size=spec["tick_size"], tick_value=spec["tick_value"],
        point=spec["point"], digits=spec["digits"], volume_min=spec["volume_min"],
        volume_max=spec["volume_max"], volume_step=spec["volume_step"],
        profit_currency=spec["profit_currency"], account_currency="USD",
        calculation_mode=spec["calculation_mode"], order_mode=spec["order_mode"],
        trade_mode=spec["trade_mode"], minimum_stop=spec["minimum_stop"],
        commission_per_lot=0, financing_long=0, financing_short=0,
        slippage_ticks=0, market_impact_ticks_per_lot=0, spread_price=None,
        price_basis="bid", costs_confirmed=False, slippage_confirmed=False,
        specification_confirmed=True,
        specification_source=f"MT5 symbol_info; {spec['broker_group']}",
        specification_fingerprint=spec["specification_fingerprint"],
        asset_class=spec["asset_class"], broker_group=spec["broker_group"],
    )

    results = {"label": args.label, "symbol": args.symbol, "timeframe": args.timeframe,
               "captured_at": datetime.now(timezone.utc).isoformat(), "runs": []}
    largest = max(args.candles)
    rows = []
    for count in sorted(set(args.candles)):
        bars = fetch_candles(args.symbol, args.timeframe, count)
        request = AnalysisRequest(
            assets=[Asset(symbol=args.symbol, timeframe=args.timeframe)],
            timeframe=args.timeframe, days=34, initial_balance=10000,
        )
        stages = []
        t0 = time.perf_counter()
        if args.profile and count == largest:
            profiler = cProfile.Profile()
            profiler.enable()
        try:
            validation = validate_strategy(bars, request, profile, args.symbol,
                                           lambda stage: stages.append(stage))
            error = None
        except Exception as exc:
            validation, error = None, f"{type(exc).__name__}: {exc}"
        if args.profile and count == largest:
            profiler.disable()
        elapsed = time.perf_counter() - t0
        details = {"checks": validation["checks"], "passed": validation["passed"],
                   "oos_trades": validation["oos_trades"],
                   "holdout_trades": validation["holdout"]["total_trades"]} if validation else {}
        rows.append({"candles": count, "runtime_sec": round(elapsed, 3),
                     "error": error, **details})
        print(json.dumps(rows[-1]))
    results["runs"] = rows

    if args.profile:
        stream = io.StringIO()
        stats = pstats.Stats(profiler, stream=stream)
        stats.sort_stats("cumulative").print_stats(45)
        stats.sort_stats("tottime").print_stats(45)
        (CACHE_DIR / f"{args.label}_profile.txt").write_text(stream.getvalue())
        results["profile_dump"] = f"data/bench/{args.label}_profile.txt"

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out = CACHE_DIR / f"{args.label}.json"
    out.write_text(json.dumps(results, indent=2))
    print(f"saved: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
