"""Property / verification tests for the GER40 time-series momentum study
(Chan Chapter 6) — backend/tests/ger40_time_series_momentum.py.

Section 12 of the research spec: automated tests for
  1. daily-bar construction (close convention, DST, missing-day flagging),
  2. lookahead prevention (signals never enter at the decision close; future
     data cannot change already-scheduled decisions),
  3. holding-period expiry (exit exactly at the scheduled endpoint day),
  4. cohort accounting (staggered exposure sums <= notional; 1/H per cohort),
  5. cost application (ORB cost model on entry AND exit, per scenario),
  6. decision-time risk inputs (trailing vol never uses the decision day).

Synthetic candles only — no MT5, no real data files, fully deterministic.
Run with the backend venv:  .venv/Scripts/python.exe -m pytest tests/unit/test_ger40_tsm_properties.py -q
"""
from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

BACKEND = Path(__file__).resolve().parents[2]
TESTS = BACKEND / "tests"

_spec = importlib.util.spec_from_file_location(
    "ger40_time_series_momentum_unit", TESTS / "ger40_time_series_momentum.py")
tsm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tsm)

TZ = tsm.TZ


# ── synthetic-data helpers ────────────────────────────────────────────────────

def _m1_frame(dates, minute_mods, prices):
    """Build the M1 frame shape the study's loaders produce.

    prices: list of close prices per bar (open=high=low=close for simplicity).
    Dates: strings or datetime.date objects (Europe/Berlin local dates).
    minute_mods: minutes-of-day (Berlin) per bar.
    """
    rows = []
    ts_counter = 0
    for date, mod, price in zip(dates, minute_mods, prices):
        # a bar whose Berlin minute-of-day is `mod` on the given local date
        # (DST-safe: timestamp is derived from the Berlin wall clock)
        ts = pd.Timestamp(year=int(date[:4]), month=int(date[5:7]), day=int(date[8:10]),
                          tz=TZ) + pd.Timedelta(minutes=int(mod))
        rows.append({"ns": int(ts.tz_convert("UTC").value), "mod": int(mod), "px": float(price)})
        ts_counter += 1
    df = pd.DataFrame(rows)
    df["ts"] = pd.to_datetime(df["ns"], unit="ns", utc=True)
    df["bt"] = df["ts"].dt.tz_convert(TZ)
    df["open"] = df["high"] = df["low"] = df["close"] = df["px"]
    df["tick_volume"] = 100.0
    df["date"] = df["bt"].dt.date
    df = df.sort_values("ns").reset_index(drop=True)
    return df


def _dates(n, start="2025-01-01"):
    """n consecutive weekday labels 'YYYY-MM-DD'."""
    out = []
    cur = pd.Timestamp(start)
    while len(out) < n:
        if cur.dayofweek < 5:
            out.append(str(cur.date()))
        cur += pd.Timedelta(days=1)
    return out


def _flat_daily(n=300, seed=7, start=20000.0, drift=0.0, open_gap=0.0):
    """A synthetic daily frame with the study's exact column contract."""
    rng = np.random.default_rng(seed)
    rets = rng.normal(drift, 0.01, n)
    close = start * np.cumprod(1.0 + rets)
    open_ = open_gap + close * (1.0 + rng.normal(0, 0.0005, n))
    df = pd.DataFrame({"open_px": open_, "close_px": close,
                       "prev_close_px": np.r_[np.nan, close[:-1]]},
                      index=pd.Index(_dates(n), name="date"))
    df["ret"] = df["close_px"].pct_change()
    df["log_ret"] = np.log(df["close_px"]).diff()
    return df


# ── 1. daily-bar construction ─────────────────────────────────────────────────

