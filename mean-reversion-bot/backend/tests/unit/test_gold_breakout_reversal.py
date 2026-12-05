import pandas as pd
import pytest

from app.quant import gold_breakout_reversal as study
from app.quant.level_limit_gold import Level


def make_bars(highs, lows, start="2026-01-02 00:00"):
    timestamps = pd.date_range(start, periods=len(highs), freq="min", tz="UTC")
    closes = [(high + low) / 2 for high, low in zip(highs, lows)]
    return pd.DataFrame({
        "timestamp": timestamps,
        "open": closes,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": [1.0] * len(highs),
    })


def fixed_level(monkeypatch, level):
    monkeypatch.setattr(study, "prior_period_levels", lambda *_: [level])
    monkeypatch.setattr(study, "prior_session_levels", lambda *_: [])


def test_counts_reversal_from_breakout_extreme_within_one_day(monkeypatch):
    level = Level("prior_day_high", "sell", 2000, pd.Timestamp("2026-01-02", tz="UTC"))
    fixed_level(monkeypatch, level)
    bars = make_bars([2000, 2040, 2040], [1995, 2035, 1940])

    result = study.run_study(bars)

    event = result["events"][0]
    assert event["initial_extension_pips"] == pytest.approx(400)
    assert event["reversal_target"] == pytest.approx(1940)
    assert event["outcome"] == "reversal_hit"
    assert result["summary"]["conservative_hit_rate"] == 1


def test_excludes_breakout_initially_beyond_500_pips(monkeypatch):
    fixed_level(monkeypatch, Level(
        "prior_day_high", "sell", 2000, pd.Timestamp("2026-01-02", tz="UTC")))
    result = study.run_study(make_bars([2000, 2051], [1995, 2040]))

    assert result["events"][0]["qualifies"] is False
    assert result["events"][0]["outcome"] == "breakout_over_500_initial"
    assert result["summary"]["qualifying_breakouts"] == 0


def test_marks_same_minute_barrier_order_as_ambiguous(monkeypatch):
    fixed_level(monkeypatch, Level(
        "prior_day_high", "sell", 2000, pd.Timestamp("2026-01-02", tz="UTC")))
    result = study.run_study(make_bars([2000, 2040], [1995, 1940]))

    assert result["events"][0]["outcome"] == "ambiguous_same_m1_bar"
    assert result["summary"]["reversal_hits"] == 0


def test_low_breakout_uses_symmetric_long_reversal(monkeypatch):
    fixed_level(monkeypatch, Level(
        "prior_day_low", "buy", 2000, pd.Timestamp("2026-01-02", tz="UTC")))
    result = study.run_study(make_bars([2005, 2005, 2060], [2000, 1960, 2050]))

    event = result["events"][0]
    assert event["side"] == "long"
    assert event["reversal_target"] == pytest.approx(2060)
    assert event["outcome"] == "reversal_hit"


def test_right_censors_events_without_a_full_horizon(monkeypatch):
    fixed_level(monkeypatch, Level(
        "prior_day_high", "sell", 2000, pd.Timestamp("2026-01-02", tz="UTC")))
    result = study.run_study(make_bars([2000, 2040], [1995, 2035]))

    assert result["events"][0]["outcome"] == "right_censored_end_of_data"
    assert result["summary"]["right_censored"] == 1
    assert result["summary"]["conservative_hit_rate"] is None


def test_rejects_unsorted_or_incoherent_bars(monkeypatch):
    fixed_level(monkeypatch, Level(
        "prior_day_high", "sell", 2000, pd.Timestamp("2026-01-02", tz="UTC")))
    bars = make_bars([2000, 2040], [1995, 2035])
    with pytest.raises(ValueError, match="strictly increasing"):
        study.run_study(bars.iloc[::-1].reset_index(drop=True))
    bars.loc[1, "low"] = bars.loc[1, "high"] + 1
    with pytest.raises(ValueError, match="incoherent"):
        study.run_study(bars)
