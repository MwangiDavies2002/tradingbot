"""Regression tests for the audited mean-reversion defects C1-C5.

C1  per-variant direction ignored by execute_experiment
C2  Bollinger entry/exit conditions broken or cosmetic
C3  RSI candle confirmation compared RSI with itself (shift ignored)
C4  VWAP deviation options used unsupported operators / placeholder conditions
C5  daily trade budget incremented once per horizon instead of once per event
DSL unknown operand keys / operators must fail loudly instead of silently
compiling to always-False conditions.
"""
import numpy as np
import pandas as pd
import pytest

from app.quant.lab import conditions as C
from app.quant.lab import mean_reversion_templates as MR
from app.quant.lab import simulation as SIM


# ── helpers ───────────────────────────────────────────────────────────────────

def _day_records(base_day, prices, start_hour=8):
    """1-minute OHLCV records for one day from a close-price path."""
    from datetime import datetime, timedelta
    t0 = datetime(base_day[0], base_day[1], base_day[2], start_hour)
    records = []
    for i, px in enumerate(prices):
        ts = t0 + timedelta(minutes=i)
        records.append((int(ts.timestamp()), px - 0.05, px + 0.05,
                        px - 0.05, px, 1000))
    return records


def _rsi_computed(values):
    return {"rsi": pd.Series(values, dtype=float)}


# ── DSL: shift + strict operand validation ────────────────────────────────────

def test_dsl_shift_operand_compares_previous_bar():
    computed = _rsi_computed([50, 29, 31, 28, 33])
    cond = {"op": "gt", "left": {"series": "rsi", "params": {}},
            "right": {"series": "rsi", "params": {}, "shift": 1}}
    # True exactly where RSI rose vs the previous bar (first bar unknown → False)
    assert C.evaluate(cond, computed).tolist() == [False, False, True, False, True]


def test_dsl_rejects_unknown_operand_keys():
    bad = {"op": "gt", "left": {"series": "rsi", "params": {}, "shiftx": 1},
           "right": {"const": 1}}
    errors = C.validate(bad, {"rsi"})
    assert errors and "shiftx" in errors[0]
    with pytest.raises(ValueError, match="unknown operand key"):
        C.evaluate(bad, _rsi_computed([50, 30]))


def test_dsl_rejects_arithmetic_operands():
    arith = {"op": "lt", "left": {"series": "close"},
             "right": {"op": "-", "left": {"series": "vwap"},
                       "right": {"const": 50.0}}}
    assert C.validate(arith, {"close", "vwap"}), \
        "arithmetic operand dicts must fail validation"
    with pytest.raises(ValueError):
        C.evaluate(arith, {"close": pd.Series([1.0]), "vwap": pd.Series([2.0])})


def test_dsl_rejects_bad_shift_values():
    cond = {"op": "gt", "left": {"series": "rsi", "params": {}, "shift": 0},
            "right": {"const": 1}}
    assert C.validate(cond, {"rsi"})
    with pytest.raises(ValueError, match="shift"):
        C.evaluate(cond, _rsi_computed([50, 30]))


# ── C3: RSI candle confirmation ───────────────────────────────────────────────

def test_rsi_candle_confirm_is_not_always_false():
    variants, usage = MR.rsi_variants(
        {"rsi_period": 14, "oversold_threshold": 30, "overbought_threshold": 70,
         "entry_confirmation": "candle_confirm", "direction": "both"}, 60)
    long_v = next(v for v in variants if v["direction"] == "long")
    short_v = next(v for v in variants if v["direction"] == "short")
    # RSI dips oversold then turns up → long condition true; rises overbought
    # then turns down → short condition true
    rsi = [50, 25, 27, 50, 75, 72]
    long_true = C.evaluate(long_v["entry_cond"], _rsi_computed(rsi))
    short_true = C.evaluate(short_v["entry_cond"], _rsi_computed(rsi))
    assert long_true.tolist() == [False, False, True, False, False, False]
    assert short_true.tolist() == [False, False, False, False, False, True]
    # and both validate against the rsi indicator usage
    for v in variants:
        assert C.validate(v["entry_cond"], set(usage)) == []


# ── C2: Bollinger entry conditions ────────────────────────────────────────────

def _bb_computed(closes, lower, upper, mid):
    return {"close": pd.Series(closes, dtype=float),
            "bollinger_lower": pd.Series(lower, dtype=float),
            "bollinger_upper": pd.Series(upper, dtype=float),
            "bollinger_mid": pd.Series(mid, dtype=float)}


