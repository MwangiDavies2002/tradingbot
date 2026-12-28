from types import SimpleNamespace

import pytest

from app.data.validation import candle_gap_report


def _bars(*timestamps):
    return [SimpleNamespace(timestamp=timestamp) for timestamp in timestamps]


def test_candle_gap_report_distinguishes_regular_and_missing_bars():
    regular = candle_gap_report(_bars(0, 60, 120), 60)
    assert regular == {"candles": 3, "gaps": 0, "missing_bars": 0, "gap_ranges": []}

    gapped = candle_gap_report(_bars(0, 60, 180), 60)
    assert gapped["gaps"] == 1
    assert gapped["missing_bars"] == 1
    assert gapped["gap_ranges"][0]["after"] == 60
    assert gapped["gap_ranges"][0]["before"] == 180
    assert gapped["gap_ranges"][0]["aligned"] is True


def test_candle_gap_report_marks_irregular_intervals_without_inventing_bars():
    report = candle_gap_report(_bars(0, 90), 60)
    assert report["gaps"] == 1
    assert report["missing_bars"] == 0
    assert report["gap_ranges"][0]["aligned"] is False


def test_candle_gap_report_handles_empty_input_and_invalid_order():
    assert candle_gap_report([], 60)["candles"] == 0
    with pytest.raises(ValueError, match="strictly increasing"):
        candle_gap_report(_bars(60, 60), 60)
    with pytest.raises(ValueError, match="positive"):
        candle_gap_report(_bars(0), 0)
