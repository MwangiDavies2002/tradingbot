"""Experiment 005 automated tests.

Covers: event classification, consensus integrity, timestamp alignment
(including the event-minute candle exclusion regression), no look-ahead
bias, surprise calculations, cross-asset confirmation, missing data,
trading simulation (SL/TP/costs), dollar P/L, persistence with unique run
ids, and API integration.
"""

from datetime import datetime

import pytest

from app.cross_asset_macro.research.exp005 import classification as clf
from app.cross_asset_macro.research.exp005 import config as cfg
from app.cross_asset_macro.research.exp005 import surprise as sup
from app.cross_asset_macro.research.exp005 import alignment as align
from app.cross_asset_macro.research.exp005 import confirmation as conf
from app.cross_asset_macro.research.exp005 import simulation as sim
from app.cross_asset_macro.research.exp005 import statistics as stats
from app.cross_asset_macro.research.exp005 import data_import as di


def _mk(ts_opens, opens, highs, lows, closes):
    return {"ts": [datetime.fromisoformat(t) for t in ts_opens],
            "open": opens, "high": highs, "low": lows, "close": closes}


# ── event classification ─────────────────────────────────────────────────────

def test_classify_cpi_headline():
    c = clf.classify_event("US CPI headline YoY")
    assert c.family == "CPI"
    assert "CPI" in c.component


def test_fomc_components_are_separate():
    # Decision, statement and press conference classify as separate components.
    d = clf.classify_event("FOMC rate decision")
    st = clf.classify_event("FOMC statement")
    pc = clf.classify_event("FOMC press conference")
    assert d.component == "FOMC_DECISION"
    assert st.component == "FOMC_STATEMENT"
    assert pc.component == "FOMC_PRESS_CONFERENCE"
    assert all(x.family == "FOMC" for x in (d, st, pc))


def test_fomc_tone_documented_rule():
    # Tone comes from the announced decision only, never from gold's move.
    assert clf.fomc_tone("HIKE", 25) == "HAWKISH"
    assert clf.fomc_tone("CUT", -25) == "DOVISH"
    assert clf.fomc_tone("HOLD", 0) == "NEUTRAL"


def test_fomc_schedule_loads_and_converts_et_to_utc():
    rows = di.load_fomc_schedule()
    assert len(rows) == 25
    for r in rows:
        # 14:00 ET is 18:00 UTC (EDT) or 19:00 UTC (EST)
        assert r["decision_time_utc"].hour in (18, 19)


# ── consensus integrity ──────────────────────────────────────────────────────

def test_surprise_eligible_requires_documented_source():
    ok, reason = sup.surprise_eligible(7.0, 7.0, "reviewed_csv")
    assert ok
    ok, reason = sup.surprise_eligible(7.0, None, "reviewed_csv")
    assert not ok and reason == "missing_actual_or_forecast"
    ok, reason = sup.surprise_eligible(7.0, 7.0, None)
    assert not ok and reason == "consensus_source_undocumented"


def test_nfp_never_substitutes_fred_actual_for_consensus():
    ok, reason = sup.surprise_eligible(200.0, 200.0, "fred_actual_only")
    assert not ok
    assert reason == "consensus_source_is_actuals_not_consensus"


# ── surprise calculations ────────────────────────────────────────────────────

def test_raw_surprise_sign():
    assert sup.raw_surprise(7.0, 6.5) == pytest.approx(0.5)
    assert sup.raw_surprise(6.0, 6.5) == pytest.approx(-0.5)
    assert sup.raw_surprise(7.0, None) is None


def test_standardized_surprises_use_past_only():
    # Expanding past-only z-score: the outlier itself must not dampen its
    # own z-score, and future events must not affect earlier ones.
    s = [1.0, 2.0, 1.0, 2.0, 1.0, 2.0, 10.0]
    stds = sup.standardized_surprises(s)
    assert stds[0] is None and stds[1] is None  # insufficient history
    assert stds[-1] > 2                          # outlier relative to PAST only
    # changing the LAST event must not change earlier z-scores
    stds2 = sup.standardized_surprises(s[:-1] + [1.5])
    assert stds2[:-1] == stds[:-1]


