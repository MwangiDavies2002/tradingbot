"""Regression tests for Experiment 005 exit architecture validation."""
from datetime import date, timedelta

import numpy as np
import pytest

from app.quant.lab import exp005_exit as E
from app.quant.lab.simulation import prepare_frame


def _frame(bars):
    records = [(1704067200 + i * 60, o, h, low, c, 1)
               for i, (o, h, low, c) in enumerate(bars)]
    df, _ = prepare_frame(records, "UTC")
    return df


def _entry(df, stop=10.0, eod_i=None):
    return {
        "entry_i": 0, "eod_i": len(df) - 1 if eod_i is None else eod_i,
        "entry_px": float(df["open"].iloc[0]), "stop_dist": stop, "side": "short",
        "date": df["date"].iloc[0], "trigger_ts": str(df["ts"].iloc[0]),
        "entry_ts": str(df["ts"].iloc[0]), "signal_utc_minute": 0,
    }


def test_short_200pip_target_is_below_entry():
    df = _frame([(100, 105, 95, 98), (100, 102, 79, 90), (90, 91, 89, 90)])
    result = E.simulate_exit(df, _entry(df), E.VARIANT_BY_KEY["A_200pip_TP"])
    assert result["exit_kind"] == "target"
    assert result["exit_px"] == pytest.approx(80.0)
    assert result["target_px"] == pytest.approx(80.0)


def test_same_m1_candle_stop_target_is_conservative():
    df = _frame([(100, 111, 79, 90), (90, 91, 89, 90)])
    result = E.simulate_exit(df, _entry(df), E.VARIANT_BY_KEY["A_200pip_TP"])
    assert result["exit_kind"] == "stop"
    assert result["exit_px"] == pytest.approx(110.0)
    assert result["intrabar_ambiguous"] is True


def test_earlier_target_wins_over_later_stop():
    df = _frame([(100, 105, 79, 90), (90, 111, 89, 100)])
    result = E.simulate_exit(df, _entry(df), E.VARIANT_BY_KEY["A_200pip_TP"])
    assert result["exit_kind"] == "target"
    assert result["exit_i"] == 0


def test_r_target_uses_frozen_atr_stop_distance():
    df = _frame([(100, 102, 79, 90), (90, 91, 89, 90)])
    result = E.simulate_exit(df, _entry(df, stop=10), E.VARIANT_BY_KEY["C_2R_TP"])
    assert result["exit_kind"] == "target"
    assert result["exit_px"] == pytest.approx(80.0)


def test_trailing_activation_is_next_bar_and_ratchets():
    # Bar 0 activates a 1R trail at 90. Bar 1 improves the favourable excursion,
    # ratcheting the next bar's trail to 89; bar 2 then hits that trail.
    df = _frame([(100, 101, 85, 95), (85, 86, 84, 85), (84, 90, 83, 84)])
    result = E.simulate_exit(df, _entry(df), E.VARIANT_BY_KEY["D_trail_after1R_0.5R"])
    assert result["exit_kind"] == "trail_stop"
    assert result["exit_i"] == 2
    assert result["exit_px"] == pytest.approx(89.0)
    assert result["trail_activated"] is True


def test_time_exit_and_stop_protection():
    bars = [(100, 101, 99, 100)] * 40
    df = _frame(bars)
    result = E.simulate_exit(df, _entry(df), E.VARIANT_BY_KEY["E_30m"])
    assert result["exit_kind"] == "time"
    assert result["exit_i"] == 29
    bars[10] = (100, 111, 99, 100)
    df = _frame(bars)
    result = E.simulate_exit(df, _entry(df), E.VARIANT_BY_KEY["E_30m"])
    assert result["exit_kind"] == "stop"
    assert result["exit_i"] == 10


def test_usd_conversion_and_fixed_risk_reconcile():
    df = _frame([(100, 105, 79, 90), (90, 91, 89, 90)])
    entry = _entry(df)
    rows = E.make_trade_rows(df, [entry], E.VARIANT_BY_KEY["A_200pip_TP"])
    row = rows[0]
    assert row["side"] == "short"
    assert row["pip_movement"] == pytest.approx(200.0)
    assert row["gross_usd_per_lot"] == pytest.approx(2000.0)
    assert row["net_usd_per_lot_snapshot"] == pytest.approx(1961.0)
    fixed = E.metrics_for_rows(rows, risk_usd=50.0)
    assert fixed["net_usd"] == pytest.approx(98.05)
    assert fixed["expectancy_R"] == pytest.approx(row["net_R_snapshot"])


def test_non_short_entry_is_refused():
    df = _frame([(100, 101, 99, 100)])
    entry = _entry(df)
    entry["side"] = "long"
    with pytest.raises(ValueError, match="Short B"):
        E.simulate_exit(df, entry, E.VARIANT_BY_KEY["B_EOD_only"])


def test_chronological_split_and_bootstrap_are_deterministic():
    entries = [{"date": date(2024, 1, 1) + timedelta(days=i)} for i in range(20)]
    assignments = E.cohort_assignments(entries, {"embargo_days": 0, "split_fractions": [0.5, 0.25]})
    assert list(assignments.values()).count("dev") == 10
    assert list(assignments.values()).count("val") == 5
    assert list(assignments.values()).count("oos") == 5
    values = np.linspace(-1, 2, 30)
    assert E._bootstrap_mean(values, n_boot=100) == E._bootstrap_mean(values, n_boot=100)


def test_path_metrics_use_short_favourable_direction():
    df = _frame([(100, 105, 80, 90), (90, 111, 85, 100)])
    path = E.path_metrics(df, _entry(df))
    assert path["mfe_pips"] == pytest.approx(200.0)
    assert path["mae_pips"] == pytest.approx(110.0)
    assert path["reached_200pips"] is True
    assert path["tp_sl_ambiguous_200"] is False


def test_path_metrics_respect_nonzero_entry_bar_offset():
    df = _frame([(100, 101, 99, 100), (100, 105, 79, 90), (90, 111, 85, 100)])
    entry = _entry(df)
    entry.update({"entry_i": 1, "eod_i": 2, "entry_px": 100.0,
                  "entry_ts": str(df["ts"].iloc[1])})
    path = E.path_metrics(df, entry)
    assert path["reached_200pips"] is True
    assert path["tp200_before_sl_conservative"] is True
    assert path["minutes_to_200pips"] == pytest.approx(0.0)
    assert path["stop_reached_in_path"] is True
