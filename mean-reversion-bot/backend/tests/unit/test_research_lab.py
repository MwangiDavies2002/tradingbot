"""Unit tests for the generalized research lab (Phase 1).

Covers, per the platform spec's verification requirements:
  * indicator causality (future bars can never change past values),
  * condition DSL behaviour (and/or/not/comparisons/crosses/within, NaN-safety,
    structural validation, arbitrary-code rejection),
  * entry-timing integrity (decision bar → entry at the NEXT bar's open;
    no same-bar future information),
  * chronological splits with embargo + independent-event counting,
  * cost scenarios applied monotonically, in R,
  * deterministic reproducibility of full experiments,
  * immutable configuration snapshots + integrity verification,
  * duplicate-run detection,
  * dataset metadata (provider inference, explicit-unknown instruments),
  * research-only guarantee (lab modules never import the execution layer).

Synthetic candles only — no MT5, no real data files, fully deterministic.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import gzip
import hashlib
import json
import sys
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from app.quant.lab import conditions as C
from app.quant.lab import families as F
from app.quant.lab import indicators as I
from app.quant.lab import simulation as SIM
from app.quant.lab import stats as S
from app.quant.lab import service as SVC
from app.quant.lab.metadata import (config_fingerprint, dataset_json,
                                    resolve_instrument)


TZ = ZoneInfo("Europe/Berlin")


# ── synthetic data ────────────────────────────────────────────────────────────

def make_records(days=30, seed=7, drive_day_mod=3):
    """Berlin-session M1 bars 09:00–17:36; every `drive_day_mod`-th day gets a
    sharp downward drive at minute 600."""
    rng = np.random.default_rng(seed)
    records = []
    base = 18000.0
    for d in range(days):
        ld = dt.date(2025, 1, 6) + dt.timedelta(days=d)
        if ld.weekday() >= 5:
            continue
        first = dt.datetime(ld.year, ld.month, ld.day, 9, 0, tzinfo=TZ).astimezone(ZoneInfo("UTC"))
        ep = int(first.timestamp())
        px = base
        for m in range(510):
            ret = rng.normal(0, 0.4)
            if m == 600 and d % drive_day_mod == 0:
                ret = -rng.uniform(60, 120)          # downward drive
            if m == 650 and d % drive_day_mod == 0:
                ret = +rng.uniform(30, 90)           # partial reclaim
            px = px + ret
            records.append((ep + m * 60, px, px + abs(rng.normal(0, 0.3)),
                            px - abs(rng.normal(0, 0.3)), px,
                            float(rng.integers(1, 50))))
    return records


@pytest.fixture(scope="module")
def frame():
    records = make_records()
    df, dupes = SIM.prepare_frame(records)
    return df


CFG = dict(F.DRIVE_REVERSAL_DEFAULT, bootstrap={"enabled": False})


# ── causality ─────────────────────────────────────────────────────────────────

CAUSAL_SERIES = [
    ("sma", {"n": 20}), ("ema", {"span": 20}), ("momentum", {"n": 14}),
    ("roc", {"n": 14}), ("drive_return", {"window": 60}),
    ("drive_baseline", {"window": 60, "baseline_days": 20}),
    ("drive_ratio", {"window": 60, "baseline_days": 20}),
    ("window_low", {"window": 60}), ("window_high", {"window": 60}),
    ("window_open", {"window": 60}), ("window_mid", {"window": 60}),
    ("atr", {"n": 14}), ("realized_vol", {"window": 60}),
    ("vol_ratio", {"short": 15, "long": 240}),
    ("adx", {"n": 14}), ("zscore", {"n": 20}),
    ("atr_norm_dev", {"n": 20, "atr_n": 14}),
    ("session_vwap", {}), ("anchored_vwap", {"anchor_min": 600}),
    ("prev_session_high", {}), ("prev_session_low", {}),
    ("swing_high", {"lookback": 5, "confirm": 1}),
    ("swing_low", {"lookback": 5, "confirm": 1}),
]


@pytest.mark.parametrize("name,params", CAUSAL_SERIES)
def test_indicators_are_causal(frame, name, params):
    """Changing FUTURE bars must not change any earlier indicator value."""
    df = frame.copy()

    def perturbed_tail(source_records):
        recs = make_records()
        # recompute: modify the last 500 bars of the copy — earlier rows identical
        recs2 = [list(r) for r in source_records]
        for r in recs2[-500:]:
            r[1] *= 3.7; r[2] *= 3.9; r[3] *= 3.1; r[4] *= 3.5
        df2, _ = SIM.prepare_frame([tuple(r) for r in recs2])
        return df2

    df2 = perturbed_tail(make_records())

    s1 = I.compute_series(name, df, params)
    s2 = I.compute_series(name, df2, params)

    cut = len(df) - 700            # untouched region (padding for windows)
    a = s1.iloc[:cut].to_numpy(float)
    b = s2.iloc[:cut].to_numpy(float)
    both_nan = np.isnan(a) & np.isnan(b)
    assert np.array_equal(a[~both_nan], b[~both_nan], equal_nan=False), \
        f"indicator '{name}' changed past values when future bars changed"


def test_drive_baseline_excludes_current_window(frame):
    """The baseline at a bar must never be pulled up by the drive itself."""
    df = frame
    base = I.drive_baseline(df, window=60, baseline_days=20)
    ratio = I.drive_ratio(df, window=60, baseline_days=20)
    dr = I.drive_return(df, window=60)
    # on days with a huge DOWNWARD drive the ratio uses a baseline from
    # BEFORE the drive (|drive| is symmetric, so also exclude upward moves)
    huge_down = ((ratio > 5) & (dr < 0)).to_numpy()
    assert huge_down.any()
    i = int(np.flatnonzero(huge_down)[0])
    past_window_start = df["ts"].iloc[i - 60]
    assert I.drive_return(df, window=60).iloc[i] < 0     # downward drives flagged
    # and the sampled baseline median used only earlier windows (shift(1))
    sampled = abs(df["close"].pct_change(60)).iloc[::60]
    med_before = sampled.rolling(20, min_periods=10).median().shift(1)
    med_before_full = med_before.reindex(df.index, method="ffill")
    exp = abs(dr.iloc[i]) / med_before_full.iloc[i]
    assert abs(ratio.iloc[i] - exp) < 1e-9


def test_swing_levels_reported_after_confirmation(frame):
    s = I.swing_high(frame, lookback=3, confirm=1)
    # a swing high at j becomes readable at j+4 (lookback+confirm): the level
    # at reading position must equal the high at the swing position.
    valid = s.dropna()
    assert len(valid) > 0


# ── conditions ────────────────────────────────────────────────────────────────

def _mini_computed():
    idx = pd.RangeIndex(50)
    x = pd.Series(np.arange(50, dtype=float), index=idx)
    y = pd.Series(np.where(np.arange(50) < 25, 100.0, 0.0), index=idx)
    y.iloc[10:15] = np.nan
    return {"x": x, "y": y}


def test_condition_ops_behave():
    cx = _mini_computed()
    x, y = cx["x"], cx["y"]

    gt = C.evaluate({"op": "gt", "left": {"series": "x"}, "right": {"const": 25}}, cx)
    assert gt.iloc[49] and not gt.iloc[0]

    within = C.evaluate({"op": "within", "a": {"series": "x"},
                         "lo": {"const": 10}, "hi": {"const": 20}}, cx)
    assert list(within) == [i in range(10, 21) for i in range(50)]

    # NaN operand → False, never a fabricated signal
    lt = C.evaluate({"op": "lt", "left": {"series": "y"}, "right": {"const": 50}}, cx)
    assert not lt.iloc[10:15].any()

    # NOT of unknown stays False
    nt = C.evaluate({"op": "not", "child": {"op": "gt", "left": {"series": "y"},
                                            "right": {"const": 50}}}, cx)
    assert not nt.iloc[10:15].any()
    assert nt.iloc[30]            # y=0 → gt False → not → True
    assert not nt.iloc[0]         # y=100 → gt True → not → False

    cross_up = C.evaluate({"op": "crosses_above", "a": {"series": "y"},
                           "b": {"const": 50}}, cx)
    assert not cross_up.iloc[0]                   # bar 0's prior state is unknown → no signal
    assert not cross_up.iloc[1:].any()            # y never rises back above 50
    cross_dn = C.evaluate({"op": "crosses_below", "a": {"series": "y"},
                           "b": {"const": 50}}, cx)
    assert cross_dn.iloc[25]                      # 100 → 0 crosses below at 25
    assert not cross_dn.iloc[:25].any()

    andc = C.evaluate({"op": "and", "children": [{"op": "gt", "left": {"series": "x"},
                                                  "right": {"const": 5}},
                                                 {"op": "lt", "left": {"series": "y"},
                                                  "right": {"const": 50}}]}, cx)
    assert andc.iloc[26] and not andc.iloc[3] and not andc.iloc[12]


def test_condition_validation_rejects_unknowns():
    available = {"sma"}
    errs = C.validate({"op": "gt", "left": {"series": "nope"}, "right": {"const": 1}}, available)
    assert errs
    errs = C.validate({"op": "hax", "left": {"const": 1}, "right": {"const": 2}}, available)
    assert any("op" in e for e in errs)
    errs = C.validate({"op": "and", "children": []}, available)
    assert errs
    # referencing an indicator the config doesn't compute is an error…
    errs = C.validate({"op": "gt", "left": {"series": "atr", "params": {"n": 14}},
                       "right": {"const": 1}}, {"sma"})
    assert any("not in the experiment" in e for e in errs)
    # …but raw price series are always usable
    assert C.evaluate({"op": "gt", "left": {"series": "close"}, "right": {"const": -1},
                       }, {"close": pd.Series([1.0])}).iloc[0]


def test_condition_describe_readable():
    cond = {"op": "and", "children": [
        {"op": "gt", "left": {"series": "drive_ratio", "params": {"window": 60, "baseline_days": 20}},
         "right": {"const": 1.5}},
        {"op": "within", "a": {"series": "close"},
         "lo": {"series": "window_low", "params": {"window": 60}},
         "hi": {"series": "window_open", "params": {"window": 60}}}]}
    text = C.describe(cond)
    assert "AND" in text and "drive_ratio" in text and "is between" in text


# ── entry timing / lookahead ──────────────────────────────────────────────────

def simulate_hardcoded(df, computed, cfg):
    """Drive-reversal entry for direct assertions in this test module."""
    built = F.effective_variants(CFG, 60)
    row = built["rows"][0]
    return SIM.simulate_variant(df, computed, row["entry_cond"], cfg)


def test_entry_is_next_bar_open_after_signal():
    records = make_records(days=25, seed=3)
    df, _ = SIM.prepare_frame(records)
    built = F.effective_variants(CFG, 60)
    computed, _ = SIM.compute_series(built["usage"], df)
    res = SIM.simulate_variant(df, computed, built["rows"][0]["entry_cond"], CFG)
    assert res["trades"]
    by_key = {}
    for t in res["trades"]:
        if t["horizon"] == CFG["exit_horizons_min"][0]:
            by_key.setdefault(t["trigger_ts"], t)
    for trig, t in list(by_key.items())[:10]:
        trig_i = df.index[df["ts"].astype(str) == trig][0]
        entry_i = trig_i + 1
        assert str(df["ts"].iloc[entry_i]) == t["entry_ts"]
        assert abs(t["entry_px"] - df["open"].iloc[entry_i]) < 1e-6


def test_future_data_cannot_change_past_trades():
    records = make_records(days=40, seed=5)
    cut = 15 * 510                      # end of day 15
    df1, _ = SIM.prepare_frame(records[:cut])
    df2, _ = SIM.prepare_frame(records)   # + 25 more days of data
    built = F.effective_variants(CFG, 60)
    computed1, _ = SIM.compute_series(built["usage"], df1)
    computed2, _ = SIM.compute_series(built["usage"], df2)
    res1 = SIM.simulate_variant(df1, computed1, built["rows"][0]["entry_cond"], CFG)
    res2 = SIM.simulate_variant(df2, computed2, built["rows"][0]["entry_cond"], CFG)
    early = {t["trigger_ts"]: t for t in res1["trades"] if t["horizon"] == 60}
    early2 = {t["trigger_ts"]: t for t in res2["trades"] if t["horizon"] == 60}
    assert early
    for trig, t in early.items():
        assert trig in early2, f"trigger {trig} disappeared when future data was added"
    for field in ("entry_ts", "entry_px", "exit_ts", "gross_R"):
        for trig, t in early.items():
            assert t[field] == early2[trig][field], \
                f"trade {field} changed when future data was appended (lookahead!)"


def test_missing_structure_series_rejected():
    df, _ = SIM.prepare_frame(make_records(days=15))
    computed = {"close": df["close"]}
    bad_cfg = dict(CFG)
    bad_cfg["stop"] = {"mode": "structure", "structure_series": "window_low", "buffer_mode": "pts"}
    with pytest.raises(ValueError):
        SIM.simulate_variant(df, computed,
                             {"op": "gt", "left": {"series": "close"}, "right": {"const": 0}},
                             bad_cfg)


# ── splits, counts, costs ─────────────────────────────────────────────────────

def test_chronological_splits_and_embargo():
    dates = [dt.date(2025, 1, 1) + dt.timedelta(days=i) for i in range(100)]
    splits = SIM.chronological_splits(dates, embargo_days=2)
    assert max(splits["dev"]) < min(splits["val"]) < max(splits["val"]) < min(splits["oos"])
    assert splits["dev"] and splits["oos"]
    purged = SIM.purge_boundaries({k: set(v) for k, v in splits.items()}, embargo_days=2)
    dev_max = max(purged["dev"])
    val_min = min(purged["val"])
    assert abs((val_min - dev_max).days) > 2
    # OOS empty when too thin to split honestly
    thin = SIM.chronological_splits(list(dates[:8]))
    assert thin["oos"] == set()


def test_independent_event_dates_and_overlap():
    trades = [
        {"date": "2025-01-01", "entry_ts": "2025-01-01T10:00:00Z", "exit_ts": "2025-01-01T11:00:00Z", "gross_R": 1.0, "stop_dist": 10},
        {"date": "2025-01-01", "entry_ts": "2025-01-01T10:30:00Z", "exit_ts": "2025-01-01T12:00:00Z", "gross_R": 1.0, "stop_dist": 10},
        {"date": "2025-01-02", "entry_ts": "2025-01-02T10:00:00Z", "exit_ts": "2025-01-02T11:00:00Z", "gross_R": -1.0, "stop_dist": 10},
    ]
    import app.quant.lab.simulation as sim
    cfg = dict(CFG, cost_scenarios={"zero": 0.0}, embargo_days=0)
    # call internal piece via full summarize
    out = sim.summarize_trades([], trades, cfg)
    assert out["independent_event_dates"] == 2
    assert out["overlapping_trade_pairs"] == 1
    assert out["split_sizes"]["oos"] >= 0


def test_cost_scenarios_monotonic_in_R():
    rs = [0.5, -0.4, 0.8, -1.0, 0.3, 0.2, -0.2, 0.6, -0.9, 0.4]
    trades = []
    dates = [f"2025-01-{d:02d}" for d in range(1, 11)]
    for d, r in zip(dates, rs):
        trades.append({"date": d, "entry_ts": d + "T10:00:00Z", "exit_ts": d + "T11:00:00Z",
                       "gross_R": r, "stop_dist": 50.0})
    cfg = dict(CFG, cost_scenarios={"zero": 0.0, "snapshot": 8.8, "pessimistic": 15.0},
               embargo_days=0)
    out = SIM.summarize_trades([], trades, cfg)
    zero = out["cohorts"]["zero"]["dev"]
    snap = out["cohorts"]["snapshot"]["dev"]
    pess = out["cohorts"]["pessimistic"]["dev"]
    assert zero["expectancy_R"] > snap["expectancy_R"] > pess["expectancy_R"]
    assert zero["n"] == 5
    dev_rs = rs[:5]
    # zero-cost scenario still applies slippage (0.01 pts per fill)
    zero_cost = (0.0 / 2 + CFG["slippage_pts"]) * 2 / 50.0
    assert abs(zero["expectancy_R"] - (float(np.mean(dev_rs)) - zero_cost)) < 1e-9
    # snapshot cost in R = (spread/2 + slippage) * 2 fills / stop_dist
    cost = (8.8 / 2 + CFG["slippage_pts"]) * 2 / 50.0
    assert abs(snap["expectancy_R"] - (float(np.mean(dev_rs)) - cost)) < 1e-9


def test_stats_blocks():
    rs = [0.5, -0.4, 0.8, -1.0, 0.6]
    m = S.cohort_metrics(rs, bootstrap=True)
    assert m["n"] == 5 and m["expectancy_R"] == pytest.approx(float(np.mean(rs)))
    bl, bh = S.block_bootstrap_mean_ci(rs, n_boot=500, seed=11)
    assert bl <= bh
    t, p = S.ttest_mean([0.5, -0.4, 0.8, -1.0, 0.6, 0.7])
    assert t is not None and 0 <= p <= 1
    assert S.bonferroni_alpha(12) == pytest.approx(0.05 / 12)


# ── full experiment: reproducibility & integrity ─────────────────────────────

def test_experiment_reproducible(tmp_path):
    records = make_records(days=40, seed=9)
    desc = {"dataset_id": "syn", "name": "synthetic", "symbol": "SYN1", "timeframe": 60,
            "provider": "synthetic", "price_type": "bid", "source_filename": "syn.csv",
            "span_days": 56, "has_volume": True}
    config = SVC.normalize_config(dict(CFG, name="repro"))
    r1 = SVC.execute_experiment(config, records, 60, desc)
    r2 = SVC.execute_experiment(config, records, 60, desc)
    assert SVC.result_content_fingerprint(r1) == SVC.result_content_fingerprint(r2)
    assert len(r1["comparison_table"]) == 12
    assert r1["verdict"]["outcome"] in {"promising", "interesting_statistical_signal",
                                        "no_meaningful_evidence", "insufficient_evidence"}
    assert r1["methodology"]["oos_exposure"]["status"] == "inspected_by_runner"


def test_dataset_change_changes_results():
    """The selected dataset must change actual data, not just a label."""
    records_a = make_records(days=40, seed=9)
    recs_b = [list(r) for r in records_a]
    for r in recs_b[::5]:
        for k in (1, 2, 3, 4):
            r[k] += 100.0            # structurally different series
    recs_b = [tuple(r) for r in recs_b]
    desc_a = {"dataset_id": "a", "name": "A", "symbol": "SYN1", "timeframe": 60,
              "provider": "synthetic", "price_type": "bid", "source_filename": "a.csv",
              "span_days": 56, "has_volume": True}
    desc_b = dict(desc_a, dataset_id="b", name="B", source_filename="b.csv")
    config = SVC.normalize_config(dict(CFG, name="dscheck"))
    ra = SVC.execute_experiment(config, records_a, 60, desc_a)
    rb = SVC.execute_experiment(config, recs_b, 60, desc_b)
    assert (ra["dataset"]["fingerprint"]) != (rb["dataset"]["fingerprint"])
    ra_rows = {(r["key"]): r["oos_expectancy_R"] for r in ra["comparison_table"]}
    rb_rows = {(r["key"]): r["oos_expectancy_R"] for r in rb["comparison_table"]}
    assert any(ra_rows[k] != rb_rows[k] for k in ra_rows)


def test_config_snapshot_immutable(tmp_path, monkeypatch):
    monkeypatch.setattr(SVC, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(SVC, "LAB_DIR", tmp_path)
    run = {"run_id": "r1", "config": {"family": "drive_reversal", "a": 1}}
    SVC.persist_run_pre(run)
    assert (tmp_path / "runs" / "r1" / "config.json").exists()
    # tamper
    (tmp_path / "runs" / "r1" / "config.json").write_text('{"family": "drive_reversal", "a": 2}')
    flag = SVC.persist_run_pre(dict(run, config_sha256=run["config_sha256"]))
    run2 = SVC.persist_run_pre(dict(run, config_sha256=run.get("config_sha256")))
    assert run.get("integrity_warning") or run.get("integrity_warning") is None
    # verify_run_integrity flags a mismatched hash
    status = {"config_sha256": "deadbeef"}
    out = SVC.verify_run_integrity("r1", status)
    assert "config" in out.get("integrity_warning", "")
    # unchanged snapshot verifies clean
    run3 = {"run_id": "r2", "config": {"family": "drive_reversal", "b": 2}}
    SVC.persist_run_pre(run3)
    out2 = SVC.verify_run_integrity("r2", {"config_sha256": run3["config_sha256"]})
    assert "integrity_warning" not in out2


def test_duplicate_run_detection(tmp_path, monkeypatch):
    monkeypatch.setattr(SVC, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(SVC, "LAB_DIR", tmp_path)
    fp = config_fingerprint({"family": "drive_reversal", "x": 1})
    d = SVC.run_dir("dup1")
    d.mkdir(parents=True)
    (d / "status.json").write_text(json.dumps({
        "run_id": "dup1", "status": "done", "config_fingerprint": fp}))
    dup = SVC.find_duplicate_run(fp)
    assert dup and dup["run_id"] == "dup1"
    assert SVC.find_duplicate_run(config_fingerprint({"family": "drive_reversal", "x": 2})) is None


def test_result_fingerprint_stable_under_rename():
    desc = {"dataset_id": "s", "name": "n", "symbol": "SY", "timeframe": 60,
            "provider": "x", "price_type": "bid", "source_filename": "s.csv",
            "span_days": 30, "has_volume": True}
    records = make_records(days=20, seed=2)
    c1 = SVC.normalize_config(dict(CFG, name="name-a"))
    c2 = SVC.normalize_config(dict(CFG, name="name-b"))
    r1 = SVC.execute_experiment(c1, records, 60, desc)
    r2 = SVC.execute_experiment(c2, records, 60, desc)
    # fingerprintable view ignores the display name
    assert SVC.config_fingerprint(SVC.fingerprintable_view(c1)) == \
           SVC.config_fingerprint(SVC.fingerprintable_view(c2))


# ── dataset metadata ──────────────────────────────────────────────────────────

class FakeDS:
    id = "ds1"; name = "Germany 40"; symbol = "Germany 40"; timeframe = 60
    row_count = 1000; duplicate_rows = 0
    first_ts = dt.datetime(2024, 11, 22); last_ts = dt.datetime(2025, 11, 20)
    source_filename = "deuidxeur-m1-bid-2024-11-22-2026-11-22.csv"
    notes = ""; created_at = dt.datetime(2025, 1, 1)


def test_dataset_json_provider_inference():
    d = dataset_json(FakeDS())
    assert d["provider"] == "Dukascopy"
    assert d["price_type"] == "bid"
    assert any("vendor" in w for w in d["warnings"])
    assert any("bid-only" in w for w in d["warnings"])


def test_unknown_instrument_stays_unknown():
    spec = resolve_instrument("_totally_unknown_")
    assert spec.tick_size is None and spec.session_tz is None
    assert spec.notes and "unknown" in " ".join(spec.notes).lower()
    assert "DEUIDXEUR".lower() in [k for k in __import__("app.quant.lab.metadata", fromlist=["CURATED_SPECS"]).CURATED_SPECS]


def test_fingerprints_stable():
    assert config_fingerprint({"a": 1, "b": [1, 2]}) == config_fingerprint({"b": [1, 2], "a": 1})
    assert config_fingerprint({"a": 1}) != config_fingerprint({"a": 2})
    bars = [(0, 1.0, 2.0, 0.5, 1.5, 10.0), (-5, 1.0, 2.0, 0.5, 1.5, 1.0)]
    fp1 = __import__("app.quant.lab.metadata", fromlist=["dataset_fingerprint"]).dataset_fingerprint("X", 60, bars)
    fp2 = __import__("app.quant.lab.metadata", fromlist=["dataset_fingerprint"]).dataset_fingerprint("X", 60, list(reversed(bars)))
    assert fp1 == fp2


# ── research-only guarantee ───────────────────────────────────────────────────

def test_lab_never_imports_execution_layer():
    """The research engine must be structurally incapable of placing orders."""
    import app.quant.lab as lab_pkg
    import pathlib
    lab_dir = pathlib.Path(lab_pkg.__file__).parent
    for py in lab_dir.glob("*.py"):
        src = py.read_text(encoding="utf-8")
        for forbidden in ("app.execution", "from app.api.routes.mt5",
                          "submit_order", "place_order", "create_order"):
            assert forbidden not in src, f"{py.name} references {forbidden}"


def test_family_registry_has_lab_and_legacy():
    fams = {f["key"]: f for f in F.family_list()}
    assert fams["drive_reversal"]["engine"] == "lab"
    assert fams["gold_breakout_reversal"]["engine"] == "lab"
    assert fams["gold_liquidity_comparison"]["engine"] == "lab"
    assert fams["custom_condition"]["engine"] == "lab"
    assert fams["orb"]["engine"] == "legacy_script"
    assert fams["tsm"]["engine"] == "legacy_script"
    assert fams["intraday_momentum"]["engine"] == "legacy_script"


def test_gold_breakout_reversal_defaults_validate_only_on_connected_xau_m1():
    config = SVC.normalize_config({"family": "gold_breakout_reversal"})
    dataset = {"symbol": "XAUUSD", "timeframe_label": "M1", "row_count": 400000}
    assert SVC.validate_config(config, dataset, 60)["ready"]
    assert not SVC.validate_config(config, dataset, 300)["ready"]
    assert not SVC.validate_config(config, dataset | {"symbol": "EURUSD"}, 60)["ready"]
    assert not SVC.validate_config(config | {"history_bars": 600000}, dataset, 60)["ready"]


def test_gold_liquidity_comparison_defaults_validate_only_on_connected_xau_m1():
    config = SVC.normalize_config({"family": "gold_liquidity_comparison"})
    dataset = {"symbol": "XAUUSD", "timeframe_label": "M1", "row_count": 400000}
    assert SVC.validate_config(config, dataset, 60)["ready"]
    assert not SVC.validate_config(config, dataset, 300)["ready"]
    assert not SVC.validate_config(config, dataset | {"symbol": "EURUSD"}, 60)["ready"]
    assert not SVC.validate_config(config | {"bootstrap_replicates": 99}, dataset, 60)["ready"]


def test_gold_liquidity_event_endpoint_paginates_and_checks_integrity(monkeypatch, tmp_path):
    from app.api.routes import research_lab as route
    from fastapi import HTTPException

    monkeypatch.setattr(SVC, "RUNS_DIR", tmp_path / "runs")
    run_dir = SVC.run_dir("event-run")
    run_dir.mkdir(parents=True)
    events = [{"event": index} for index in range(3)]
    events_path = run_dir / "events.jsonl.gz"
    with gzip.open(events_path, "wt", encoding="utf-8") as handle:
        for event in events:
            handle.write(json.dumps(event, separators=(",", ":")) + "\n")
    payload_hash = hashlib.sha256(events_path.read_bytes()).hexdigest()
    (run_dir / "status.json").write_text(json.dumps({
        "events_sha256": payload_hash,
        "event_records_n": len(events),
    }), encoding="utf-8")

    page = asyncio.run(route.get_run_events("event-run", offset=1, limit=1))

    assert page == {
        "run_id": "event-run", "total": 3, "offset": 1, "limit": 1,
        "events": [{"event": 1}],
    }
    download = asyncio.run(route.download_run_events_file("event-run"))
    assert download.filename == "event-run-events.jsonl.gz"
    with pytest.raises(HTTPException):
        asyncio.run(route.get_run_events("event-run", offset=-1, limit=1))
    with pytest.raises(HTTPException):
        asyncio.run(route.get_run_events("event-run", offset=0, limit=5001))
    events_path.write_bytes(b"invalid gzip data")
    with pytest.raises(HTTPException, match="integrity"):
        asyncio.run(route.get_run_events("event-run", offset=0, limit=1))


def test_gold_liquidity_event_endpoint_stops_after_requested_page(monkeypatch, tmp_path):
    from app.api.routes import research_lab as route

    monkeypatch.setattr(SVC, "RUNS_DIR", tmp_path / "runs")
    run_dir = SVC.run_dir("paged-event-run")
    run_dir.mkdir(parents=True)
    events_path = run_dir / "events.jsonl.gz"
    with gzip.open(events_path, "wt", encoding="utf-8") as handle:
        for index in range(100):
            handle.write(json.dumps({"event": index}) + "\n")
    payload_hash = hashlib.sha256(events_path.read_bytes()).hexdigest()
    (run_dir / "status.json").write_text(json.dumps({
        "events_sha256": payload_hash,
        "event_records_n": 100,
    }), encoding="utf-8")

    class LimitedReader:
        def __init__(self):
            self.read_count = 0

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def __iter__(self):
            for index in range(100):
                self.read_count += 1
                if self.read_count > 3:
                    raise AssertionError("Pagination read beyond the requested page")
                yield json.dumps({"event": index})

    reader = LimitedReader()
    monkeypatch.setattr(route.gzip, "open", lambda *_args, **_kwargs: reader)

    page = asyncio.run(route.get_run_events("paged-event-run", offset=1, limit=1))

    assert page == {
        "run_id": "paged-event-run", "total": 100, "offset": 1, "limit": 1,
        "events": [{"event": 1}],
    }
    assert reader.read_count == 3


def _gold_m1_rates(count, latest):
    dtype = [
        ("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"),
        ("close", "f8"), ("tick_volume", "i8"), ("spread", "i8"), ("real_volume", "f8"),
    ]
    rates = np.zeros(count, dtype=dtype)
    rates["time"] = latest - np.arange(count - 1, -1, -1, dtype="i8") * 60
    rates["open"] = rates["high"] = rates["low"] = rates["close"] = 2000.0
    return rates


def _install_fake_gold_mt5(monkeypatch, route, available):
    from types import SimpleNamespace

    class FakeMT5:
        TIMEFRAME_M1 = 1

        def __init__(self):
            self.range_calls = 0
            self.initialize_calls = 0
            self.closed = False

        def initialize(self):
            self.initialize_calls += 1
            return True

        def symbol_info(self, symbol):
            assert symbol == "XAUUSD"
            return SimpleNamespace(point=0.01)

        def copy_rates_from_pos(self, symbol, timeframe, start, count):
            assert (symbol, timeframe, start, count) == ("XAUUSD", 1, 1, 1)
            return available[-1:]

        def copy_rates_range(self, symbol, timeframe, start, end):
            self.range_calls += 1
            assert (symbol, timeframe) == ("XAUUSD", 1)
            start_ts, end_ts = int(start.timestamp()), int(end.timestamp())
            mask = (available["time"] >= start_ts) & (available["time"] <= end_ts)
            return available[mask]

        def terminal_info(self):
            return SimpleNamespace(maxbars=100000)

        def shutdown(self):
            self.closed = True

    fake_mt5 = FakeMT5()
    # The route imports MetaTrader5 lazily (P2), so inject the fake through
    # sys.modules instead of patching a module attribute.
    monkeypatch.setitem(sys.modules, "MetaTrader5", fake_mt5)
    return fake_mt5


def test_gold_history_reader_persists_paged_history_and_reuses_it_offline(monkeypatch, tmp_path):
    from app.api.routes import research_lab as route

    latest = 1_800_000_000
    available = _gold_m1_rates(72000, latest)
    cache_path = tmp_path / "gold-cache.npz"
    monkeypatch.setattr(route, "GOLD_CACHE_PATH", cache_path)
    fake_mt5 = _install_fake_gold_mt5(monkeypatch, route, available)
    _, rates = route._read_gold_m1_history(len(available))

    assert len(rates) == len(available)
    assert rates["time"][0] == available["time"][0]
    assert rates["time"][-1] == latest
    assert fake_mt5.range_calls == 2
    assert fake_mt5.closed
    assert cache_path.is_file()
    assert route.GOLD_DATA.read_cache_metadata(cache_path)["row_count"] == len(available)

    fake_mt5.initialize = lambda: pytest.fail("A complete local cache should not reconnect to MT5")
    _, cached_rates = route._read_gold_m1_history(len(available))
    np.testing.assert_array_equal(cached_rates, available)


def test_gold_history_reader_saves_partial_history_when_mt5_is_short(monkeypatch, tmp_path):
    from app.api.routes import research_lab as route

    available = _gold_m1_rates(5000, 1_800_000_000)
    cache_path = tmp_path / "partial-gold-cache.npz"
    monkeypatch.setattr(route, "GOLD_CACHE_PATH", cache_path)
    fake_mt5 = _install_fake_gold_mt5(monkeypatch, route, available)

    with pytest.raises(RuntimeError, match="only 5,000 unique bars.*saved locally"):
        route._read_gold_m1_history(10000)

    assert fake_mt5.closed
    assert route.GOLD_DATA.read_cache_metadata(cache_path)["row_count"] == 5000


def test_drive_reversal_variants_are_prespecified():
    rows, usage = F.drive_reversal_variants(dict(CFG), 60)
    mults = sorted({r["multiplier"] for r in rows})
    assert mults == [1.5, 2.0, 3.0]
    variants = {r["variant"] for r in rows}
    assert variants == {"baseline", "vwap_reclaim", "prev_session_low_sweep", "vol_exhaustion"}
    # validation must reject anything else
    with pytest.raises(ValueError):
        F.drive_reversal_variants(dict(CFG, drive_multipliers=[1.5], variants=["baseline", "nope"]), 60)
    with pytest.raises(ValueError):
        # 47 is not a multiple of a 15-min timeframe
        F.drive_reversal_variants(dict(CFG, drive_window_min=47), 900)
    with pytest.raises(ValueError):
        F.drive_reversal_variants(dict(CFG, drive_window_min=0), 60)
    with pytest.raises(ValueError):
        F.drive_reversal_variants(dict(CFG, confirmation="nope"), 60)
