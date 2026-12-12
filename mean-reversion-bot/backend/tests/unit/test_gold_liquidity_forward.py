import numpy as np
import pandas as pd
import pytest

from app.quant import gold_liquidity_forward as forward
from app.quant import gold_liquidity_trading_v3 as study


def frame(count=10_050):
    ts = pd.date_range("2026-01-01", periods=count, freq="min", tz="UTC")
    return pd.DataFrame({"timestamp": ts, "open": 2000., "high": 2000.,
                         "low": 2000., "close": 2000., "volume": 1.})


def test_candidates_are_frozen_and_disable_pyramid_and_recovery():
    a, b = forward.candidate_config("A"), forward.candidate_config("B")
    assert a["mode"] == "trend_pullback" and b["mode"] == "switch_3"
    assert a["target_pips"] == [1000] and a["stop_pips"] == 500
    assert a["recovery_variants"] == [] and a["pyramid_enabled"] is False
    assert {forward.candidate_config(key)["mode"] for key in "ABCDEF"} == {
        "trend_pullback", "switch_3", "trend_breakout", "always_continuation",
        "always_reversal", "switch_5",
    }
    with pytest.raises(ValueError): forward.candidate_config("changed")


def test_forward_detector_calls_the_same_v3_event_builder(monkeypatch):
    source = frame()
    expected = [{"event_id": "same-event", "signal_time_ns": int(pd.Timestamp("2026-01-07T23:30:00Z").value),
                 "primary_level_type": "prior_day", "primary_level_price": 2000.0,
                 "breakout_direction": "up", "bar_index": 0, "cooldown_suppressed": False,
                 "flags": {"sweep_close_back_inside_3": False, "h1_trend": "up"}}]
    monkeypatch.setattr(study, "_build_events", lambda *_: (expected, {}))
    records = forward.detect(source, "A", now=pd.Timestamp("2026-01-07T23:31:02Z").timestamp())
    assert records[0]["event_id"] == expected[0]["event_id"]
    assert records[0]["deliverable"] is True
    assert records[0]["notification_mode"] == "disabled"


def test_forward_rejects_forming_or_gapped_m1_data():
    rows = frame().to_dict("records")
    with pytest.raises(ValueError, match="data gap"):
        forward.closed_m1_frame(rows[:5000] + rows[5001:], pd.Timestamp("2026-01-08").timestamp())