# ── timestamp alignment / no look-ahead ──────────────────────────────────────

def test_pre_event_reference_excludes_event_minute_candle():
    # 13:30 release; M1 candles stamped by OPEN time. The 13:30 candle closes
    # at 13:31 -> it must NOT qualify as pre-event reference. Regression test
    # for the hourly-candle look-ahead bug found in earlier experiments.
    gold = _mk(["2024-05-15 13:28:00", "2024-05-15 13:30:00"],
               [2360.0, 2360.5], [2361.0, 2370.0], [2359.0, 2360.0], [2360.5, 2369.0])
    rel = datetime(2024, 5, 15, 13, 30)
    price, ts, reason = align.pre_event_reference(gold["ts"], gold["close"], rel)
    assert reason == "ok"
    assert price == pytest.approx(2360.5)  # close of the 13:28 candle


def test_pre_event_reference_accepts_candle_closing_at_release():
    gold = _mk(["2024-05-15 13:29:00"], [2360.0], [2361.0], [2359.0], [2360.5])
    rel = datetime(2024, 5, 15, 13, 30)
    price, ts, reason = align.pre_event_reference(gold["ts"], gold["close"], rel)
    assert reason == "ok" and price == pytest.approx(2360.5)


def test_pre_event_reference_none_without_prior_close():
    gold = _mk(["2024-05-15 13:30:00"], [2360.0], [2380.0], [2359.0], [2379.0])
    rel = datetime(2024, 5, 15, 13, 30)
    price, ts, reason = align.pre_event_reference(gold["ts"], gold["close"], rel)
    assert price is None and reason == "no_pre_event_candle"


def test_horizon_price_not_before_release():
    gold = _mk(["2024-05-15 13:29:00", "2024-05-15 13:30:00", "2024-05-15 13:35:00"],
               [2360.0, 2360.5, 2356.0], [2361.0, 2362.0, 2357.0],
               [2359.0, 2355.0, 2350.0], [2360.5, 2356.0, 2351.0])
    rel = datetime(2024, 5, 15, 13, 30)
    price, ts, reason = align.horizon_price(gold["ts"], gold["close"], rel, 5)
    assert reason == "ok"
    assert price == pytest.approx(2351.0)          # close of first candle closing >= 13:35
    assert ts >= rel


def test_horizon_missing_data_marked_not_forward_filled():
    gold = _mk(["2024-05-15 13:29:00"], [2360.0], [2361.0], [2359.0], [2360.5])
    rel = datetime(2024, 5, 15, 13, 30)
    price, ts, reason = align.horizon_price(gold["ts"], gold["close"], rel, 5)
    assert price is None and "no_candle_within" in reason


def test_compute_reaction_full_shape():
    gold = _mk(["2024-05-15 13:29:00", "2024-05-15 13:30:00", "2024-05-15 13:35:00"],
               [2360.0, 2360.5, 2356.0], [2361.0, 2362.0, 2357.0],
               [2359.0, 2355.0, 2350.0], [2360.5, 2356.0, 2351.0])
    rel = datetime(2024, 5, 15, 13, 30)
    r = align.compute_reaction(gold, rel)
    assert r["ref_price"] == pytest.approx(2360.5)
    assert r["return_5m"] == pytest.approx(2351.0 / 2360.5 - 1)


# ── cross-asset confirmation ─────────────────────────────────────────────────

def test_pre_silver_signal_strictly_pre_release():
    silver = {"ts": [datetime(2024, 5, 15, 12, 30), datetime(2024, 5, 15, 13, 29),
                     datetime(2024, 5, 15, 13, 31)],
              "close": [27.0, 27.3, 27.6]}
    rel = datetime(2024, 5, 15, 13, 30)
    sig = conf.pre_silver_signal(silver, rel)
    assert sig == pytest.approx(27.3 / 27.0 - 1)  # post-release candle excluded


