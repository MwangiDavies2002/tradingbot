import pytest
import pandas as pd
import numpy as np
from datetime import datetime
from app.cross_asset_macro.events.surprise_calculator import SurpriseCalculator
from app.cross_asset_macro.events.event_classifier import EventClassifier
from app.cross_asset_macro.analytics.event_study import EventStudy

def test_surprise_calculation():
    calc = SurpriseCalculator()
    raw = calc.calculate_raw_surprise(1.5, 1.2)
    assert raw == pytest.approx(0.3)
    
    std_surprise = calc.calculate_standardized_surprise(1.5, 1.2, [0.1, 0.2, 0.3, 0.4])
    assert std_surprise > 0

def test_event_classification():
    classifier = EventClassifier()
    # CPI Higher than forecast is positive surprise for the economy (typically)
    assert classifier.classify_surprise("US CPI", 0.5, 0.3) == "positive"
    # Unemployment Higher than forecast is negative
    assert classifier.classify_surprise("Unemployment Rate", 4.0, 3.8) == "negative"

def test_event_study_returns():
    study = EventStudy(windows=[5, 60])
    event_ts = pd.Timestamp("2023-01-01 12:00:00")

    # Synthetic price data: Opening times
    # 11:59 candle is pre-event. 12:00 candle is post-event.
    times = pd.date_range("2023-01-01 11:00:00", periods=200, freq="1min")
    prices = [100.0] * 60 + [101.0] * 140 # Price jumps 1% at 12:00:00
    df = pd.DataFrame({"close": prices, "high": prices, "low": prices}, index=times)

    results = study.calculate_returns(event_ts, df)
    assert results["ref_price"] == 100.0
    assert results["return_5m"] == pytest.approx(0.01)

def test_excursion_direction():
    study = EventStudy(windows=[60])
    event_ts = pd.Timestamp("2023-01-01 12:00:00")
    times = pd.date_range("2023-01-01 11:50:00", periods=20, freq="1min")
    
    # Prices: 100 pre-event, then dips to 98 (MAE for long, MFE for short), then stays 98
    prices = [100.0] * 10 + [98.0] * 10
    df = pd.DataFrame({"close": prices, "high": prices, "low": prices}, index=times)
    
    long_results = study.calculate_returns(event_ts, df, direction="long")
    assert long_results["mfe"] == pytest.approx(0.0)
    assert long_results["mae"] == pytest.approx(-0.02)
    
    short_results = study.calculate_returns(event_ts, df, direction="short")
    assert short_results["mfe"] == pytest.approx(0.02)
    assert short_results["mae"] == pytest.approx(0.0)

def test_event_on_boundary():
    study = EventStudy(windows=[1])
    # Event at 12:00:00.300
    # Times: 11:59:00, 12:00:00, 12:01:00, 12:02:00, 12:03:00
    event_ts = pd.Timestamp("2023-01-01 12:00:00.300")
    times = pd.date_range("2023-01-01 11:59:00", periods=5, freq="1min")
    prices = [100.0, 105.0, 110.0, 110.0, 110.0] 
    df = pd.DataFrame({"close": prices, "high": prices, "low": prices}, index=times)
    
    results = study.calculate_returns(event_ts, df)
    # pre_event_prices = df[df.index < 12:00:00.300]
    # This will include 11:59:00 AND 12:00:00.
    # So ref_price will be 105.0 (from 12:00:00 candle).
    assert results["ref_price"] == 105.0 
    # target_ts = 12:00:00.300 + 1m = 12:01:00.300
    # post_event_prices = df[12:00:00.300 : 12:01:00.300]
    # Includes 12:01:00 candle (close = 110.0).
    assert results["return_1m"] == pytest.approx((110.0/105.0) - 1)