class TestDailyBarConstruction:
    def _mk(self):
        # two fully specified sessions + one missing session; the first day's
        # last bar before 17:30 is 17:29, and stray bars after 17:30 exist
        d1, d2, d4 = "2025-03-27", "2025-03-28", "2025-03-31"   # DST: 30.03.2025
        mods1 = [0, 60, 17 * 60 + 29, 17 * 60 + 30, 20 * 60 + 30]
        prices1 = [100.0, 101.0, 102.0, 103.0, 104.0]     # close must be 103
        mods2 = [0, 17 * 60 + 30]
        prices2 = [200.0, 210.0]                          # close 210 (17:30 inclusive)
        mods4 = [0, 17 * 60 + 30]
        prices4 = [300.0, 310.0]
        dates = [d1] * 5 + [d2] * 2 + [d4] * 2
        mods = mods1 + mods2 + mods4
        prices = prices1 + prices2 + prices4
        return _m1_frame(dates, mods, prices), [d1, d2, d4]

    def test_close_convention_last_valid_bar_at_or_before_1730(self):
        m1, ok = self._mk()
        daily = tsm.build_daily(m1, ok)
        # the 17:30 bar is the LAST bar at-or-before 17:30 (inclusive
        # convention, predeclared); the 20:30 bar must be ignored
        assert daily.loc["2025-03-27", "close_px"] == 103.0
        # bars at exactly 17:30 are eligible ("at or before")
        assert daily.loc["2025-03-28", "close_px"] == 210.0
        # open = first bar's open, untouched by later bars
        assert daily.loc["2025-03-27", "open_px"] == 100.0

    def test_dst_transition_day_handled_in_local_time(self):
        m1, ok = self._mk()
        daily = tsm.build_daily(m1, ok)
        # 17:30 Berlin on the DST-change Monday 2025-03-31: CEST side is 15:30
        # UTC; if a naive UTC 17:30 cutoff were used the last UTC<=17:30 bar of
        # a CET/CEST-mixed frame would differ. The local convention via `mod`
        # (which the frame derives from the tz-aware Berlin timestamp) must
        # select the intended bar:
        assert daily.loc["2025-03-31", "close_ts_utc"].startswith(
            str(pd.Timestamp("2025-03-31 17:30", tz=TZ).tz_convert("UTC"))[:19])
        # and 17:30 Berlin on 2025-03-27 (CET, UTC+1) is 16:30 UTC
        assert daily.loc["2025-03-27", "close_ts_utc"].startswith("2025-03-27 16:30")
        # ... while on 2025-03-31 (CEST, UTC+2) it is 15:30 UTC
        assert daily.loc["2025-03-31", "close_ts_utc"].startswith("2025-03-31 15:30")

    def test_day_with_no_bars_is_flagged_not_substituted(self):
        m1, ok = self._mk()
        m1 = m1[m1["date"] != pd.Timestamp("2025-03-28").date()].reset_index(drop=True)
        daily = tsm.build_daily(m1, ok)
        row28 = daily.loc["2025-03-28"]
        assert row28["flags"] == "no_bars" or row28["flags"] == "no_close_before_eod" \
            or pd.isna(row28["close_px"]) or row28["close_px"] in (None, np.nan)
        assert pd.isna(row28["close_px"])
        # remaining days keep exact values: NO interpolation, ever
        assert daily.loc["2025-03-31", "close_px"] == 310.0

    def test_thin_day_flags(self):
        m1, ok = self._mk()
        daily = tsm.build_daily(m1, ok)
        # 1-2 bar days are thin by the study's rule (< 1200 bars)
        assert "thin_day" in str(daily.loc["2025-03-28", "flags"])
        assert "thin_day" in str(daily.loc["2025-03-31", "flags"])

    def test_returns_are_simple_and_log(self):
        df = _flat_daily(n=30, seed=3)
        r = df["close_px"].iloc[1] / df["close_px"].iloc[0] - 1.0
        assert np.isclose(df["ret"].iloc[1], r)
        assert np.isclose(df["log_ret"].iloc[1], math.log(1.0 + r))


# ── 2. lookahead prevention ───────────────────────────────────────────────────