def test_post_silver_signal_uses_only_post_release():
    silver = {"ts": [datetime(2024, 5, 15, 13, 29), datetime(2024, 5, 15, 13, 31),
                     datetime(2024, 5, 15, 13, 43)],
              "close": [27.0, 27.5, 27.6]}
    rel = datetime(2024, 5, 15, 13, 30)
    sig = conf.post_silver_signal(silver, rel)
    assert sig is not None and sig > 0
    assert sig == pytest.approx(27.6 / 27.5 - 1)


def test_confirmation_missing_data_returns_none():
    empty = {"ts": [], "close": []}
    assert conf.pre_silver_signal(empty, datetime(2024, 5, 15, 13, 30)) is None
    assert conf.post_silver_signal(empty, datetime(2024, 5, 15, 13, 30)) is None


def test_pre_daily_signal_gap_limit():
    from datetime import date
    daily = {"dates": [date(2024, 5, 10), date(2024, 5, 14), date(2024, 5, 15)],
             "values": [4.5, 4.6, 4.7]}
    rel = datetime(2024, 5, 15, 13, 30)
    sig = conf.pre_daily_signal(daily, rel)
    assert sig == pytest.approx(4.6 / 4.5 - 1)  # uses 5/14, never release day
    gapped = {"dates": [date(2024, 5, 1), date(2024, 5, 14)], "values": [4.5, 4.6]}
    assert conf.pre_daily_signal(gapped, rel) is None  # 13-day gap -> unavailable


def test_agrees_direction_semantics():
    assert conf.agrees(-0.01, "short") is True
    assert conf.agrees(0.01, "short") is False
    assert conf.agrees(0.01, "long") is True
    assert conf.agrees(None, "long") is None


# ── trading simulation ───────────────────────────────────────────────────────

def test_simulate_trade_stop_loss_hit():
    rel = datetime(2024, 5, 15, 13, 30)
    gold = _mk(["2024-05-15 13:29:00", "2024-05-15 13:31:00",
                "2024-05-15 13:32:00", "2024-05-15 13:33:00"],
               [2360.0, 2360.0, 2360.0, 2374.0],
               [2361.0, 2361.0, 2375.0, 2375.0],
               [2359.0, 2359.0, 2359.5, 2373.0],
               [2360.0, 2360.0, 2374.0, 2374.5])
    t = sim.simulate_trade(gold, rel, "short", "at_release", 2.0, 1, None)
    assert t is not None and not t.get("no_trade")
    assert t["exit_reason"] == "stop_loss"
    assert t["net_pnl"] < 0


def test_simulate_trade_take_profit_hit():
    rel = datetime(2024, 5, 15, 13, 30)
    gold = _mk(["2024-05-15 13:29:00", "2024-05-15 13:31:00",
                "2024-05-15 13:32:00", "2024-05-15 13:33:00"],
               [2360.0, 2360.0, 2360.0, 2346.0],
               [2361.0, 2361.0, 2361.0, 2347.0],
               [2359.0, 2359.0, 2345.0, 2345.0],
               [2360.0, 2360.0, 2346.0, 2346.5])
    t = sim.simulate_trade(gold, rel, "short", "at_release", 2.0, 1, None)
    assert t["exit_reason"] == "take_profit"
    assert t["net_pnl"] > 0


def test_costs_always_applied():
    rel = datetime(2024, 5, 15, 13, 30)
    gold = _mk(["2024-05-15 13:29:00", "2024-05-15 13:31:00",
                "2024-05-15 13:32:00", "2024-05-15 13:33:00"],
               [2360.0, 2360.0, 2360.0, 2346.0],
               [2361.0, 2361.0, 2361.0, 2347.0],
               [2359.0, 2359.0, 2345.0, 2345.0],
               [2360.0, 2360.0, 2346.0, 2346.5])
    t = sim.simulate_trade(gold, rel, "short", "at_release", 2.0, 1, None)
    c = t["costs"]
    assert c["spread"] > 0 and c["commission"] > 0 and c["slippage"] > 0
    assert c["total"] == pytest.approx(c["spread"] + c["commission"] + c["slippage"])
    assert t["net_pnl"] < t["gross_pnl"]