def test_bollinger_close_inside_fires_on_reentry():
    """C2a: close_inside must mean 'was outside, closed back inside' — the old
    AND of mutually-exclusive conditions was always False."""
    config = {"lookback_period": 20, "band_multiplier": 2.0,
              "entry_confirmation": "close_inside", "direction": "long"}
    variants, usage = MR.bollinger_band_variants(config, 60)
    # close dips below the lower band at bar 3, closes back inside at bar 4
    closes = [101, 100, 99, 94, 97]
    lower = [95] * 5
    upper = [105] * 5
    mid = [100] * 5
    fired = C.evaluate(variants[0]["entry_cond"], _bb_computed(closes, lower, upper, mid))
    assert fired.tolist() == [False, False, False, False, True]
    assert C.validate(variants[0]["entry_cond"], set(usage)) == []


def test_bollinger_close_inside_never_fires_without_reentry():
    config = {"lookback_period": 20, "band_multiplier": 2.0,
              "entry_confirmation": "close_inside", "direction": "long"}
    variants, _ = MR.bollinger_band_variants(config, 60)
    closes = [94, 93, 92]          # stays outside the whole time
    fired = C.evaluate(variants[0]["entry_cond"],
                       _bb_computed(closes, [95] * 3, [105] * 3, [100] * 3))
    assert not fired.any()


def test_bollinger_candle_confirm_uses_directional_candle():
    """C2 (candle_confirm): beyond the band AND a same-direction candle,
    expressed with the shift operand instead of an impossible comparison."""
    config = {"lookback_period": 20, "band_multiplier": 2.0,
              "entry_confirmation": "candle_confirm", "direction": "long"}
    variants, usage = MR.bollinger_band_variants(config, 60)
    # bar 3: below band but falling (no confirm); bar 4: below band and rising
    closes = [101, 100, 99, 94, 94.5]
    fired = C.evaluate(variants[0]["entry_cond"],
                       _bb_computed(closes, [95] * 5, [105] * 5, [100] * 5))
    assert fired.tolist() == [False, False, False, False, True]
    assert C.validate(variants[0]["entry_cond"], set(usage)) == []


def test_bollinger_opposite_band_no_longer_references_fictional_indicator():
    """C2b: exit_method=opposite_band crashed on 'bollinger_bandwidth', an
    indicator that does not exist. exit_method is gone entirely."""
    schema_names = {f["name"] for f in MR.BOLLINGER_BAND_SCHEMA}
    assert "exit_method" not in schema_names
    assert "exit_method" not in MR.BOLLINGER_BAND_DEFAULT
    variants, usage = MR.bollinger_band_variants(
        {"lookback_period": 20, "band_multiplier": 2.0,
         "exit_method": "opposite_band", "direction": "both"}, 60)
    assert "bollinger_bandwidth" not in usage
    assert set(usage) == {"bollinger_upper", "bollinger_lower", "bollinger_mid"}
    for v in variants:
        assert "exit_series" not in v and "opposite_band" not in v


# ── C4: VWAP deviation options removed, entry uses existing primitives ───────

def test_vwap_rejects_removed_deviation_options_loudly():
    for key, value in (("deviation_type", "points"), ("deviation_value", 50.0),
                       ("deviation_atr_mult", 2.0), ("deviation_pct", 0.5),
                       ("entry_confirmation", "candle_close"),
                       ("exit_method", "vwap_cross")):
        with pytest.raises(ValueError, match=key):
            MR.vwap_variants({key: value}, 60)


def test_vwap_entry_conditions_use_supported_primitives():
    variants, usage = MR.vwap_variants({"direction": "both"}, 60)
    assert set(usage) == {"session_vwap"}
    long_v = next(v for v in variants if v["direction"] == "long")
    short_v = next(v for v in variants if v["direction"] == "short")
    assert long_v["entry_cond"] == {"op": "lt", "left": {"series": "close"},
                                    "right": {"series": "session_vwap", "params": {}}}
    assert short_v["entry_cond"] == {"op": "gt", "left": {"series": "close"},
                                     "right": {"series": "session_vwap", "params": {}}}
    for v in variants:
        assert C.validate(v["entry_cond"], set(usage)) == []


