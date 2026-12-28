"""Regression tests for Experiment 007 partial-exit accounting."""
import pytest

from app.quant.lab import exp007_partial as X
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


def _rows(df, key):
    return X.make_trade_rows(df, [_entry(df)], X.VARIANT_BY_KEY[key])


def test_partial_leg_volume_cost_and_profit_reconcile():
    df = _frame([(100, 105, 79, 90), (90, 111, 95, 100)])
    row = _rows(df, "P_25_200")[0]
    assert row["partial_count"] == 1
    assert row["exit_kind"] == "stop"
    assert row["gross_usd_per_lot"] == pytest.approx(-250.0)
    assert row["cost_usd_per_lot_snapshot"] == pytest.approx(39.0)
    assert row["net_usd_per_lot_snapshot"] == pytest.approx(-289.0)
    assert row["volume_reconciled"] is True
    assert sum(leg["fraction"] for leg in row["legs"]) == pytest.approx(1.0)
    assert sum(leg["net_usd_per_lot"] for leg in row["legs"]) == pytest.approx(row["net_usd_per_lot_snapshot"])
    assert X.reconcile_rows([row])["reconciled"] is True


def test_same_candle_target_and_stop_is_stop_first_without_partial():
    df = _frame([(100, 111, 79, 90)])
    row = _rows(df, "P_25_200")[0]
    assert row["partial_count"] == 0
    assert row["exit_kind"] == "stop"
    assert row["exit_px"] == pytest.approx(110.0)
    assert row["intrabar_ambiguous"] is True
    assert row["net_usd_per_lot_snapshot"] == pytest.approx(-1039.0)


def test_multiple_targets_are_executed_chronologically_on_no_stop_bar():
    df = _frame([(100, 105, 59, 90), (90, 111, 95, 100)])
    row = _rows(df, "P_25_200_25_400")[0]
    assert row["partial_count"] == 2
    assert [leg["target_pips"] for leg in row["legs"][:-1]] == [200, 400]
    assert row["multi_target_same_bar"] is True
    assert row["gross_usd_per_lot"] == pytest.approx(1000.0)
    assert row["net_usd_per_lot_snapshot"] == pytest.approx(961.0)
    assert row["volume_reconciled"] is True


def test_break_even_is_effective_next_bar_and_preserves_partial_profit():
    df = _frame([(100, 105, 79, 90), (90, 99, 95, 96), (96, 101, 94, 100)])
    row = _rows(df, "BE_25_200")[0]
    assert row["partial_count"] == 1
    assert row["break_even_armed"] is True
    assert row["exit_kind"] == "break_even_stop"
    assert row["exit_px"] == pytest.approx(100.0)
    assert row["exit_ts"] == str(df["ts"].iloc[2])
    assert row["gross_usd_per_lot"] == pytest.approx(500.0)
    assert row["net_usd_per_lot_snapshot"] == pytest.approx(461.0)
    assert row["volume_reconciled"] is True


def test_break_even_stop_wins_against_later_second_target():
    df = _frame([(100, 105, 79, 90), (90, 101, 59, 70)])
    row = _rows(df, "BE_25_200_25_400")[0]
    assert row["partial_count"] == 1
    assert row["exit_kind"] == "break_even_stop"
    assert row["exit_px"] == pytest.approx(100.0)
    assert row["intrabar_ambiguous"] is True
    assert row["volume_reconciled"] is True


def test_fixed_risk_sizing_and_cost_multiplier_reconcile():
    df = _frame([(100, 105, 79, 90), (90, 111, 95, 100)])
    row = _rows(df, "P_25_200")[0]
    fixed = X.metrics_for_rows([row], risk_usd=50.0)
    assert fixed["net_usd"] == pytest.approx(-14.45)
    assert fixed["expectancy_R"] == pytest.approx(row["net_R_snapshot"])
    reconciliation = X.reconcile_rows([row], risk_usd=50.0)
    assert reconciliation["initial_volume_oz_total"] == pytest.approx(5.0)
    assert reconciliation["exit_volume_oz_total"] == pytest.approx(5.0)
    assert reconciliation["reconciled"] is True
    stressed = X.metrics_for_rows([row], cost_multiplier=2.0)
    assert stressed["net_usd"] == pytest.approx(-328.0)
    assert X.reconcile_rows([row], cost_multiplier=2.0)["reconciled"] is True


def test_every_variant_reconciles_position_volume_on_synthetic_path():
    df = _frame([(100, 105, 59, 90), (90, 99, 95, 96), (96, 101, 94, 100)])
    for variant in X.PARTIAL_VARIANTS:
        row = X.make_trade_rows(df, [_entry(df)], variant)[0]
        assert row["volume_reconciled"] is True, variant["key"]
        assert sum(leg["fraction"] for leg in row["legs"]) == pytest.approx(1.0), variant["key"]
        assert X.reconcile_rows([row])["reconciled"] is True, variant["key"]


def test_non_short_entry_is_refused():
    df = _frame([(100, 101, 99, 100)])
    entry = _entry(df)
    entry["side"] = "long"
    with pytest.raises(ValueError, match="Short B"):
        X.make_trade_rows(df, [entry], X.VARIANT_BY_KEY["P_25_200"])