def test_intrabar_ambiguity_pessimistic():
    rel = datetime(2024, 5, 15, 13, 30)
    # One candle touches BOTH stop and target -> stop assumed filled first.
    gold = _mk(["2024-05-15 13:29:00", "2024-05-15 13:31:00", "2024-05-15 13:32:00"],
               [2360.0, 2360.0, 2360.0],
               [2361.0, 2361.0, 2380.0],
               [2359.0, 2359.0, 2330.0],
               [2360.0, 2360.0, 2360.0])
    t = sim.simulate_trade(gold, rel, "short", "at_release", 2.0, 1, None)
    assert t["exit_reason"] == "stop_loss"


def test_confirm_variant_requires_silver():
    rel = datetime(2024, 5, 15, 13, 30)
    gold = _mk(["2024-05-15 13:29:00", "2024-05-15 13:31:00", "2024-05-15 13:32:00"],
               [2360.0, 2360.0, 2360.0], [2361.0, 2361.0, 2361.0],
               [2359.0, 2359.0, 2345.0], [2360.0, 2360.0, 2346.0])
    assert sim.simulate_trade(gold, rel, "short", "confirm_15m", 2.0, 1, None) is None


def test_at_release_no_entry_candle_returns_none():
    rel = datetime(2024, 5, 15, 13, 30)
    gold = _mk(["2024-05-15 13:29:00"], [2360.0], [2361.0], [2359.0], [2360.0])
    assert sim.simulate_trade(gold, rel, "short", "at_release", 2.0, 1, None) is None


# ── statistics ───────────────────────────────────────────────────────────────

def test_trade_metrics_basic():
    m = stats.trade_metrics([10.0, -5.0, 8.0])
    assert m["trades"] == 3
    assert m["win_rate"] == pytest.approx(0.6667, abs=1e-3)
    assert m["net_pnl"] == pytest.approx(13.0)
    assert m["max_drawdown"] >= 0
    assert m["expectancy"] == pytest.approx(13.0 / 3, abs=1e-2)


def test_trade_metrics_empty():
    m = stats.trade_metrics([])
    assert m["trades"] == 0 and m["net_pnl"] == 0


def test_binomial_p_value():
    p = stats.binomial_p_value(19, 29, 0.5)
    assert 0.0 < p < 0.2
    p_strong = stats.binomial_p_value(24, 29, 0.5)
    assert p_strong < 0.01


def test_benjamini_hochberg_monotone():
    q = stats.benjamini_hochberg([0.001, 0.02, 0.04, 0.5])
    assert q[0] <= q[1] <= q[2] <= q[3]
    assert all(0 <= x <= 1 for x in q)
    assert stats.benjamini_hochberg([]) == []


def test_wilson_ci_bounds():
    lo, hi = stats.wilson_ci(19, 29)
    assert 0 < lo < 19 / 29 < hi < 1


# ── dollar P/L ───────────────────────────────────────────────────────────────

def test_dollar_scenarios_shape():
    sc = sim.dollar_scenarios(158.62, cfg.XAUUSD_SPEC)
    assert set(sc.keys()) == {"$100", "$200", "$500", "$1000"}
    for k in sc:
        assert sc[k]["net_pnl_at_base_lots"] == pytest.approx(158.62)
        assert sc[k]["return_pct_at_base_lots"] == pytest.approx(round(158.62 / int(k[1:]) * 100, 2))


# ── persistence / unique run ids (hermetic in-memory DB) ─────────────────────