class TestLookaheadPrevention:
    def test_entry_is_next_day_open_never_decision_close(self):
        daily = _flat_daily()
        trades, day_pos = tsm.simulate(daily, lookback=5, holding=5,
                                       accounting="staggered_cohort")
        for t in trades:
            assert t["entry_i"] == t["signal_i"] + 1
            assert t["entry_px"] == float(daily["open_px"].iloc[t["signal_i"] + 1])
            assert t["entry_px"] != float(daily["close_px"].iloc[t["signal_i"]])

    def test_future_price_changes_do_not_change_past_decisions(self):
        """Corrupt all prices after day 100: every trade whose SIGNAL and ENTRY
        and EXIT all fall at or before day 100 must be byte-identical, and so
        must the day_pos map on days <= 100."""
        daily_a = _flat_daily(n=300, seed=11)
        daily_b = daily_a.copy()
        daily_b.iloc[101:, :] = daily_b.iloc[101:, :] * 1.5        # massive shock
        ta, _ = tsm.simulate(daily_a, lookback=5, holding=5)
        tb, pb = tsm.simulate(daily_b, lookback=5, holding=5)
        a_early = [t for t in ta if t["exit_i"] <= 100]
        b_early = [t for t in tb if t["exit_i"] <= 100]
        assert len(a_early) == len(b_early)
        for x, y in zip(a_early, b_early):
            for k in ("signal_i", "entry_i", "exit_i", "direction",
                      "entry_px", "exit_px", "past_return"):
                assert x[k] == y[k], (k, x[k], y[k])
        # day positions on days <= 100 identical: no future leakage into
        # historical exposure
        _, pa = tsm.simulate(daily_a, lookback=5, holding=5)
        _, pb = tsm.simulate(daily_b, lookback=5, holding=5)
        early_a = {k: v for k, v in pa.items() if k <= 100}
        early_b = {k: v for k, v in pb.items() if k <= 100}
        assert early_a == early_b

    def test_signal_fresh_data_only(self):
        """trailing_vol must never see the decision day's own return."""
        daily = _flat_daily(n=120, seed=5)
        i = 60
        v1 = tsm.trailing_vol(daily, i)
        daily_fut = daily.copy()
        # perturb the DECISION day's return — must not change the trailing vol
        daily_fut.iloc[i, daily_fut.columns.get_loc("ret")] = 0.5
        v2 = tsm.trailing_vol(daily_fut, i)
        assert v1 == v2
        # ...but a change in a strictly-PRIOR day must change it
        daily_pri = daily.copy()
        daily_pri.iloc[i - 1, daily_pri.columns.get_loc("ret")] = 0.5
        v3 = tsm.trailing_vol(daily_pri, i)
        assert v3 != v1

    def test_experiment_a_sampling_no_window_overlap(self):
        """Non-overlapping pivots: stride = max(L, H) => past windows and future
        windows each pairwise-disjoint, and past/future never intersect."""
        daily = _flat_daily(n=400, seed=2)
        res = tsm.experiment_a(daily, cohort={})
        pair = next(p for p in res["pairs"] if p["lookback"] == 5 and p["holding"] == 5)
        assert pair["non_overlapping"]["sampling"] == "non_overlapping_stride5"
        assert pair["overlapping"]["sampling"] == "overlapping_rolling_stride1"
        assert pair["overlapping"]["n_independent"] >= pair["non_overlapping"]["n_independent"]
        # the sampling warning is carried on the overlapping row
        assert "OVERSTATES" in pair["overlapping"]["warning"]


# ── 3. holding-period expiry ──────────────────────────────────────────────────

class TestHoldingExpiry:
    @pytest.mark.parametrize("H", [5, 10, 20])
    def test_exit_at_scheduled_endpoint(self, H):
        daily = _flat_daily(n=400, seed=13)
        trades, _ = tsm.simulate(daily, lookback=10, holding=H,
                                 accounting="staggered_cohort")
        for t in trades:
            assert t["exit_i"] == t["entry_i"] + H - 1      # H exposure days
            assert t["exit_px"] == float(daily["close_px"].iloc[t["exit_i"]])
            # exit day and entry day match the trade record dates
            assert t["entry_date"] == str(daily.index[t["entry_i"]])
            assert t["exit_date"] == str(daily.index[t["exit_i"]])

    def test_single_position_never_overlaps_itself(self):
        daily = _flat_daily(n=400, seed=17)
        trades, _ = tsm.simulate(daily, lookback=5, holding=5,
                                 accounting="single_position")
        for prev, nxt in zip(trades, trades[1:]):
            assert nxt["signal_i"] >= prev["exit_i"], \
                "single-position accounting started a new signal before the prior close"


# ── 4. cohort accounting ──────────────────────────────────────────────────────

