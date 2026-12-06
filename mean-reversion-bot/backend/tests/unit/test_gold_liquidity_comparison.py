import numpy as np
import pandas as pd

from app.quant import gold_liquidity_comparison as study


def test_swing_levels_only_publish_after_right_side_confirmation():
    buckets = pd.date_range("2026-01-01", periods=20, freq="15min", tz="UTC")
    highs = np.full(20, 10.0)
    lows = np.full(20, 8.0)
    highs[6] = 20.0
    highs[12] = 20.05
    m15 = pd.DataFrame({
        "high": highs,
        "low": lows,
        "available_at": buckets + pd.Timedelta("15 minutes"),
    })

    swings, equal_levels = study._make_swing_levels(
        m15, left=2, right=2, equal_tolerance=0.1,
    )

    first_swing = next(level for level in swings if level["price"] == 20.0)
    equal_level = equal_levels[0]
    assert first_swing["available_at"] == m15["available_at"].iloc[8].isoformat()
    assert equal_level["price"] == 20.025
    assert equal_level["available_at"] == m15["available_at"].iloc[14].isoformat()
    assert equal_level["touches"] == 2


def test_empty_categories_still_produce_all_six_structured_results(monkeypatch):
    timestamps = pd.date_range("2026-01-01", periods=2880, freq="min", tz="UTC")
    bars = pd.DataFrame({
        "timestamp": timestamps,
        "open": 2000.0,
        "high": 2000.1,
        "low": 1999.9,
        "close": 2000.0,
        "volume": 1.0,
    })
    monkeypatch.setattr(study, "_all_levels", lambda *_: ([], []))

    result = study.run_comparison(bars, config={"bootstrap_replicates": 100})

    assert list(result["categories"]) == [category["key"] for category in study.CATEGORIES]
    assert all(row["qualifying_breakouts"] == 0 for row in result["categories"].values())
    assert len(result["charts"]["category_probabilities"]) == 6
    assert len(result["charts"]["horizon_probabilities"]) == 4


def test_wilson_interval_for_zero_successes_is_bounded():
    interval = study._wilson(0, 100)

    assert interval is not None
    assert interval[0] < 1e-12
    assert 0 < interval[1] < 0.05
