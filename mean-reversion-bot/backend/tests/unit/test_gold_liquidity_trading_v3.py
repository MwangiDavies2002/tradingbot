import asyncio
import gzip
import json

import numpy as np
import pandas as pd
import pytest

from app.api.routes import research_lab as research_routes
from app.quant import gold_liquidity_trading_v3 as study
from app.quant.lab import families, service


def _m1_frame(count: int, start: str = "2026-01-01T00:00:00Z") -> pd.DataFrame:
    timestamps = pd.date_range(start, periods=count, freq="min", tz="UTC")
    return pd.DataFrame({
        "timestamp": timestamps,
        "open": np.full(count, 2000.0),
        "high": np.full(count, 2000.0),
        "low": np.full(count, 2000.0),
        "close": np.full(count, 2000.0),
        "volume": np.ones(count),
    })


def _search(highs: list[float], lows: list[float]):
    return study._M1Search(np.asarray(highs, dtype=float), np.asarray(lows, dtype=float))


def _times(count: int) -> np.ndarray:
    return pd.date_range("2026-01-01", periods=count, freq="min", tz="UTC").asi8


def test_bar_aggregation_omits_incomplete_final_m15_bar():
    m1, m5, m15 = study._prepare_bars(_m1_frame(32))

    assert len(m1) == 32
    assert len(m5) == 6
    assert len(m15) == 2
    assert m15["end"].iloc[-1] == pd.Timestamp("2026-01-01T00:30:00Z")


def test_equal_level_is_published_at_second_completed_touch():
    timestamps = pd.date_range("2026-01-01", periods=4, freq="15min", tz="UTC")
    m15 = pd.DataFrame({
        "timestamp": timestamps,
        "end": timestamps + pd.Timedelta(minutes=15),
        "high": [10.0, 10.04, 10.02, 11.0],
        "low": [8.0, 8.5, 9.0, 9.5],
    })

    levels = study._make_equal_touch_levels(m15, tolerance=0.05)

    assert len(levels) == 1
    assert levels[0]["price"] == 10.02
    assert levels[0]["touches"] == 2
    assert levels[0]["available_at"] == m15["end"].iloc[1].isoformat()


def test_no_breakout_levels_can_be_indexed_without_breakout_indices():
    m1, m5, m15 = study._prepare_bars(_m1_frame(10000))

    events, context = study._build_events(m1, m5, m15, study._default_config(None))

    assert events == []
    assert context["counts"]["all_qualifying_level_events_before_dedup"] == 0


def test_v3_family_defaults_validate_and_registration_timestamp_is_not_fingerprinted():
    config = service.normalize_config({"family": "gold_liquidity_trading_v3"})
    dataset = {"symbol": "XAUUSD"}

    assert families.get_family("gold_liquidity_trading_v3")["default_config"]["pyramid_start_pips"] == 500
    assert service.validate_config(config, dataset, 60)["ready"]
    assert not service.validate_config(config | {"pyramid_interval_pips": 200}, dataset, 60)["ready"]
    assert service.fingerprintable_view(config | {"preregistration_locked_at": "one"}) == \
        service.fingerprintable_view(config | {"preregistration_locked_at": "two"})


def test_holdout_candidate_uses_development_ranking_not_holdout_performance():
    development_winner = {"scenario_id": "selected-in-development", "out_of_sample_expectancy": -0.5}
    holdout_winner = {"scenario_id": "best-by-holdout-only", "out_of_sample_expectancy": 3.0}

    assert study._holdout_candidate([development_winner, holdout_winner]) is development_winner
    assert study._holdout_candidate([]) is None


def test_same_m1_bar_stop_and_target_is_scored_stop_first():
    config = study._default_config({"stop_pips": 500, "pip_size_usd": 0.1})
    times = _times(3)
    opens = np.asarray([2000.0, 2000.0, 2000.0])
    closes = opens.copy()
    highs = np.asarray([2000.0, 2051.0, 2000.0])
    lows = np.asarray([2000.0, 1949.0, 2000.0])

    trade = study._simulate_position(
        1, 2000.0, 0, 500, times, opens, closes,
        study._M1Search(highs, lows), config,
    )

    assert trade["exit_reason"] == "stop"
    assert trade["r"] == -1.0
    assert trade["ambiguous_stop_first"] is True


def test_recovery_variants_place_orders_on_the_preregistered_sides():
    config = study._default_config(None)
    times = _times(4)

    a_opens = np.asarray([2000.0, 1850.0, 1900.0, 1900.0])
    a_highs = np.asarray([2000.0, 1900.0, 1901.0, 1900.0])
    a_lows = np.asarray([1950.0, 1849.0, 1899.0, 1900.0])
    a_legs, a_orders = study._recovery_chain(
        {"filled": True, "exit_reason": "stop", "exit_price": 1950.0, "exit_index": 0},
        1, "A", 500, 1, times, a_opens, a_opens,
        study._M1Search(a_highs, a_lows), config,
    )

    b_opens = np.asarray([2000.0, 2050.0, 2000.0, 2000.0])
    b_highs = np.asarray([2000.0, 2051.0, 2050.0, 2000.0])
    b_lows = np.asarray([1950.0, 2049.0, 1999.0, 2000.0])
    b_legs, b_orders = study._recovery_chain(
        {"filled": True, "exit_reason": "stop", "exit_price": 1950.0, "exit_index": 0},
        1, "B", 500, 1, times, b_opens, b_opens,
        study._M1Search(b_highs, b_lows), config,
    )

    assert a_orders[0]["limit_price"] == 1850.0
    assert a_legs[0]["direction"] == 1
    assert b_orders[0]["limit_price"] == 2050.0
    assert b_legs[0]["direction"] == -1