class TestCohortAccounting:
    @pytest.mark.parametrize("H", [5, 10, 20])
    def test_staggered_total_exposure_capped_at_one(self, H):
        daily = _flat_daily(n=400, seed=19, drift=0.002)   # persistent up-drift
        _, day_pos = tsm.simulate(daily, lookback=5, holding=H,
                                  accounting="staggered_cohort")
        assert day_pos, "drifted series must produce trades"
        assert max(abs(v) for v in day_pos.values()) <= 1.0 + 1e-9

    @pytest.mark.parametrize("H", [5, 10, 20])
    def test_steady_state_exposure_equals_full_notional(self, H):
        """After H same-direction days, H cohorts x 1/H = 100% exposure."""
        up = 20000.0 * np.cumprod(1.0 + np.full(300, 0.005))
        df = pd.DataFrame({"open_px": up * 0.999, "close_px": up,
                           "prev_close_px": np.r_[np.nan, up[:-1]]},
                          index=pd.Index(_dates(300), name="date"))
        df["ret"] = df["close_px"].pct_change()
        df["log_ret"] = np.log(df["close_px"]).diff()
        _, day_pos = tsm.simulate(df, lookback=5, holding=H,
                                  accounting="staggered_cohort")
        steady = [v for i, v in sorted(day_pos.items())
                  if 5 + H + 2 < i < 295 - H]   # exclude warm-up and run-off tail
        assert steady, "persistent up-trend must fill every cohort"
        assert all(abs(v - 1.0) < 1e-12 for v in steady)

    def test_risk_normalized_cohort_keeps_cap(self):
        daily = _flat_daily(n=400, seed=19, drift=0.002)
        _, pos_capped = tsm.simulate(daily, lookback=5, holding=5,
                                     accounting="staggered_cohort", vol_norm=True)
        assert pos_capped
        assert max(abs(v) for v in pos_capped.values()) <= tsm.EXPOSURE_CAP + 1e-9

    def test_cohort_exposure_formulas(self):
        f = 1.0 / 10
        assert tsm.cohort_exposure(None, False, 10) == f
        assert tsm.cohort_exposure(None, True, 10) == f     # no vol history -> equal fallback
        # calm market (ann vol under floor): floored at VOL_FLOOR_ANN
        tiny = 0.001 / math.sqrt(tsm.ANN)                    # 0.1% ann
        e_floor = tsm.cohort_exposure(tiny, True, 10)
        expected = min(tsm.TARGET_ANN_VOL / tsm.VOL_FLOOR_ANN, tsm.EXPOSURE_CAP) / 10
        assert math.isclose(e_floor, expected)
        # very volatile market: exposure shrinks toward target
        big = 0.50 / math.sqrt(tsm.ANN)                      # 50% ann
        e_hi = tsm.cohort_exposure(big, True, 10)
        assert e_hi < e_floor
        assert math.isclose(e_hi, tsm.TARGET_ANN_VOL / 0.50 / 10)


# ── 5. cost application ───────────────────────────────────────────────────────

class TestCostApplication:
    def test_cost_model_formula_matches_orb_family(self):
        assert tsm.cost_pts_roundtrip(0.0) == pytest.approx(0.02)
        assert tsm.cost_pts_roundtrip(2.5) == pytest.approx(2.52)
        assert tsm.cost_pts_roundtrip(8.8) == pytest.approx(8.82)
        assert tsm.cost_pts_roundtrip(12.0) == pytest.approx(12.02)
        assert tsm.cost_pts_roundtrip(15.0) == pytest.approx(15.02)

    def test_costs_hit_entry_and_exit_fill(self):
        """A round-tripping trade in an upside-priced series: net loss must be
        exactly the round-trip cost (entry AND exit), scaled by 1/entry and the
        cohort exposure."""
        n = 60
        closes = np.full(n, 100.0)
        closes[:6] = np.array([90, 91, 92, 93, 94, 95.0])    # upward lookback
        df = pd.DataFrame({"open_px": closes, "close_px": closes,
                           "prev_close_px": np.r_[np.nan, closes[:-1]]},
                          index=pd.Index(_dates(n), name="date"))
        df["ret"] = df["close_px"].pct_change()
        df["log_ret"] = np.log(df["close_px"]).diff()
        trades, _ = tsm.simulate(df, lookback=5, holding=5,
                                 accounting="staggered_cohort")
        flat_trades = [t for t in trades if t["entry_px"] == t["exit_px"]]
        assert flat_trades, "flat tail must produce round-tripping trades"
        rt = tsm.cost_pts_roundtrip(2.5)                    # optimistic
        for t in flat_trades:
            _, tsums = tsm.account(df, [t], range(n), "optimistic")
            s = tsums[0]
            exp_cost = t["exposure"] * rt / t["entry_px"] * 100
            assert s["cost_pct"] == pytest.approx(exp_cost, abs=1e-4)
            assert s["gross_pct"] == 0.0
            assert s["net_pct"] == pytest.approx(-exp_cost, abs=1e-4)

    def test_zero_scenario_is_free_by_construction(self):
        daily = _flat_daily(n=400, seed=19, drift=0.002)
        trades, _ = tsm.simulate(daily, lookback=5, holding=5)
        _, sums0 = tsm.account(daily, trades, range(len(daily)), "zero")
        _, sumso = tsm.account(daily, trades, range(len(daily)), "optimistic")
        net0 = np.sum([s["net_pct"] for s in sums0])
        neto = np.sum([s["net_pct"] for s in sumso])
        assert neto <= net0 + 1e-9, "costs must never improve the result"
        assert neto < net0                                   # and here strictly worsen it

    def test_scenarios_monotone(self):
        daily = _flat_daily(n=400, seed=19, drift=0.002)
        trades, _ = tsm.simulate(daily, lookback=10, holding=5)
        nets = []
        for sc in ("zero", "optimistic", "snapshot", "stressed", "pessimistic"):
            _, sums = tsm.account(daily, trades, range(len(daily)), sc)
            nets.append(np.sum([s["net_pct"] for s in sums]))
        assert all(a >= b - 1e-9 for a, b in zip(nets, nets[1:]))


