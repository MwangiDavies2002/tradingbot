"""Regression tests for the separate Experiment 006 fixed-TP ladder."""
from datetime import date, timedelta

import pytest

from app.quant.lab import exp006_tp_ladder as L
from app.quant.lab.simulation import prepare_frame


def _frame(bars):
    records = [(1704067200 + i * 60, o, h, low, c, 1)
               for i, (o, h, low, c) in enumerate(bars)]
    df, _ = prepare_frame(records, "UTC")
    return df


def _entry(df, stop=10.0):
    return {
        "entry_i": 0, "eod_i": len(df) - 1, "entry_px": float(df["open"].iloc[0]),
        "stop_dist": stop, "side": "short", "date": df["date"].iloc[0],
        "trigger_ts": str(df["ts"].iloc[0]), "entry_ts": str(df["ts"].iloc[0]),
        "signal_utc_minute": 0,
    }


def test_ladder_targets_are_independent_and_keep_the_same_entry():
    df = _frame([(100, 105, 79, 90), (100, 102, 79, 90), (90, 91, 89, 90)])
    entry = _entry(df)
    rows_200 = L.make_ladder_trade_rows(df, [entry], L.VARIANT_BY_KEY["TP_200pip"])
    rows_900 = L.make_ladder_trade_rows(df, [entry], L.VARIANT_BY_KEY["TP_900pip"])
    assert rows_200[0]["exit_kind"] == "target"
    assert rows_200[0]["exit_px"] == pytest.approx(80.0)
    assert rows_900[0]["exit_kind"] == "eod"
    assert rows_900[0]["exit_px"] == pytest.approx(90.0)
    assert rows_200[0]["entry_ts"] == rows_900[0]["entry_ts"]
    assert rows_200[0]["stop_dist"] == rows_900[0]["stop_dist"]


def test_same_candle_target_and_stop_is_stop_first_and_flagged():
    df = _frame([(100, 111, 79, 90), (90, 91, 89, 90)])
    entry = _entry(df)
    row = L.make_ladder_trade_rows(df, [entry], L.VARIANT_BY_KEY["TP_200pip"])[0]
    assert row["exit_kind"] == "stop"
    assert row["exit_px"] == pytest.approx(110.0)
    assert row["intrabar_ambiguous"] is True
    assert row["ladder_target_reached_path"] is True
    assert row["ladder_target_before_sl"] is False
    assert row["ladder_stopped_before_target"] is True


def test_target_before_later_stop_is_recorded_as_tp_hit():
    df = _frame([(100, 105, 79, 90), (90, 111, 89, 100)])
    row = L.make_ladder_trade_rows(df, [_entry(df)], L.VARIANT_BY_KEY["TP_200pip"])[0]
    assert row["exit_kind"] == "target"
    assert row["tp_hit"] is True
    assert row["ladder_target_before_sl"] is True
    assert row["ladder_target_reached_path"] is True


def test_summary_includes_median_holding_and_all_removal_slices():
    df = _frame([(100, 105, 79, 90), (90, 91, 89, 90)])
    rows = L.make_ladder_trade_rows(df, [_entry(df)], L.VARIANT_BY_KEY["TP_200pip"])
    summary = L.summary_for_variant(L.VARIANT_BY_KEY["TP_200pip"], rows)
    assert summary["median_holding_minutes"] == pytest.approx(rows[0]["holding_minutes"])
    for name in ("top_1", "top_5", "top_10", "top_20", "top_10pct_winners"):
        assert f"net_after_{name}_removed_usd" in summary
        assert name in summary["concentration"]["removals"]


def test_fixed_dollar_risk_scenarios_use_actual_usd():
    df = _frame([(100, 105, 79, 90), (90, 91, 89, 90)])
    rows = L.make_ladder_trade_rows(df, [_entry(df)], L.VARIANT_BY_KEY["TP_200pip"])
    accounting = L.usd_accounting({"TP_200pip": rows})
    fixed = accounting["variants"]["TP_200pip"]["fixed_dollar_risk"]["50"]
    assert fixed["net_usd"] == pytest.approx(98.05)
    assert fixed["expectancy_R"] == pytest.approx(rows[0]["net_R_snapshot"])
    assert fixed["median_holding_minutes"] == pytest.approx(rows[0]["holding_minutes"])


def test_holm_adjustment_is_monotone_and_corrected():
    blocks = {
        "a": {"p_value": 0.01}, "b": {"p_value": 0.02}, "c": {"p_value": 0.04},
    }
    adjusted = L._holm_adjust(blocks)
    assert adjusted == {"a": pytest.approx(0.03), "b": pytest.approx(0.04), "c": pytest.approx(0.04)}
    assert list(adjusted.values()) == sorted(adjusted.values())


def test_target_path_metrics_reject_non_short_entries():
    df = _frame([(100, 101, 99, 100)])
    entry = _entry(df)
    entry["side"] = "long"
    with pytest.raises(ValueError, match="Short B"):
        L.target_path_metrics(df, entry, 200)


def test_cohort_helper_preserves_chronological_fractions():
    entries = [{"date": date(2024, 1, 1) + timedelta(days=i)} for i in range(20)]
    assignments = L.E.cohort_assignments(entries, {"embargo_days": 0, "split_fractions": [0.5, 0.25]})
    assert list(assignments.values()).count("dev") == 10
    assert list(assignments.values()).count("val") == 5
    assert list(assignments.values()).count("oos") == 5
