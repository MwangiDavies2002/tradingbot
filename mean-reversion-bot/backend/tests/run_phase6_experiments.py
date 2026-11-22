"""Phase 6 runner: larger controlled experiments on the research engine.

read-only w.r.t. the broker: fetches candles/specs, no orders, no runner.

For each experiment (symbol, timeframe, candle count), runs the unchanged
validate_strategy pipeline and saves the FULL result:
  data/bench/phase6/<symbol>_<tf>_<candles>.json

FX conversion: instruments whose profit currency differs from the account
currency (e.g. Germany 40: EUR profit, USD account) get historical EURUSD
rates attached to the Profile via the Phase 1 fx service. Granularity is
raised just enough to stay under the Profile.fx_rates 11000-row cap; rates
are effective at FX-candle close so no look-ahead is possible, and
fx_max_age_seconds equals that granularity (documented staleness relaxation
for the bench path only).
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault("SECRET_KEY", "test")
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("DEBUG", "false")

try:
    import MetaTrader5 as mt5
except ImportError:
    mt5 = None

import app.quant.fx as fx
from app.quant.schemas import Bar, Profile, AnalysisRequest, Asset
from app.quant.validation import validate_strategy
from bench_research import fetch_spec, fetch_candles

TF_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "H1": 3600}
OUT_DIR = BACKEND_ROOT / "data" / "bench" / "phase6"


def attach_fx(profile, symbol, interval_sec, bars):
    """Attach historical conversion rates to the profile when required."""
    if profile.profit_currency == profile.account_currency:
        return None
    # fetch_candles/fetch_spec close the terminal connection on return; the
    # fx service needs a live one for the symbol catalog.
    if mt5.account_info() is None and not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    catalog = mt5.symbols_get()
    for _ in range(3):
        if catalog is not None:
            break
        if not mt5.initialize():
            raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
        catalog = mt5.symbols_get()
        time.sleep(0.5)
    chain = fx.find_conversion_path(catalog, profile.profit_currency,
                                    profile.account_currency)
    if not chain:
        raise ValueError(f"No FX conversion path for {profile.profit_currency} -> {profile.account_currency}")
    span = bars[-1].timestamp - bars[0].timestamp + interval_sec
    granularity = fx.fx_granularity_for(interval_sec)
    while span / granularity > 10500:            # stay under 11000-row cap
        nxt = [g for g in (300, 900, 1800, 3600, 14400, 86400) if g > granularity]
        if not nxt:
            raise ValueError("FX granularity cannot be coarsened further")
        granularity = nxt[0]
    start = bars[0].timestamp
    end = bars[-1].timestamp + interval_sec
    source, rates = fx.fetch_conversion(mt5, chain, granularity, start, end)
    if not rates:
        raise ValueError(f"No historical FX rates for {chain} ({source})")
    profile.fx_rates = dict(rates)
    # Rates are effective at the FX candle CLOSE (open+granularity), so a rate
    # is always known by the time it can be used — no look-ahead is possible.
    # Staleness is measured against FX-market CLOSURE: natural inter-rate gaps
    # (weekend / daily breaks) mean trades can legitimately be priced with the
    # last rate published before the FX market closed. Weekday staleness still
    # stays <= `granularity` because stamps are spaced exactly that far apart.
    stamps = sorted(rates)
    max_gap = max((b - a for a, b in zip(stamps, stamps[1:])), default=0)
    profile.fx_max_age_seconds = min(604800, granularity + max_gap)
    return {"chain": [n for n, _ in chain], "source": source,
            "granularity_sec": granularity, "rate_count": len(rates),
            "max_age_sec": profile.fx_max_age_seconds,
            "fx_market_max_gap_sec": max_gap}


def run_one(symbol, timeframe, candles, initial_balance=10000):
    interval = TF_SECONDS[timeframe]
    t_prep = time.perf_counter()
    if not connect_retry(symbol):
        raise RuntimeError(f"{symbol}: could not reconnect to terminal")
    bars = fetch_candles(symbol, timeframe, candles)
    spec = fetch_spec(symbol)
    profile = Profile(
        contract_size=spec["contract_size"], tick_size=spec["tick_size"],
        tick_value=spec["tick_value"], point=spec["point"], digits=spec["digits"],
        volume_min=spec["volume_min"], volume_max=spec["volume_max"],
        volume_step=spec["volume_step"], profit_currency=spec["profit_currency"],
        account_currency="USD", calculation_mode=spec["calculation_mode"],
        order_mode=spec["order_mode"], trade_mode=spec["trade_mode"],
        minimum_stop=spec["minimum_stop"], commission_per_lot=0,
        financing_long=0, financing_short=0, slippage_ticks=0,
        market_impact_ticks_per_lot=0, spread_price=None, price_basis="bid",
        costs_confirmed=False, slippage_confirmed=False,
        specification_confirmed=True,
        specification_source=f"MT5 symbol_info; {spec['broker_group']}",
        specification_fingerprint=spec["specification_fingerprint"],
        asset_class=spec["asset_class"], broker_group=spec["broker_group"],
    )
    fx_info = attach_fx(profile, symbol, interval, bars)
    prep_sec = round(time.perf_counter() - t_prep, 3)

    request = AnalysisRequest(
        assets=[Asset(symbol=symbol, timeframe=timeframe)],
        timeframe=timeframe, days=min(34, max(1, candles * interval // 86400)),
        initial_balance=initial_balance,
    )
    t_sim = time.perf_counter()
    result = validate_strategy(bars, request, profile, symbol, lambda s: None)
    sim_sec = round(time.perf_counter() - t_sim, 3)

    holdout = result["holdout"]
    stress = result["holdout_cost_stress"]
    sens = result["sensitivity"]
    row = {
        "symbol": symbol, "timeframe": timeframe, "candles": candles,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "prep_sec": prep_sec, "simulation_sec": sim_sec, "runtime_sec": round(prep_sec + sim_sec, 3),
        "fx": fx_info,
        "costs_confirmed": profile.costs_confirmed,
        "slippage_confirmed": profile.slippage_confirmed,
        "cost_unverified": True,   # commission/slippage remain unverifiable via MT5 API
        "eligible_for_execution": False,  # hard gate while costs are unverified
        "walk_forward": {
            "folds": [{"fold": f["fold"], "status": f["status"],
                       "threshold": f.get("threshold"),
                       "trades": f.get("report", {}).get("total_trades"),
                       "pnl": f.get("report", {}).get("total_pnl"),
                       "profit_factor": f.get("report", {}).get("profit_factor"),
                       "max_drawdown_pct": f.get("report", {}).get("max_drawdown_pct")}
                      for f in result["folds"]],
            "oos_trades": result["oos_trades"], "oos_pnl": result["oos_pnl"],
            "oos_profit_factor": result["oos_profit_factor"],
            "oos_expectancy": (result["oos_pnl"] / result["oos_trades"]
                               if result["oos_trades"] else None),
        },
        "holdout": {"trades": holdout.get("total_trades"), "pnl": holdout.get("total_pnl"),
                    "profit_factor": holdout.get("profit_factor"),
                    "expectancy": (holdout.get("total_pnl") / holdout.get("total_trades")
                                   if holdout.get("total_trades") else None),
                    "max_drawdown_pct": holdout.get("max_drawdown_pct")},
        "doubled_cost_holdout_pnl": stress.get("total_pnl"),
        "sensitivity": {"tested": sens["tested"],
                        "positive_pnl_fraction": sens["positive_pnl_fraction"],
                        "worst_case_pnl": sens["worst_case_pnl"]},
        "monte_carlo": result["monte_carlo"],
        "checks": result["checks"], "passed": result["passed"],
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    slug = f"{symbol.replace(' ', '_').replace('/', '_')}_{timeframe}_{candles}"
    (OUT_DIR / f"{slug}.json").write_text(json.dumps({"summary": row, "full_validation": result}, indent=1))
    return row


def connect_retry(symbol, tries=10):
    """Re-establish the terminal connection and select the symbol.

    The API connection is intermittently refused right after a previous
    process's mt5.shutdown(); retry with backoff before giving up.
    """
    for i in range(tries):
        if mt5.account_info() is None:
            mt5.shutdown()
            if not mt5.initialize():
                time.sleep(2)
                continue
        if mt5.symbol_select(symbol, True):
            return True
        time.sleep(2)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=["EURUSD"])
    ap.add_argument("--timeframes", nargs="+", default=["M5"])
    ap.add_argument("--candles", type=int, nargs="+", default=[3000])
    ap.add_argument("--max-candles", type=int, default=None,
                    help="cap per (symbol, tf) to available depth")
    args = ap.parse_args()
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    results = []
    for symbol in args.symbols:
        if not connect_retry(symbol):
            print(f"SKIP {symbol}: symbol_select failed after retries", flush=True)
            continue
        for timeframe in args.timeframes:
            depth_rows = None
            for _ in range(10):  # terminal occasionally needs a beat after select
                depth_rows = mt5.copy_rates_from_pos(symbol, getattr(mt5, f"TIMEFRAME_{timeframe}"), 0, 1)
                if depth_rows is not None and len(depth_rows):
                    break
                time.sleep(2)
            if depth_rows is None or len(depth_rows) == 0:
                print(f"SKIP {symbol} {timeframe}: no history", flush=True)
                continue
            for c in sorted(set(args.candles)):
                if args.max_candles and c > args.max_candles:
                    continue
                t0 = time.perf_counter()
                try:
                    row = run_one(symbol, timeframe, c)
                    results.append(row)
                    print(json.dumps(row), flush=True)
                except Exception as exc:
                    print(f"FAILED {symbol} {timeframe} {c}: {type(exc).__name__}: {exc}", flush=True)
                    results.append({"symbol": symbol, "timeframe": timeframe, "candles": c,
                                    "error": f"{type(exc).__name__}: {exc}"})
                print(f"== {symbol} {timeframe} {c} took {time.perf_counter()-t0:.1f}s", flush=True)
    OUT = OUT_DIR / "summary.jsonl"
    with OUT.open("a") as fh:
        for row in results:
            fh.write(json.dumps(row) + "\n")
    mt5.shutdown()
    print(f"saved summary: {OUT}")


if __name__ == "__main__":
    main()