def test_pyramiding_adds_at_500_then_each_100_pips_before_primary_exit():
    frame = _m1_frame(5)
    frame.loc[:, "open"] = [2000.0, 2050.0, 2060.0, 2070.0, 2080.0]
    frame.loc[:, "high"] = [2000.0, 2050.0, 2060.0, 2070.0, 2100.0]
    frame.loc[:, "low"] = [2000.0, 2049.0, 2059.0, 2069.0, 2079.0]
    frame.loc[:, "close"] = [2000.0, 2050.0, 2060.0, 2070.0, 2080.0]
    times = pd.to_datetime(frame["timestamp"], utc=True).astype("int64").to_numpy()
    search = study._M1Search(frame["high"].to_numpy(), frame["low"].to_numpy())
    primary = {"filled": True, "entry_price": 2000.0, "entry_index": 0, "exit_index": 4}

    legs = study._pyramid_legs(
        primary, 1, 500, frame, times, search, study._default_config(None),
    )

    assert [leg["trigger_price"] for leg in legs] == [2050.0, 2060.0, 2070.0]


def test_study_emits_structured_results_and_streams_signals_and_trade_legs(monkeypatch):
    m1, m5, m15 = study._prepare_bars(_m1_frame(10000))
    signal_time = m15["end"].iloc[10]
    flags = {
        "sweep_close_back_inside_3": False,
        "sweep_close_back_inside_5": False,
        "sweep_3_confirmation_time": None,
        "sweep_3_confirmation_index": None,
        "sweep_5_confirmation_time": None,
        "sweep_5_confirmation_index": None,
        "structure_shift": False,
        "structure_shift_time": None,
        "wick_ratio": 0.0,
        "wick_ratio_bin": "low",
        "displacement_bin": "0-100",
        "atr_usd": 1.0,
        "atr_regime": "mid",
        "h1_trend": "up",
        "m15_trend": "up",
        "trend_alignment": "with_trend",
        "breakout_direction": "up",
        "session": "London",
        "relative_tick_volume": 1.0,
        "relative_tick_volume_bin": "normal",
        "prior_day_position": "middle",
        "prior_week_position": "middle",
        "prior_month_position": "middle",
    }
    event = {
        "event_id": "test-event",
        "bar_index": 10,
        "signal_time": signal_time.isoformat(),
        "signal_time_ns": int(signal_time.value),
        "breakout_direction": "up",
        "primary_level_type": "prior_day",
        "primary_level_label": "Previous day high/low",
        "primary_level_name": "prior_day_high",
        "primary_level_price": 2000.0,
        "level_types_broken": ["prior_day"],
        "level_names_broken": ["prior_day_high"],
        "all_broken_levels": [],
        "direction_conflict": False,
        "direction_conflict_rule": "priority level",
        "level_events_before_dedup": 1,
        "initial_displacement_pips": 10.0,
        "cooldown_suppressed": False,
        "flags": flags,
    }
    context = {
        "m1": m1,
        "m5": m5,
        "m15": m15,
        "m15_ends_ns": pd.to_datetime(m15["end"], utc=True).astype("int64").to_numpy(),
        "counts": {
            "all_qualifying_level_events_before_dedup": 1,
            "cooldown_suppressed_events": 0,
        },
    }
    monkeypatch.setattr(study, "_build_events", lambda *_: ([event], context))
    signals = []
    trade_legs = []

    result = study.run_study(
        _m1_frame(10000),
        config={
            "target_pips": [500],
            "recovery_variants": [],
            "recovery_targets_pips": [500],
            "recovery_depths": [0],
            "pyramid_enabled": False,
            "bootstrap_replicates": 100,
            "bootstrap_block_weeks": 1,
            "development_fraction": 0.7,
            "preregistration_locked_at": "2026-01-01T00:00:00+00:00",
        },
        signal_writer=signals.append,
        trade_writer=trade_legs.append,
    )

    assert result["meta"]["gross_only"] is True
    assert result["counts"]["deduplicated_event_count"] == 1
    assert len(result["by_level_type"]) == 6 * len(study.MODE_SPECS)
    assert signals[0]["event_id"] == "test-event"
    assert trade_legs
    assert trade_legs[0]["flags"]["trend_alignment"] == "with_trend"
    report = study.build_report(result)
    assert "> **GROSS RESULTS ONLY: SPREAD, SLIPPAGE AND COMMISSION ARE IGNORED.**" in report
    assert "## Flag analysis and quarter stability" in report


def test_persisted_signal_endpoint_pages_and_checks_integrity(tmp_path, monkeypatch):
    run_dir = tmp_path / "run-v3"
    run_dir.mkdir()
    path = run_dir / "signals.jsonl.gz"
    records = [{"event_id": "a"}, {"event_id": "b"}]
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record) + "\n")
    (run_dir / "status.json").write_text(json.dumps({
        "signals_records_n": 2,
        "signals_sha256": research_routes.SVC._sha256_file(path),
    }), encoding="utf-8")
    monkeypatch.setattr(research_routes.SVC, "run_dir", lambda _: run_dir)

    response = asyncio.run(research_routes.get_run_signals("run-v3", offset=1, limit=1))

    assert response["total"] == 2
    assert response["signals"] == [{"event_id": "b"}]
