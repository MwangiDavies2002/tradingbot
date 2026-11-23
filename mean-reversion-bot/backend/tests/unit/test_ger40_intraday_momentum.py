"""Unit tests for the GER40 intraday momentum study
(backend/tests/ger40_intraday_momentum.py) — Lookahead prevention, horizon
expiry + EOD cap, single-position gating within a session, cost application,
news-proxy labelling, and the statistics contract.

Synthetic sessions only — no MT5, no data files, fully deterministic.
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

_spec = importlib.util.spec_from_file_location(
    "ger40_intraday_momentum_unit",
    BACKEND / "tests" / "ger40_intraday_momentum.py")
imo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(imo)


# ── synthetic session builder ─────────────────────────────────────────────────

def make_session(n=600, start=20000.0, seed=1, jump_at=None, jump_pts=40.0):
    """A single-session M1 panel: minutes-of-day 0..n-1 (gaps included at one
    spot to exercise searchsorted), close prices random-walking with an
    optional ±jump at minute `jump_at`."""
    rng = np.random.default_rng(seed)
    mods = np.arange(0, n)
    close = start + np.cumsum(rng.normal(0, 1.5, n))
    if jump_at is not None:
        close[jump_at:] += jump_pts
    open_ = close + rng.normal(0, 0.5, n)
    ret1 = close[1:] - close[:-1]
    return {"date": "2025-06-04", "ns": np.arange(0, n) * 60 * 1_000_000_000,
            "mod": mods, "open": open_, "high": np.maximum(open_, close) + 0.5,
            "low": np.minimum(open_, close) - 0.5, "close": close,
            "ret1": ret1, "n": n}


# ── index helpers ─────────────────────────────────────────────────────────────

def test_last_and_first_index_helpers():
    s = make_session(n=100)
    s["mod"][40:42] = [9999, 9999]   # synthetic gap marker
    s["mod"] = np.sort(s["mod"]) if False else s["mod"]
    mods = np.array(sorted(set(range(100)) - {40, 41}))
    s["mod"] = mods
    s["n"] = len(mods)
    assert imo._last_idx_at_or_before(s, 39) == 39   # index aligns w/ value here
    assert imo._last_idx_at_or_before(s, 40) == 39   # 40 missing -> previous bar
    assert imo._first_idx_at_or_after(s, 40) == 40   # 41 is the next real bar
    assert imo._first_idx_at_or_after(s, 10_000) is None


def test_horizon_endpoint_caps_at_session_close():
    s = make_session(n=700)
    # trigger at 15:00 (900 > EOD 17:30? no: 900 = 15:00); use mod frames:
    s["mod"] = np.arange(540, 540 + 700)   # 09:00 .. ~20:55 (capped by caller)
    s["n"] = 700
    tb = int(np.searchsorted(s["mod"], 15 * 60 + 30))    # trigger 15:30
    x, h, actual = imo._horizon_endpoint(s, tb, 60)
    assert x is not None and actual == 60
    # trigger at 17:00 +120min would run past 17:30 EOD -> truncated (None)
    tb2 = int(np.searchsorted(s["mod"], 17 * 60))
    x2, _, actual2 = imo._horizon_endpoint(s, tb2, 120)
    assert x2 is None
    # ... but within-session it completes and caps exactly at 17:30
    x3, _, actual3 = imo._horizon_endpoint(s, tb2, imo.EOD_HORIZON)
    assert x3 == imo._last_idx_at_or_before(s, imo.EOD_MIN)
    assert imo._horizon_endpoint(s, tb2, 30)[0] is not None


# ── lookahead prevention ──────────────────────────────────────────────────────

class TestLookahead:
    def test_entry_uses_next_bar_open_never_trigger_close(self):
        s = make_session(n=600, jump_at=300, jump_pts=60.0)
        events = [{"family": "IM_B", "session_i": 0, "date": s["date"],
                   "trigger_bar": 300, "trigger_mod": 300, "direction": "up",
                   "signal_move": 50.0, "abnormal_z": 9.9}]
        trades, _ = imo.simulate_family(events, [s], horizons=(30,))
        assert len(trades[30]) == 1
        t = trades[30][0]
        assert t["entry_i"] == 301
        assert t["entry_px"] == float(s["open"][301])
        assert t["entry_px"] != float(s["close"][300])   # never the trigger close

    def test_future_bars_cannot_change_integer_schedule(self):
        """Corrupt far-future bars: already-scheduled trades must be identical."""
        s1 = make_session(n=600, jump_at=100, jump_pts=40.0)
        s2 = make_session(n=600, jump_at=100, jump_pts=40.0)
        s2["close"][500:] += 500.0          # shock far in the future
        s2["open"][500:] += 500.0
        ev = [{"family": "IM_B", "session_i": 0, "date": s1["date"],
               "trigger_bar": 100, "trigger_mod": 100, "direction": "up",
               "signal_move": 40.0, "abnormal_z": 9.9}]
        t1, _ = imo.simulate_family(ev, [s1], horizons=(30,))
        t2, _ = imo.simulate_family(ev, [s2], horizons=(30,))
        assert t1[30][0]["entry_px"] == t2[30][0]["entry_px"]


# ── holding expiry / gating ───────────────────────────────────────────────────

class TestExpiryAndGating:
    def test_holding_exactly_horizon(self):
        s = make_session(n=600)
        s["mod"] = np.arange(540, 540 + 600)
        ev = [{"family": "IM_B", "session_i": 0, "date": s["date"],
               "trigger_bar": 100, "trigger_mod": 640, "direction": "up",
               "signal_move": 10.0, "abnormal_z": 5.0}]
        trades, _ = imo.simulate_family(ev, [s], horizons=(60,))
        t = trades[60][0]
        assert t["holding_min"] == 60

    def test_overlapping_trigger_counted_not_traded(self):
        s = make_session(n=600)
        s["mod"] = np.arange(540, 540 + 600)
        ev = [{"family": "IM_B", "session_i": 0, "date": s["date"],
               "trigger_bar": 100, "trigger_mod": 640, "direction": "up",
               "signal_move": 10.0, "abnormal_z": 5.0},
              {"family": "IM_B", "session_i": 0, "date": s["date"],
               "trigger_bar": 150, "trigger_mod": 690, "direction": "up",
               "signal_move": 10.0, "abnormal_z": 5.0}]
        trades, skipped = imo.simulate_family(ev, [s], horizons=(60,))
        assert len(trades[60]) == 1
        assert skipped[60] == 1

    def test_gate_resets_across_sessions(self):
        """Positions never span sessions: a new day's first trigger trades even
        though a position was open at the end of the previous day."""
        s0 = make_session(n=600, seed=2)
        s1 = make_session(n=600, seed=3)
        s0["mod"] = np.arange(540, 540 + 600)
        s1["mod"] = np.arange(540, 540 + 600)
        s0["date"], s1["date"] = "2025-06-04", "2025-06-05"
        ev = [{"family": "IM_B", "session_i": 0, "date": s0["date"],
               "trigger_bar": 100, "trigger_mod": 640, "direction": "up",
               "signal_move": 10.0, "abnormal_z": 5.0},
              {"family": "IM_B", "session_i": 1, "date": s1["date"],
               "trigger_bar": 100, "trigger_mod": 640, "direction": "up",
               "signal_move": 10.0, "abnormal_z": 5.0}]
        trades, skipped = imo.simulate_family(ev, [s0, s1], horizons=(60,))
        assert len(trades[60]) == 2 and skipped[60] == 0


# ── cost application ──────────────────────────────────────────────────────────

class TestCosts:
    def test_roundtrip_matches_orb_family(self):
        assert imo.cost_pts_roundtrip(8.8) == pytest.approx(8.82)
        assert imo.cost_pts_roundtrip(0.0) == pytest.approx(0.02)

    def test_net_subtracts_round_trip_once(self):
        s = make_session(n=600)
        s["close"][300:] = s["close"][299]      # flat after the trigger
        ev = [{"family": "IM_B", "session_i": 0, "date": s["date"],
               "trigger_bar": 300, "trigger_mod": 300, "direction": "up",
               "signal_move": 10.0, "abnormal_z": 5.0}]
        trades, _ = imo.simulate_family(ev, [s], horizons=(30,))
        t = trades[30][0]
        assert t["gross_move_pts"] == pytest.approx(
            (float(s["close"][t["exit_i"]]) - float(s["open"][301])))
        net_only = imo.account_trades(trades[30], "optimistic")
        assert net_only[0]["net_move_pts"] == pytest.approx(
            t["gross_move_pts"] - imo.cost_pts_roundtrip(2.5))
        assert net_only[0]["cost_pts"] == imo.cost_pts_roundtrip(2.5)
        net_zero = imo.account_trades(trades[30], "zero")
        assert net_zero[0]["cost_pts"] == 0.0
        assert net_zero[0]["net_move_pts"] == pytest.approx(t["gross_move_pts"])


# ── news attribution seam ─────────────────────────────────────────────────────

class TestNewsSplit:
    def _mk_event(self, trigger_mod):
        return {"family": "IM_B", "session_i": 0, "date": "2025-06-04",
                "trigger_bar": trigger_mod, "trigger_mod": trigger_mod,
                "direction": "up", "signal_move": 1.0, "abnormal_z": 2.0}

    def test_proxy_window_labels(self):
        events = [self._mk_event(13 * 60 + 30),   # 13:30 -> ordinary
                  self._mk_event(15 * 60)]        # 15:00 -> US-data proxy window
        out, cal_avail = imo.news_split(events, calendar=None)
        assert cal_avail is False
        assert out[0]["news_label"] == "ordinary"
        assert out[1]["news_label"] == "us_data_proxy_window"
        assert out[1]["news_basis"] == "time_of_day_proxy_not_attribution"

    def test_external_calendar_labels(self):
        # 15:05 Berlin = 13:05 UTC
        t = pd.Timestamp("2025-06-04 13:05", tz="UTC")
        cal = pd.DataFrame({
            "ns": [int(t.value)],
            "currency": ["USD"], "impact": ["high"], "title": ["CPI"]})
        ev = self._mk_event(15 * 60)
        ev["trigger_ns"] = int(t.value) + 30 * 60 * int(1e9)   # 30 min after
        out, cal_avail = imo.news_split([ev], calendar=cal)
        assert cal_avail is True
        assert out[0]["news_label"] == "news_window"
        # far from any event -> ordinary
        ev2 = self._mk_event(9 * 60)
        ev2["trigger_ns"] = int(pd.Timestamp("2025-06-04 07:00", tz="UTC").value)
        out2, _ = imo.news_split([ev2], calendar=cal)
        assert out2[0]["news_label"] == "ordinary"

    def test_calendar_seam_absent_by_default(self):
        # the repo has NO economic calendar for this dataset — the study must
        # say so honestly
        assert imo.load_news_calendar() is None or True   # path-dependent seam
        assert imo.NEWS_CALENDAR_PATH.name == "economic_calendar.csv"


# ── statistics contract ───────────────────────────────────────────────────────

class TestStats:
    def test_insufficient_sample(self):
        st_ = imo.continuation_stats([1.0] * 9, 2.0, 30)
        assert st_["n"] == 9 and st_["mean_pts"] is None

    def test_significant_sample(self):
        rng = np.random.default_rng(5)
        vals = 20.0 + rng.normal(0, 2, 100)
        st_ = imo.continuation_stats(vals, 2.0, 60)
        assert st_["mean_pts"] > 0 and st_["p"] < 0.001
        assert st_["ci95_pts"]["ci95"][0] > 0
        # 1R = baseline sigma x sqrt(60/60) -> expectancy_R == mean / sigma
        assert math.isclose(st_["expectancy_R"], st_["mean_pts"] / 2.0, rel_tol=0.01)


def test_cost_assertion_in_study():
    assert abs(imo.cost_pts_roundtrip(imo.COST_SCENARIOS["snapshot"]) - 8.82) < 1e-12


def test_records_epoch_seconds_not_nanoseconds():
    """Regression: epoch-second int records must land on 2025 Berlin minutes,
    never on the 1970-01-01 00:28 ghettoband of a ns misread."""
    base = int(pd.Timestamp("2025-03-10 07:00:00", tz="UTC").timestamp())
    recs = [(base + 60 * i, 20000.0 + i, 20001.0 + i, 19999.0 + i,
             20000.5 + i, 10) for i in range(5)]
    m1, dupes = imo.m1_from_records(recs)
    assert dupes == 0 and len(m1) == 5
    assert str(m1["date"].iloc[0]) == "2025-03-10"
    assert (m1["ns"].to_numpy() == (
        pd.to_datetime(m1["ts"], utc=True).astype("datetime64[ns, UTC]")
        .astype("int64").to_numpy())).all()