# ── 6. metrics sanity ─────────────────────────────────────────────────────────

def test_metrics_block_contract():
    daily = _flat_daily(n=400, seed=19, drift=0.002)
    trades, day_pos = tsm.simulate(daily, lookback=5, holding=5)
    seg = list(range(len(daily)))
    m = tsm.metrics(daily, trades, day_pos, {}, seg, "snapshot", "B1_x", 5,
                    "staggered_cohort")
    for k in ("n_trades", "expectancy_R", "profit_factor", "max_drawdown_pct",
              "sharpe_daily_annualized", "sortino_daily_annualized", "win_rate",
              "avg_winner_pct", "avg_loser_pct", "long_net_pct", "short_net_pct",
              "exposure_avg_notional", "turnover_cohorts_per_year",
              "pct_time_in_market", "concentration_top1_day_share",
              "concentration_top1_trade_share", "expectancy_R_unit"):
        assert k in m, k
    assert -1.0 - 1e-9 <= m["win_rate"] <= 1.0 + 1e-9
    assert "trailing_20-day" in m["expectancy_R_unit"]
    assert "sqrt(H)" in m["expectancy_R_unit"]


def test_risk_unit_is_decision_time_horizon_vol():
    """1R must equal the trailing decision-time std x sqrt(H) — documented."""
    daily = _flat_daily(n=400, seed=19, drift=0.002)
    trades, day_pos = tsm.simulate(daily, lookback=5, holding=5)
    # a trade whose signal days precede at least 10 finite daily returns carries
    # a decision-time vol; early cohorts fall back to the equal-notional exposure
    t = next(t for t in trades if t["signal_i"] >= 25 and t["sigma_at_signal"] is not None)
    sigma = t["sigma_at_signal"]
    assert sigma is not None
    # recompute independently from strictly-pre-decision returns
    r = daily["ret"].to_numpy(float)
    ref = float(np.std(r[t["signal_i"] - 20:t["signal_i"]], ddof=1))
    assert math.isclose(sigma, ref, rel_tol=1e-9)


class TestRecordsContract:
    """Regression: API-route records are (epoch_seconds, o, h, l, c, v) — the
    converter must NOT interpret int64 as nanoseconds (pandas default), which
    silently collapses everything to 1970 minute 28."""

    def _strings(self):
        base = pd.Timestamp("2025-03-10 07:00:00")   # naive-UTC, like the store
        mods = [0, 1, 2, 3, 721, 722, 723]
        rows, epoch0 = [], int(pd.Timestamp("2000-01-01", tz="UTC").timestamp())
        for m in mods:
            t = base + pd.Timedelta(minutes=m)
            epoch = int(t.tz_localize("UTC").timestamp())
            rows.append((epoch, 20000.0 + m, 20001.0 + m, 19999.0 + m,
                         20000.5 + m, 10))
        return rows

    def test_epoch_seconds_match_store_strings(self):
        recs = self._strings()
        m1_s, dup_s = tsm.m1_from_records(recs)                     # epoch ints
        strs = [(pd.Timestamp(t, unit="s", tz="UTC").tz_convert(None).isoformat(" "),
                 o, h, l, c, v) for t, o, h, l, c, v in recs]
        m1_i, dup_i = tsm.m1_from_records(strs)                     # store strings
        assert dup_s == 0 and dup_i == 0
        assert len(m1_s) == len(m1_i) == 7
        assert (m1_s["ns"].to_numpy() == m1_i["ns"].to_numpy()).all()
        assert list(m1_s["date"]) == [d for d in m1_i["date"]]
        # and the dates are Berlin 2025-03-10, not 1970-01-01
        assert all(str(d) == "2025-03-10" for d in m1_s["date"])
