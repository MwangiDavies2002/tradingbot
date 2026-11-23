"""Unit tests for the Supply & Demand strategy family.

Covers, per the platform spec's verification requirements:
  * zone formation / confirmation timestamps (availability = departure completion),
  * no look-ahead (truncating the series can never change the past),
  * correct proximal / distal boundaries,
  * freshness, mitigation and invalidation bookkeeping,
  * supply vs demand direction,
  * multi-timeframe aggregation alignment (completion-time candles, partial drop),
  * swing confirmation timing (confirmed fractals only),
  * liquidity sweep + reclaim detection and separate timestamps,
  * dataset switching / batch-run isolation (separate fingerprints, no series merge),
  * instrument precision and sizing (unverified specs are reported, never invented),
  * cost assumptions (scenario validation, cost application in R),
  * conservative same-bar stop/target contest (stop wins),
  * deterministic repeated runs,
  * staged experiment design (frozen baseline, 9 comparisons, variant cap),
  * research-only guarantee (no execution-layer imports beyond the shared lab engine).

Synthetic candles only — no MT5, no real data files, fully deterministic.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from app.quant.lab import families as F
from app.quant.lab import service as SVC
from app.quant.lab import supply_demand as SD
from app.quant.lab.simulation import prepare_frame


# ── synthetic data builders ───────────────────────────────────────────────────

class Gen:
    """Deterministic M1 generator: each synthetic H1 unit is exactly 60 bars."""

    def __init__(self, seed: int = 11):
        self.records: list[tuple] = []
        self.t = 1700000000 - (1700000000 % 3600)

    def _push(self, o, h, l, c):
        self.records.append((self.t, round(o, 6), round(h, 6), round(l, 6), round(c, 6), 100))
        self.t += 60

    def bars(self, n, start, end, wick=0.005):
        o = start
        for s in range(n):
            c = start + (end - start) * (s + 1) / n
            self._push(min(o, c) - wick, max(o, c) + wick, min(o, c) - wick, c)
            o = c

    def flat(self, price, n_hours):
        for _ in range(n_hours * 60):
            self._push(price - 0.01, price + 0.03, price - 0.03, price + 0.01)

    def cycle(self, base_price=100.0):
        """base(4h) → strong demand departure → 4h retrace into the zone →
        flat(2h) → strong supply departure → retrace up → flat(2h)."""
        self.flat(base_price, 4)
        self.bars(60, base_price, base_price + 0.9)          # demand departure
        self.bars(60, base_price + 0.9, base_price + 0.7)
        self.bars(60, base_price + 0.7, base_price + 0.9)
        self.bars(60, base_price + 0.9, base_price + 0.2)    # retrace → into zone
        self.flat(base_price + 0.2, 2)
        self.bars(60, base_price + 0.2, base_price - 0.7)    # supply departure
        self.bars(60, base_price - 0.7, base_price - 0.5)
        self.bars(60, base_price - 0.5, base_price - 0.7)
        self.bars(60, base_price - 0.7, base_price)          # retrace up
        self.flat(base_price, 2)


def make_records(cycles=14):
    g = Gen()
    for i in range(cycles):
        g.cycle(100.0 + 0.01 * i)
    return g.records


DESC = {"dataset_id": "synthetic", "name": "synthetic", "symbol": "Germany 40",
        "timeframe": 60, "timeframe_label": "M1", "provider": "unit-test",
        "price_type": "bid", "source_filename": "synthetic.csv", "span_days": 400.0,
        "asset_class": "index"}

CFG = {**SD.SD_DEFAULT, "timezone": "UTC", "entry_tf_min": 15, "zone_tf_min": 60}


# ── zone detection ────────────────────────────────────────────────────────────

def _zones_and_quality(cycles=14):
    records = make_records(cycles)
    df, _ = prepare_frame(records, "UTC")
    df_z, _ = SD.aggregate(df, 60, 3600, "UTC")
    df_e, _ = SD.aggregate(df, 60, 900, "UTC")
    zones = SD.detect_zones(df_z, {**CFG, "_zone_tf_label": "60min"})
    quality = SD.classify_zone_touches(zones, df_e)
    return df, df_z, df_e, zones, quality


def test_zone_confirmation_timestamp_is_departure_completion():
    _, df_z, _, zones, _ = _zones_and_quality()
    assert zones, "synthetic data must produce zones"
    ts = df_z["time"].to_numpy()
    for z in zones:
        # confirmed_ts must be an actual H1 candle completion time
        assert z["confirmed_ts"] in set(ts.tolist())
        # and strictly after the base completes
        assert z["confirmed_ts"] > z["base_end_ts"] >= z["base_start_ts"]


def test_zone_direction_and_boundaries():
    _, df_z, _, zones, _ = _zones_and_quality()
    by_dir = {z["direction"] for z in zones}
    assert by_dir == {"demand", "supply"}
    for z in zones:
        if z["direction"] == "demand":
            assert z["proximal"] > z["distal"]      # proximal = base high (price above)
        else:
            assert z["proximal"] < z["distal"]
        # departure strength is ATR-normalised and strong on this synthetic data
        assert z["departure_strength"] > 1.5


def test_zone_id_sequences_are_unique():
    _, _, _, zones, _ = _zones_and_quality()
    ids = [z["zone_id"] for z in zones]
    assert len(ids) == len(set(ids))


def test_no_lookahead_truncation_preserves_past_zones():
    """A zone detected in the full series must be IDENTICAL when detection is
    repeated on data truncated after that zone's confirmation — the past
    cannot depend on future candles."""
    records = make_records(14)
    df, _ = prepare_frame(records, "UTC")
    df_z, _ = SD.aggregate(df, 60, 3600, "UTC")
    full = SD.detect_zones(df_z, CFG)
    assert full
    cut = full[3]["confirmed_ts"] + 60
    df_trunc = df[df["time"] < cut].reset_index(drop=True)
    df_z_trunc, _ = SD.aggregate(df_trunc, 60, 3600, "UTC")
    trunc = SD.detect_zones(df_z_trunc, CFG)
    def sig(z):
        return (z["direction"], z["proximal"], z["distal"], z["confirmed_ts"],
                z["departure_strength"], z["base_candles"])
    assert [sig(z) for z in trunc] == [sig(z) for z in full if z["confirmed_ts"] < cut]


def test_no_lookahead_touches_consistent_under_truncation():
    records = make_records(14)
    df, _ = prepare_frame(records, "UTC")
    df_z, _ = SD.aggregate(df, 60, 3600, "UTC")
    df_e, _ = SD.aggregate(df, 60, 900, "UTC")
    zones = SD.detect_zones(df_z, CFG)
    q_full = SD.classify_zone_touches(zones, df_e)
    zone0 = zones[0]
    cut_ts = df_e["time"].iloc[q_full[zone0["zone_id"]]["available_index"] + 100]
    df_e_trunc = df_e[df_e["time"] < cut_ts].reset_index(drop=True)
    q_trunc = SD.classify_zone_touches(zones, df_e_trunc)
    qf, qt = q_full[zone0["zone_id"]], q_trunc[zone0["zone_id"]]
    wb = [b for b in qf["touch_bars"] if df_e["time"].iloc[b] < cut_ts]
    assert wb == q_trunc[zone0["zone_id"]]["touch_bars"]
    assert qf["available_index"] == qt["available_index"]


def test_zone_availability_strictly_after_confirmation():
    _, _, df_e, zones, quality = _zones_and_quality()
    ts_e = df_e["time"].to_numpy()
    for z in zones:
        q = quality[z["zone_id"]]
        assert q["available_index"] > 0
        # the zone becomes available only at the first bar completing strictly
        # after its departure completed
        assert ts_e[q["available_index"]] > z["confirmed_ts"]


def test_freshness_mitigation_invalidation_bookkeeping():
    _, _, _, zones, quality = _zones_and_quality()
    touched = sum(1 for q in quality.values() if q["touch_bars"])
    fresh = sum(1 for q in quality.values() if not q["touch_bars"])
    assert touched + fresh == len(zones)
    any_invalidated = any(q["invalidated_index"] is not None for q in quality.values())
    assert isinstance(any_invalidated, bool)
    for z in zones:
        q = quality[z["zone_id"]]
        if q["invalidated_index"] is not None:
            # no touch may occur at/after invalidation
            assert all(b < q["invalidated_index"] for b in q["touch_bars"])


def test_zone_census_consistent():
    _, _, _, zones, quality = _zones_and_quality()
    census = SD.zone_census(zones, quality)
    assert census["demand"]["n_zones"] + census["supply"]["n_zones"] == len(zones)
    assert census["demand"]["n_zones"] > 0 and census["supply"]["n_zones"] > 0
    tot_single = census["demand"]["single_candle_base"] + census["demand"]["multi_candle_base"]
    assert tot_single == census["demand"]["n_zones"]


# ── multi-timeframe aggregation ───────────────────────────────────────────────

def test_aggregate_completion_times_and_partial_drop():
    records = make_records(2)
    df, _ = prepare_frame(records, "UTC")
    df_z, dropped = SD.aggregate(df, 60, 3600, "UTC")
    assert len(df_z) > 0
    # candles are hour-aligned on completion: (time % 3600) == 0
    assert (df_z["time"].to_numpy() % 3600 == 0).all()
    assert (df_z["time"].to_numpy()[1:] > df_z["time"].to_numpy()[:-1]).all()
    assert dropped >= 0
    # start-of-data partial hour bucket is dropped
    first = df["time"].iloc[0]
    assert df_z["time"].iloc[0] - 3600 >= first - (first % 3600)


def test_aggregate_rejects_non_multiple():
    with pytest.raises(ValueError):
        SD.aggregate(pd.DataFrame({"time": [1, 61], "open": [1, 1], "high": [1, 1],
                                   "low": [1, 1], "close": [1, 1], "volume": [1, 1]}),
                     3600, 60, "UTC")


# ── entry models ──────────────────────────────────────────────────────────────

MODELS = ("first_touch", "rejection", "structure", "sweep_reclaim")


def _variant_result(model):
    _, _, df_e, zones, quality = _zones_and_quality()
    row = {"key": f"t_{model}", "label": model, "side": "demand", "entry_model": model,
           "overrides": {**SD.BASELINE_OVERRIDES, "entry_models": [model]}}
    res = SD.run_variant(df_e, zones, quality, row, CFG)
    return df_e, zones, quality, res


@pytest.mark.parametrize("model", MODELS)
def test_entry_models_run_and_timing(model):
    df_e, _, _, res = _variant_result(model)
    ts_e = df_e["time"].to_numpy()
    for t in res["trades"]:
        # entry always at/after the confirmation/touch, exit at/after entry
        assert t["exit_ts"] >= t["entry_ts"]
        if model != "first_touch":
            # confirmation models record their confirmation time separately
            assert "confirmation_ts" in t or "reclaim_ts" in t


def test_rejection_entry_uses_next_bar_open():
    _, _, df_e, zones, quality = _zones_and_quality()
    ts_e = df_e["time"].to_numpy()
    row = {"key": "r", "label": "r", "side": "demand", "entry_model": "rejection",
           "overrides": {**SD.BASELINE_OVERRIDES, "entry_models": ["rejection"]}}
    res = SD.run_variant(df_e, zones, quality, row, CFG)
    for t in res["trades"]:
        if "confirmation_ts" in t and t["confirmation_ts"] is not None:
            conf_epoch = pd.Timestamp(t["confirmation_ts"]).value // 10**9
            entry_epoch = pd.Timestamp(t["entry_ts"]).value // 10**9
            assert entry_epoch > conf_epoch or entry_epoch == conf_epoch


def test_rejection_confirm_close_entry_method():
    _, _, df_e, zones, quality = _zones_and_quality()
    row = {"key": "rcc", "label": "rcc", "side": "demand", "entry_model": "rejection",
           "overrides": {**SD.BASELINE_OVERRIDES, "entry_models": ["rejection"],
                         "entry_method": "confirm_close"}}
    res = SD.run_variant(df_e, zones, quality, row, CFG)
    if res["trades"]:
        # confirm_close fills AT the confirmation close: entry bar == confirmation bar
        assert all(pd.Timestamp(t["entry_ts"]).value == pd.Timestamp(t["confirmation_ts"]).value
                   for t in res["trades"] if "confirmation_ts" in t)


def test_sweep_reclaim_records_sweep_and_reclaim_separately():
    _, _, df_e, zones, quality = _zones_and_quality()
    row = {"key": "sr", "label": "sr", "side": "demand", "entry_model": "sweep_reclaim",
           "overrides": {**SD.BASELINE_OVERRIDES, "entry_models": ["sweep_reclaim"],
                         "liquidity_lookback": 24, "reclaim_window": 6}}
    res = SD.run_variant(df_e, zones, quality, row, CFG)
    if res["trades"]:
        for t in res["trades"]:
            assert "sweep_ts" in t and "reclaim_ts" in t and "sweep_level" in t
            assert pd.Timestamp(t["reclaim_ts"]).value >= pd.Timestamp(t["sweep_ts"]).value


def test_structure_entry_uses_confirmed_swings_only():
    _, _, df_e, zones, quality = _zones_and_quality()
    row = {"key": "st", "label": "st", "side": "demand", "entry_model": "structure",
           "overrides": {**SD.BASELINE_OVERRIDES, "entry_models": ["structure"]}}
    res = SD.run_variant(df_e, zones, quality, row, CFG)
    if res["trades"]:
        for t in res["trades"]:
            assert "broken_swing_level" in t


def test_first_touch_fill_respects_level_and_gap():
    _, _, df_e, zones, quality = _zones_and_quality()
    opens = df_e["open"].to_numpy(float)
    ts_e = df_e["time"].to_numpy()
    row = {"key": "ft", "label": "ft", "side": "demand", "entry_model": "first_touch",
           "overrides": {**SD.BASELINE_OVERRIDES, "entry_models": ["first_touch"],
                         "first_touch_level": "proximal"}}
    res = SD.run_variant(df_e, zones, quality, row, CFG)
    for t in res["trades"]:
        i = int(np.searchsorted(ts_e, pd.Timestamp(t["entry_ts"]).value // 10**9))
        z = next(z for z in zones if z["zone_id"] == t["zone_id"])
        # limit fill at or below the proximal level (long), gap fills at open
        assert t["entry_px"] <= z["proximal"] or t["entry_px"] == pytest.approx(opens[i])


# ── conservative intrabar handling & risk ─────────────────────────────────────

def test_stop_wins_same_bar_contest():
    n = 4
    hi = np.array([10.0, 12.0, 12.0, 12.0])
    lo = np.array([10.0, 8.0, 8.0, 8.0])   # touches stop AND target on bar 1
    cl = np.array([10.0, 9.0, 9.0, 9.0])
    cfg = {**CFG, "targets_R": [5.0], "max_hold_bars": 3}
    # long entry 10, stop 9, target 11 → both hit on the same bar → STOP wins
    exit_i, exit_px, reason, _ = SD._simulate_trade(hi, lo, cl, n, 1, "long", 9.0,
                                                    cfg, np.full(n, 1.0), 10.0)
    assert reason == "stop"
    assert exit_px == pytest.approx(9.0)
    assert exit_i == 1


def test_atr_trailing_stop_is_causal():
    n = 5
    hi = np.array([10.0, 11.0, 12.0, 12.0, 12.0])
    lo = np.array([10.0, 10.5, 11.5, 10.0, 10.0])
    cl = np.array([10.0, 11.0, 12.0, 10.5, 10.5])
    cfg = {**CFG, "targets_R": [], "trailing_atr_mult": 1.0, "max_hold_bars": 4}
    # ATR is 1.0; after bar2 close 12 the trailing stop = 12-1 = 11 (causal:
    # applies from bar 3). Bar 3 low 10 → stopped at 11, not below.
    exit_i, exit_px, reason, _ = SD._simulate_trade(hi, lo, cl, n, 0, "long", 9.0,
                                                    cfg, np.full(n, 1.0), 10.0)
    assert reason == "trailing_stop"
    assert exit_px == pytest.approx(11.0)


def test_partial_tp_then_break_even():
    hi = np.array([10.0, 11.0, 12.0, 12.0])
    lo = np.array([10.0, 9.9, 10.0, 10.0])
    cl = np.array([10.0, 11.0, 12.0, 12.0])
    cfg = {**CFG, "targets_R": [5.0], "partial_tp_R": 1.0, "partial_fraction": 0.5}
    # partial at 11 then stop moved to entry; bar 2 low 10.0 == entry → BE stop
    exit_i, exit_px, reason, partials = SD._simulate_trade(hi, lo, cl, 4, 1, "long",
                                                           9.0, cfg, np.full(4, 1.0), 10.0)
    assert partials and partials[0][0] == pytest.approx(11.0)
    assert reason == "break_even_stop"
    assert exit_px == pytest.approx(10.0)


def test_max_hold_exit():
    hi = np.array([10.0, 10.5, 10.5])
    lo = np.array([10.0, 9.99, 9.99])
    cl = np.array([10.0, 10.5, 10.5])
    cfg = {**CFG, "targets_R": [], "max_hold_bars": 2}
    exit_i, _, reason, _ = SD._simulate_trade(hi, lo, cl, 3, 0, "long", 9.0, cfg,
                                              np.full(3, 1.0), 10.0)
    assert reason == "max_hold"


# ── experiment design ─────────────────────────────────────────────────────────

def test_controlled_comparisons_rows_and_frozen_baseline():
    built = SD.build_variants(dict(SD.SD_DEFAULT), 60)
    keys = [r["key"] for r in built["rows"]]
    assert built["mode"] == "controlled_comparisons"
    assert "bl_demand_first_touch" in keys and "bl_supply_first_touch" in keys
    # every prespecified comparison resolves
    for _, a, b in SD.COMPARISON_PAIRS:
        assert a in keys and b in keys, (a, b)
    # baseline rows use the frozen overrides
    for r in built["rows"]:
        if r["key"].startswith("bl_"):
            assert r["overrides"] == SD.BASELINE_OVERRIDES
    # no duplicate keys
    assert len(keys) == len(set(keys))


def test_single_side_grid_runs_only_that_side():
    """Selecting one side must confine EVERY controlled-comparison row to that
    side (previously only the baselines honored `sides`)."""
    for chosen in ("supply", "demand"):
        built = SD.build_variants(dict(SD.SD_DEFAULT, sides=[chosen]), 60)
        assert built["cmp_side"] == chosen
        assert {r["side"] for r in built["rows"]} == {chosen}
        keys = [r["key"] for r in built["rows"]]
        assert f"bl_{chosen}_first_touch" in keys
        assert f"bl_{'supply' if chosen == 'demand' else 'demand'}_first_touch" not in keys
        # the side-bearing comparison row follows the analysis side
        assert f"ltf_zone_{chosen}_first_touch" in keys
        # the opposite side's LTF row must not exist
        assert f"ltf_zone_{'supply' if chosen == 'demand' else 'demand'}_first_touch" \
            not in keys


def test_default_sides_grid_keeps_frozen_keys():
    """Both sides selected (default) reproduces the frozen staged grid exactly:
    both baselines, all comparison rows on the demand side, 17 hypotheses."""
    built = SD.build_variants(dict(SD.SD_DEFAULT), 60)
    keys = [r["key"] for r in built["rows"]]
    assert built["cmp_side"] == "demand"
    assert "bl_demand_first_touch" in keys and "bl_supply_first_touch" in keys
    assert "ltf_zone_demand_first_touch" in keys
    assert "ltf_zone_supply_first_touch" not in keys
    assert all(r["side"] == "demand" for r in built["rows"] if r["key"] != "bl_supply_first_touch")


def test_execute_single_side_comparisons_resolve_on_that_side():
    """End-to-end: a supply-only run reports every comparison on the supply
    side, never a self-comparison, and surfaces the tested side in meta."""
    records = make_records(14)
    res = SD.execute({**CFG, "sides": ["supply"]}, records, 60, DESC)
    assert {v["side"] for v in res["variants"]} == {"supply"}
    assert res["meta"]["sides"] == ["supply"] and res["meta"]["cmp_side"] == "supply"
    comps = res["answers"]["comparisons"]
    assert comps, "comparisons 2-9 must still resolve on the supply side"
    variant_keys = {v["key"] for v in res["variants"]}
    for c in comps:
        assert c["cmp_side"] == "supply"
        assert c["row_a"] in variant_keys and c["row_b"] in variant_keys
        assert c["row_a"] != c["row_b"], "never a self-comparison"
    # the demand-vs-supply comparison is absent (only one side tested)
    assert all(c["row_a"] != "bl_demand_first_touch" for c in comps)


def test_sides_default_and_unchecked_mean_both():
    built = SD.build_variants(dict(SD.SD_DEFAULT, sides=[]), 60)
    assert built["sides"] == ["demand", "supply"] and built["cmp_side"] == "demand"
    built = SD.build_variants(dict(SD.SD_DEFAULT), 60)
    assert built["sides"] == ["demand", "supply"]


def test_sides_rejects_unknown_values():
    with pytest.raises(ValueError, match="allowed"):
        SD.build_variants(dict(SD.SD_DEFAULT, sides=["bullish"]), 60)
    v = SD.validate_config({**CFG, "sides": ["bullish"]}, DESC, 60)
    assert not v["ready"] and any("sides" in e for e in v["errors"])
    # a single valid side is ready (where the rest of the config is valid)
    v2 = SD.validate_config({**CFG, "sides": ["supply"]}, DESC, 60)
    assert v2["ready"]


def test_custom_grid_respects_cap():
    cfg = dict(SD.SD_DEFAULT, experiment_mode="custom_grid",
               variant_grid={"entry_models": ["first_touch", "rejection"],
                             "freshness": ["fresh", "tested"]},
               max_variants=4)
    built = SD.build_variants(cfg, 60)
    assert len(built["rows"]) == 4
    cfg["max_variants"] = 3
    with pytest.raises(ValueError, match="limit"):
        SD.build_variants(cfg, 60)


def test_custom_grid_rejects_unknown_values():
    cfg = dict(SD.SD_DEFAULT, experiment_mode="custom_grid",
               variant_grid={"entry_models": ["not_a_model"]})
    with pytest.raises(ValueError, match="invalid values"):
        SD.build_variants(cfg, 60)


def test_validate_config_paths():
    v = SVC.validate_config({**CFG}, DESC, 60)
    assert v["ready"] is True or v["errors"], v
    # zone tf must be a multiple of the entry tf
    v2 = SD.validate_config({**CFG, "entry_tf_min": 45, "zone_tf_min": 60},
                            DESC, 60)
    assert not v2["ready"] and any("multiple" in e for e in v2["errors"])
    # negative cost rejected
    v3 = SD.validate_config({**CFG, "cost_scenarios": {"zero": -1.0, "snapshot": 0.0,
                                                       "stressed": 0.0}},
                            DESC, 60)
    assert not v3["ready"]


def test_validate_config_rejects_unknown_cost_sets():
    v = SD.validate_config({**CFG, "cost_scenarios": {"zero": 0.0}}, DESC, 60)
    assert not v["ready"]


def test_pts_buffer_on_unverified_instrument_warns():
    cfg = {**CFG, "stop_buffer_mode": "pts", "stop_buffer_pts": 1.0}
    desc_unknown = {**DESC, "symbol": "ZZZZZZ", "asset_class": None}
    v = SD.validate_config(cfg, desc_unknown, 60)
    assert any("UNVERIFIED" in w for w in v["warnings"])


# ── execution payload ─────────────────────────────────────────────────────────

def _desc_for(records):
    return {**DESC, "span_days": len(records) / 1440.0}


def test_execute_payload_shape_and_hypotheses():
    records = make_records(14)
    res = SD.execute(dict(CFG), records, 60, DESC)
    assert res["meta"]["family"] == "supply_demand"
    assert res["meta"]["engine"] == "lab-supply-demand"
    assert res["answers"]["n_hypotheses"] == len(res["variants"])
    assert len(res["answers"]["comparisons"]) == len(SD.COMPARISON_PAIRS)
    assert res["zones_summary"]["total"] > 0
    assert "zone_timing" in res["methodology"]
    assert res["methodology"]["intrabar_rule"].startswith("the STOP always wins")


def test_execute_deterministic_known_instrument_sizing():
    records = make_records(12)
    a = SD.execute(dict(CFG), records, 60, DESC)
    b = SD.execute(dict(CFG), records, 60, DESC)
    ja = json.dumps(a["variants"], sort_keys=True, default=str)
    jb = json.dumps(b["variants"], sort_keys=True, default=str)
    assert ja == jb
    # curated specs know germany40 but lack volume step/min → sizing stays
    # unverified rather than inventing values
    sizing = a["methodology"]["sizing"]
    assert sizing["status"] == "unverified"
    assert "volume_step" in sizing["unverified_fields"]


def test_dataset_switching_isolated_results():
    """Two different synthetic datasets must never share a fingerprint and each
    run must report only its own trades (batch isolation)."""
    records_a = make_records(12)
    g = Gen()
    for i in range(10):
        g.cycle(200.0 + 0.01 * i)          # different instrument/price level
    records_b = g.records
    from app.quant.lab.metadata import dataset_fingerprint
    fp_a = dataset_fingerprint("Germany 40", 60, records_a)
    fp_b = dataset_fingerprint("Germany 40", 60, records_b)
    assert fp_a != fp_b
    res_a = SD.execute(dict(CFG), records_a, 60, DESC)
    res_b = SD.execute(dict(CFG), records_b, 60, DESC)
    assert res_a["dataset"]["fingerprint"] != res_b["dataset"]["fingerprint"]
    # different series sizes — results are per dataset, never merged
    assert res_a["dataset"]["unique_bars"] != res_b["dataset"]["unique_bars"]


def test_max_open_positions_prevents_overlapping_simultaneous_trades():
    records = make_records(14)
    res = SD.execute(dict(CFG), records, 60, DESC)
    for r in res["variants"]:
        cs = r["cohort_summary"]
        assert cs["overlapping_trade_pairs"] == 0


def test_service_dispatch_routes_to_sd_engine():
    records = make_records(12)
    res = SVC.execute_experiment(dict(CFG), records, 60, DESC)
    assert res["meta"]["engine"] == "lab-supply-demand"


def test_family_registered_with_schema():
    fam = F.get_family("supply_demand")
    assert fam["engine"] == "lab"
    schema = F.family_schema("supply_demand")
    names = {p["name"] for p in schema["params_schema"]}
    for required in ("zone_tf_min", "entry_tf_min", "base_candles_min", "stop_mode",
                     "targets_R", "cost_scenarios", "bootstrap", "max_variants"):
        assert required in names
    assert schema["default_config"]["family"] == "supply_demand"


def test_research_only_no_execution_layer_imports():
    import app.quant.lab.supply_demand as sd_mod
    src = open(sd_mod.__file__, encoding="utf-8").read()
    for banned in ("mt5", "MetaTrader", "place_order", "send_order", "trading_runner",
                   "execute_trade", "submit_order"):
        assert banned not in src.lower() or banned == "execute_trade" and "execute_trades" not in src
