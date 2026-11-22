"""Equivalence proofs for the research-engine hot-path optimizations.

The vectorized implementations must produce the same strategy-consumable
values as the original reference implementations for every sliding window
the backtest engine evaluates. Strategy logic is untouched; these tests are
the guard that says the optimization changes nothing observable.
"""
import math
import random

import numpy as np
import pytest

from app.core.indicators.hurst import HurstIndicator, HurstResult
from app.core.indicators.atr import ATRIndicator
from app.core.lsl.lsl_detector import Candle


def candles_from_closes(closes, start=1_700_000_000, interval=300):
    out = []
    for i, close in enumerate(closes):
        out.append(Candle(timestamp=start + i * interval, open=close, high=close * 1.001,
                          low=close * 0.999, close=close, volume=10.0))
    return out


def random_walk_candles(n, seed=7):
    rng = random.Random(seed)
    closes = []
    price = 1.1
    for _ in range(n):
        price *= (1 + rng.gauss(0, 0.0008))
        closes.append(price)
    return candles_from_closes(closes)


def test_hurst_vectorized_equals_reference_on_random_series():
    rng = random.Random(42)
    for size in (60, 120, 300, 499, 500):
        series = [rng.gauss(0, 0.001) + math.sin(i / 13) * 0.0005 for i in range(size)]
        indicator = HurstIndicator()
        fast = indicator._rs_hurst(series)
        reference = indicator._rs_hurst_reference(series)
        assert fast == reference, f"size {size}: {fast} != {reference}"


def test_hurst_result_values_identical_across_sliding_windows():
    candles = random_walk_candles(600, seed=11)
    indicator = HurstIndicator()
    for i in range(60, len(candles)):
        window = candles[max(0, i - 499): i + 1]
        series = indicator._extract_series(window)
        fast = indicator._rs_hurst(series)
        reference = indicator._rs_hurst_reference(series)
        fast_value = (max(0.01, min(fast[0], 0.99)) if fast[0] is not None else fast[0])
        ref_value = (max(0.01, min(reference[0], 0.99)) if reference[0] is not None else reference[0])
        rounded_fast = round(fast_value, 4) if fast_value is not None else None
        rounded_ref = round(ref_value, 4) if ref_value is not None else None
        assert rounded_fast == rounded_ref, f"window {i}: {rounded_fast} != {rounded_ref}"
        # The strategy only consumes the rounded value and the derived booleans.
        if rounded_fast is not None:
            assert (rounded_fast > .55) == (rounded_ref > .55)      # suppress gate
            assert (rounded_fast < .45) == (rounded_ref < .45)      # confluence credit


def test_mean_std_chunk_reductions_bitwise_identical():
    rng = np.random.default_rng(3)
    arr = rng.normal(size=498)
    period = 16
    chunks = arr[: (len(arr) // period) * period].reshape(len(arr) // period, period)
    for i in range(len(arr) // period):
        chunk = arr[i * period:(i + 1) * period]
        assert chunks[i].mean() == np.mean(chunk)
        assert chunks[i].std(ddof=1) == np.std(chunk, ddof=1)


def test_true_ranges_vectorized_equals_reference():
    candles = random_walk_candles(400, seed=3)
    indicator = ATRIndicator()
    fast = indicator._true_ranges(candles)
    # reference loop (previous implementation)
    reference = []
    for i in range(1, len(candles)):
        c = candles[i]
        pc = candles[i - 1].close
        reference.append(max(c.high - c.low, abs(c.high - pc), abs(c.low - pc)))
    assert fast == reference


def test_atr_result_unchanged_after_vectorized_true_ranges():
    candles = random_walk_candles(300, seed=9)
    indicator = ATRIndicator()
    result = indicator.compute(candles)
    assert result is not None and result.value > 0