def _isolated_db():
    """Fresh sqlite DB with exp005 tables; returns (engine, SessionLocal)."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.cross_asset_macro.models.models import Base
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, expire_on_commit=False)


def test_persisted_runs_have_unique_ids():
    from app.cross_asset_macro.models.models import Exp005Run
    _, S = _isolated_db()
    s = S()
    try:
        for i in range(3):
            s.add(Exp005Run(exp_id="EXP005", code_version="1.0.0",
                            title=f"run {i}", status="COMPLETED", config_json={"frozen": True}))
        s.commit()
        ids = [r.id for r in s.query(Exp005Run).all()]
        assert len(ids) == 3 and len(set(ids)) == 3
    finally:
        s.close()


def test_persisted_run_summary_roundtrip():
    from app.cross_asset_macro.models.models import Exp005Run
    _, S = _isolated_db()
    s = S()
    try:
        summary = {
            "counts": {"CPI": {"scheduled": 47}, "FOMC": {"scheduled": 25}, "NFP": {"scheduled": 0}},
            "models": {"A": {"variants": {"at_release_R1": {"by_split": {"test": {}}}}}},
            "data": {"limitations": ["x"]},
        }
        s.add(Exp005Run(exp_id="EXP005", code_version="1.0.0", title="t",
                        status="COMPLETED", config_json={"frozen": True}, summary_json=summary))
        s.commit()
        run = s.query(Exp005Run).first()
        assert run.summary_json["models"]["A"]["variants"]["at_release_R1"]["by_split"]["test"] == {}
        assert run.summary_json["data"]["limitations"]
    finally:
        s.close()


# ── API integration ──────────────────────────────────────────────────────────

def test_api_endpoints_serve_exp005():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.cross_asset_macro.api.exp005_routes import router
    from app.cross_asset_macro.models.models import Exp005Run, Exp005EventRecord, Exp005Trade
    from app.database.sync_session import get_sync_db

    _, S = _isolated_db()
    s = S()
    run = Exp005Run(exp_id="EXP005", code_version="1.0.0", title="t", status="COMPLETED", config_json={"frozen": True})
    s.add(run)
    s.commit()
    ev = Exp005EventRecord(run_id=run.id, event_family="CPI", component="CPI_HEADLINE_YOY",
                           scheduled_ts=datetime(2024, 5, 15, 12, 30),
                           actual=3.4, consensus=3.5, surprise=-0.1,
                           consensus_source="reviewed_csv", eligible=True,
                           reaction_json={"ref_price": 2360.0}, split="test")
    s.add(ev)
    s.commit()
    s.add(Exp005Trade(run_id=run.id, event_id=ev.id, model="A", entry_variant="at_release",
                      r_multiple=1, direction="short", no_trade=False, net_pnl=5.0, split="test"))
    s.commit()
    run_id = run.id
    s.close()

    app = FastAPI()
    app.include_router(router, prefix="/api/macro/exp005")

    def _db_override():
        s = S()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_sync_db] = _db_override
    client = TestClient(app)

    r = client.get("/api/macro/exp005/runs")
    assert r.status_code == 200
    runs = r.json()
    assert len(runs) == 1 and runs[0]["id"] == run_id

    r2 = client.get(f"/api/macro/exp005/runs/{run_id}/summary")
    assert r2.status_code == 200 and r2.json()["status"] == "COMPLETED"

    r3 = client.get(f"/api/macro/exp005/runs/{run_id}/events?family=CPI")
    assert r3.status_code == 200
    events = r3.json()
    assert len(events) == 1 and events[0]["family"] == "CPI"

    r3b = client.get(f"/api/macro/exp005/runs/{run_id}/events?family=NFP")
    assert r3b.status_code == 200 and r3b.json() == []

    r4 = client.get(f"/api/macro/exp005/runs/{run_id}/trades?model=A")
    assert r4.status_code == 200
    assert all(t["model"] == "A" for t in r4.json()) and len(r4.json()) == 1

    r5 = client.get("/api/macro/exp005/runs/99999")
    assert r5.status_code == 404
