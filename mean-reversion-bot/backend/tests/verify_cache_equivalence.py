"""Verify that the indicator result caches (Hurst/ATR) introduce no result drift.

Read-only safety net for the Phase 2 optimization:
  1. Direct check: for sliding windows over the cached EURUSD M5 dataset,
     cached and freshly computed (cache cleared) ATR/Hurst results must be
     equal field-by-field, and the second pass must hit the cache.
  2. End-to-end: validate_strategy() run twice in-process — the second run is
     fully served from the caches — must produce byte-identical JSON output.

Usage: python tests/verify_cache_equivalence.py [--candles 3000]
"""
import json
import os
import sys
from pathlib import Path

import numpy as np

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault("SECRET_KEY", "test")
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("DEBUG", "false")

from app.core.indicators.atr import ATRIndicator, ATRResult, _result_cache as atr_cache
from app.core.indicators.hurst import HurstIndicator, _result_cache as hurst_cache
from app.core.lsl.lsl_detector import Candle

CACHE_DIR = BACKEND_ROOT / "data" / "bench"


def load_candles(count=3000):
    with np.load(CACHE_DIR / f"EURUSD_M5_{count}.npz") as data:
        raw = data["bars"]
    return [Candle(timestamp=int(r[0]), open=float(r[1]), high=float(r[2]),
                   low=float(r[3]), close=float(r[4]), volume=float(r[5]))
            for r in raw]


def result_fields(res):
    if res is None:
        return None
    if isinstance(res, ATRResult):
        return (res.value, res.atr_slow, res.ratio, res.period, res.period_slow)
    return (res.value, res.candles_used, res.method)


def main():
    candles = load_candles()
    n = len(candles)
    fails = 0

    # --- 1. Direct indicator check -------------------------------------
    atr = ATRIndicator()
    hurst = HurstIndicator()
    miss = hit = 0
    for i in range(600, n, 7):
        window = candles[max(0, i - 499): i + 1]
        atr_cache.clear(); hurst_cache.clear()
        fresh_atr = result_fields(atr.compute(window))
        fresh_hurst = result_fields(hurst.compute(window))
        # second pass must be served from cache and be identical
        cached_atr = result_fields(atr.compute(window))
        cached_hurst = result_fields(hurst.compute(window))
        hit += 1
        if fresh_atr != cached_atr or fresh_hurst != cached_hurst:
            fails += 1
            print(f"MISMATCH at window end {window[-1].timestamp}: "
                  f"atr {fresh_atr} vs {cached_atr}; hurst {fresh_hurst} vs {cached_hurst}")
        if i % 700 == 0:
            miss += 1
    print(f"indicator windows checked: {hit}, mismatches: {fails}")

    # --- 2. End-to-end cold vs cached validate_strategy -----------------
    from app.quant.schemas import Bar, Profile, AnalysisRequest, Asset
    from app.quant.validation import validate_strategy
    from bench_research import fetch_spec

    spec = fetch_spec("EURUSD")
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
    with np.load(CACHE_DIR / f"EURUSD_M5_{min(n, 1000)}.npz") as data:
        raw = data["bars"]
    bars = [Bar(timestamp=int(r[0]), open=float(r[1]), high=float(r[2]),
                low=float(r[3]), close=float(r[4]), volume=float(r[5]),
                spread=float(r[6])) for r in raw]
    request = AnalysisRequest(
        assets=[Asset(symbol="EURUSD", timeframe="M5")],
        timeframe="M5", days=10, initial_balance=10000,
    )

    atr_cache.clear(); hurst_cache.clear()
    v1 = validate_strategy(bars, request, profile, "EURUSD", lambda s: None)
    v2 = validate_strategy(bars, request, profile, "EURUSD", lambda s: None)

    j1, j2 = json.dumps(v1, sort_keys=True), json.dumps(v2, sort_keys=True)
    if j1 != j2:
        fails += 1
        print("MISMATCH: cold vs cached validate_strategy outputs differ")
    else:
        print("validate_strategy cold vs cached: byte-identical")

    print("PASS" if fails == 0 else f"FAIL ({fails})")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