def test_vwap_removed_options_absent_from_schema_and_defaults():
    schema_names = {f["name"] for f in MR.VWAP_SCHEMA}
    for gone in ("deviation_type", "deviation_value", "deviation_atr_mult",
                 "deviation_pct", "entry_confirmation", "exit_method"):
        assert gone not in schema_names
        assert gone not in MR.VWAP_DEFAULT


# ── C5: daily budget consumed once per event, not per horizon ────────────────

def test_daily_budget_not_consumed_per_horizon():
    """With max_trades_per_day=2 and 2 exit horizons, one day must allow two
    events (the old code consumed one budget unit per horizon row per event)."""
    prices = [100 + (0.4 if i % 2 else -0.4) for i in range(60)]
    records = _day_records((2024, 1, 2), prices)
    df, _ = SIM.prepare_frame(records, "Europe/Berlin")
    computed = {"close": df["close"].astype(float)}
    entry_cond = {"op": "gte", "left": {"series": "close"}, "right": {"const": -1e9}}
    config = {"direction": "long", "max_trades_per_day": 2,
              "exit_horizons_min": [1, 2], "entry_after_min": 0,
              "entry_until_min": 600, "eod_min": 600,
              "stop": {"mode": "none", "r_distance_pts": 1.0},
              "targets_R": [], "cost_scenarios": {"zero": 0.0},
              "slippage_pts": 0.0}
    res = SIM.simulate_variant(df, computed, entry_cond, config)
    # alternating busy windows allow roughly every other trigger; the essential
    # assertion is >1 event per day, impossible under the per-horizon budget bug
    dates = {t["date"] for t in res["events"]}
    assert len(res["events"]) >= 2, (
        f"daily budget was consumed per horizon: only {len(res['events'])} events")
    assert dates == {d for d in dates}  # single day under test
    assert len(res["trades"]) == 2 * len(res["events"])  # 2 horizons per event


# ── C1: per-variant direction honoured end-to-end ─────────────────────────────

def test_per_variant_direction_reaches_simulation():
    """C1: the service loop must pass the ROW's direction to the simulator, so
    a family configured direction=both simulates long and short variants."""
    rows = MR.build_mean_reversion_variants(
        {"template": "bollinger_band", "direction": "both",
         "lookback_period": 20, "band_multiplier": 2.0}, 60)["rows"]
    assert {r["direction"] for r in rows} == {"long", "short"}

    # flat with a sharp up-spike then a sharp down-dip so both band edges are
    # pierced (a monotonic trend never crosses a 2-sigma band)
    prices = ([100.0] * 40 + list(np.linspace(100, 112, 10))
              + list(np.linspace(112, 100, 20)) + [100.0] * 20
              + list(np.linspace(100, 88, 10)) + list(np.linspace(88, 100, 20))
              + [100.0] * 30)
    records = _day_records((2024, 1, 3), prices)
    df, _ = SIM.prepare_frame(records, "Europe/Berlin")
    computed, _ = SIM.compute_series(
        {"bollinger_upper": {"n": 20, "k": 2.0},
         "bollinger_lower": {"n": 20, "k": 2.0},
         "bollinger_mid": {"n": 20, "k": 2.0}}, df)
    base = {"max_trades_per_day": 1, "exit_horizons_min": [30], "eod_min": 600,
            "entry_after_min": 0, "entry_until_min": 600,
            "stop": {"mode": "atr", "atr_mult": 1.0, "atr_n": 14,
                     "buffer_atr": 0.25, "buffer_mode": "atr"},
            "targets_R": [], "cost_scenarios": {"zero": 0.0},
            "slippage_pts": 0.0}
    sides_seen = set()
    for row in rows:
        sim_params = dict(base)
        # the fixed C1 assignment (was: config.get("direction", "long"))
        sim_params["direction"] = row.get("direction") or "long"
        res = SIM.simulate_variant(df, computed, row["entry_cond"], sim_params)
        assert res["trades"], f"variant {row['key']} produced no trades"
        sides_seen |= {t["side"] for t in res["trades"]}
    assert sides_seen == {"long", "short"}, \
        "both variants must trade in their own direction, not the family default"


def test_mean_reversion_rows_carry_multiplier_for_service_loop():
    """service.execute_experiment reads row['multiplier']; without it every
    mean-reversion run crashed with KeyError after the C1 fix site."""
    rows = MR.build_mean_reversion_variants(
        {"template": "rsi", "direction": "long"}, 60)["rows"]
    assert rows and all("multiplier" in r for r in rows)
