"""Regression tests for the Multi-Strategy Portfolio combiner (portfolio_multi).

Covers: signal generation from every member, merged execution with shared risk
controls, duplicate/conflict handling with raw signals preserved, per-stream
attribution, portfolio metrics, dataset fingerprinting, and persistence through
the existing lab run store (config.json / results.json / report.md).
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.quant.lab import portfolio as PORT
from app.quant.lab import service as SVC
from app.quant.lab import simulation as SIM


# ── synthetic dataset: 4 intraday sessions (07:00–17:00 Berlin ≈ 06:00–16:00 UTC),
#    each containing one large downward drive at 08:30 Berlin with next-bar
#    close back inside the drive's range (drive_reversal's confirmation) ──────
def make_records(n_days=4, bars_per_day=600):
    recs = []
    px0 = 2000.0
    t0 = datetime(2024, 1, 2, 6, 0, tzinfo=timezone.utc)  # 07:00 Berlin (CET, UTC+1)
    for day in range(n_days):
        px = px0
        for b in range(bars_per_day):
            ts = t0 + timedelta(days=day, minutes=b)
            epoch = int(ts.timestamp())
            if b == 90:            # drive bar: -15 USD in one minute
                o, c = px, px - 15.0
                recs.append((epoch, o, o + 1.0, c - 1.0, c, 100.0 + b))
                px = c
            elif b == 91:          # confirmation: close back inside the drive range
                o = px
                c = px0 - 1.0
                recs.append((epoch, o, c + 0.5, o - 0.5, c, 100.0 + b))
                px = c
            else:                  # calm mean-reverting noise around px0
                drift = 0.02 * ((b % 7) - 3)
                o = px
                c = px0 + drift
                recs.append((epoch, o, max(o, c) + 0.15, min(o, c) - 0.15, c, 100.0 + b))
                px = c
    return recs


DESC = {"dataset_id": "ds-gold-test", "name": "synthetic XAUUSD M1", "symbol": "XAUUSD",
        "timeframe": 60, "timeframe_label": "M1", "provider": "test", "price_type": "bid",
        "row_count": 4 * 600}

PORTF_CFG = {
    "family": "portfolio_multi",
    "name": "test portfolio",
    "members": [
        {"family": "drive_reversal"},
        {"family": "mean_reversion", "template": "bollinger_band"},
    ],
}


# ── executor-level tests on hand-crafted candidates ───────────────────────────

def _cand(side="long", entry_min=0, hold_min=60, px=100.0, stop=1.0, gross=1.0, stream="s1", idx=0):
    e = datetime(2024, 1, 2, 8, 0, tzinfo=timezone.utc) + timedelta(minutes=entry_min)
    x = e + timedelta(minutes=hold_min)
    return {"stream": stream, "stream_idx": idx, "family": "drive_reversal", "variant": "v",
            "key": "k", "multiplier": 1.0, "side": side, "entry_ts": str(e), "exit_ts": str(x),
            "entry_px": px, "exit_px": px + 1.0, "exit_reason": "horizon",
            "stop_dist": stop, "gross_R": gross}


def test_duplicate_conflict_and_concurrency_caps():
    cfg = {"risk_per_trade_pct": 1.0, "max_concurrent_positions": 1,
           "max_total_risk_pct": 5.0, "cost_R_per_trade": 0.1}
    c1 = _cand(entry_min=0)                      # executed
    dup = _cand(entry_min=0)                     # exact duplicate of c1
    conflict = _cand(side="short", entry_min=5)  # opposite side while c1 open
    capped = _cand(entry_min=10)                 # max_concurrent_positions=1
    later = _cand(entry_min=120, hold_min=240)   # after c1's exit → executed, open at end
    ex = PORT._execute([c1, dup, conflict, capped, later], cfg)
    assert len(ex["executed"]) == 2
    assert ex["skipped"] == {"outside_date_range": 0, "duplicate": 1, "conflict": 1,
                             "max_concurrent_positions": 1, "max_total_risk_pct": 0}
    first = ex["executed"][0]
    assert first["net_R"] == pytest.approx(0.9)          # gross 1.0 − 0.1 cost
    assert first["stream"] == "s1"                        # attribution preserved
    assert ex["open_at_end"] == 1                         # later position still open
    assert ex["raw_signals"] == 5


def test_total_risk_cap():
    cfg = {"risk_per_trade_pct": 2.0, "max_concurrent_positions": 10,
           "max_total_risk_pct": 3.0, "cost_R_per_trade": 0.0}
    ex = PORT._execute([_cand(entry_min=0), _cand(entry_min=5)], cfg)
    assert len(ex["executed"]) == 1
    assert ex["skipped"]["max_total_risk_pct"] == 1


def test_date_range_filter_counts_skips():
    cfg = {"risk_per_trade_pct": 1.0, "max_concurrent_positions": 3,
           "max_total_risk_pct": 5.0, "cost_R_per_trade": 0.0,
           "date_start": "2024-01-02", "date_end": "2024-01-02"}
    inside = _cand(entry_min=0)
    outside = _cand(entry_min=60 * 24 * 3)
    ex = PORT._execute([inside, outside], cfg)
    assert len(ex["executed"]) == 1
    assert ex["skipped"]["outside_date_range"] == 1


def test_portfolio_metrics():
    trades = []
    base = datetime(2024, 1, 2, 8, 0, tzinfo=timezone.utc)
    for i, net in enumerate([1.0, -0.5, 0.5]):
        e = base + timedelta(minutes=i * 120)
        trades.append({"entry_ts": str(e), "exit_ts": str(e + timedelta(minutes=60)),
                       "net_R": net, "risk_pct": 1.0})
    m = PORT._portfolio_metrics(trades, DESC, 60)
    assert m["total_net_R"] == pytest.approx(1.0)
    assert m["win_rate"] == pytest.approx(66.7)
    assert m["profit_factor"] == pytest.approx(3.0)
    assert m["expectancy_R"] == pytest.approx(1.0 / 3.0, abs=1e-3)
    assert m["max_drawdown_R"] == pytest.approx(-0.5)
    assert m["trades_per_week"] > 0 and m["trades_per_month"] > 0
    assert len(m["monthly"]) == 1 and m["monthly"][0]["trades"] == 3
    assert len(m["equity_curve"]) == 3


# ── engine-level test with deterministic streams ──────────────────────────────

def test_engine_merges_streams_dedupes_and_attributes(monkeypatch):
    calls = {"n": 0}

    def fake_simulate(df, computed, entry_cond, params):
        calls["n"] += 1
        t0 = df["ts"].iloc[100]
        t1 = df["ts"].iloc[160]
        t2 = df["ts"].iloc[300]
        t3 = df["ts"].iloc[380]

        def mk(e, x, gross):
            return {"date": str(e.date()), "trigger_ts": str(e), "entry_ts": str(e),
                    "exit_ts": str(x), "horizon": 60, "exit_reason": "horizon",
                    "entry_px": 100.0, "exit_px": 101.0, "gross_R": gross,
                    "side": "long", "stop_dist": 1.0}

        return {"trades": [mk(t0, t1, 1.5), mk(t2, t3, -0.5)], "events": []}

    monkeypatch.setattr(SIM, "simulate_variant", fake_simulate)
    cfg = {**PORTF_CFG,
           "members": [{"family": "drive_reversal"},
                       {"family": "drive_reversal"},
                       {"family": "mean_reversion", "template": "bollinger_band"}]}
    records = make_records()
    res = PORT.execute(cfg, records, 60, DESC)

    # every member produced signals (streams built), identical signals deduped
    n_streams = len(res["variants"])
    assert n_streams >= 3
    assert calls["n"] == n_streams
    assert len(res["portfolio"]["executed_trades"]) == 2          # unique signals only
    expected_dups = res["portfolio"]["raw_signal_count"] - 2
    assert res["portfolio"]["skipped"]["duplicate"] == expected_dups
    assert res["portfolio"]["raw_signal_count"] == 2 * n_streams
    assert res["portfolio"]["raw_signals_truncated"] is False

    # attribution sums match portfolio totals
    att = res["portfolio"]["attribution"]
    assert sum(a["trades"] for a in att) == len(res["portfolio"]["executed_trades"])
    assert sum(a["raw_signals"] for a in att) == res["portfolio"]["raw_signal_count"]
    assert sum(a["net_R"] for a in att) == pytest.approx(res["portfolio"]["metrics"]["total_net_R"])
    assert res["portfolio"]["metrics"]["total_net_R"] == pytest.approx(1.0)
    assert res["portfolio"]["metrics"]["profit_factor"] == pytest.approx(3.0)

    # every executed trade keeps its originating strategy
    for tr in res["portfolio"]["executed_trades"]:
        assert tr["stream"] and tr["family"] in PORT.SUPPORTED_MEMBER_FAMILIES

    # generic renderer surface: comparison table + verdict + combined row
    assert any(r["experiment"] == "PORTFOLIO (combined)" for r in res["comparison_table"])
    assert res["verdict"]["outcome"] in ("POSITIVE", "NEGATIVE", "FLAT")


# ── end-to-end through SVC.execute_experiment with the real signal engines ────

def test_execute_experiment_end_to_end_real_engines():
    records = make_records()
    res = SVC.execute_experiment(PORTF_CFG, records, 60, DESC)

    assert res["meta"]["family"] == "portfolio_multi"
    assert res["meta"]["engine"] == "lab"
    assert res["dataset"]["symbol"] == "XAUUSD"
    assert res["dataset"]["unique_bars"] == len(records)
    assert len(res["dataset"]["fingerprint"]) == 64

    # the drive should be detected: at least the drive_reversal member fires
    assert res["portfolio"]["raw_signal_count"] > 0
    assert len(res["portfolio"]["executed_trades"]) > 0

    att = res["portfolio"]["attribution"]
    assert sum(a["trades"] for a in att) == len(res["portfolio"]["executed_trades"])
    assert sum(a["net_R"] for a in att) == pytest.approx(res["portfolio"]["metrics"]["total_net_R"], abs=1e-2)
    for a in att:
        assert a["family"] in PORT.SUPPORTED_MEMBER_FAMILIES

    m = res["portfolio"]["metrics"]
    for key in ("total_net_R", "trades", "win_rate", "profit_factor", "expectancy_R",
                "sharpe", "max_drawdown_R", "trades_per_week", "trades_per_month", "monthly"):
        assert key in m

    # raw signals preserved for analysis, dedupe counters explicit
    assert len(res["portfolio"]["raw_signals"]) == res["portfolio"]["raw_signal_count"]
    assert set(res["portfolio"]["skipped"]) == {"outside_date_range", "duplicate",
                                                "conflict", "max_concurrent_positions",
                                                "max_total_risk_pct"}
    assert any(r["experiment"] == "PORTFOLIO (combined)" for r in res["comparison_table"])


def test_rejects_unknown_or_single_member():
    with pytest.raises(ValueError):
        PORT.execute({"family": "portfolio_multi", "members": [{"family": "drive_reversal"}]},
                     make_records(), 60, DESC)
    with pytest.raises(ValueError):
        PORT.execute({"family": "portfolio_multi",
                      "members": [{"family": "supply_demand"},
                                  {"family": "drive_reversal"}]},
                     make_records(), 60, DESC)
    # descriptive event studies have no execution model and stay excluded
    with pytest.raises(ValueError):
        PORT.execute({"family": "portfolio_multi",
                      "members": [{"family": "gold_breakout_reversal"},
                                  {"family": "drive_reversal"}]},
                     make_records(), 60, DESC)


def test_validation_rejects_bad_members_and_risk_controls():
    desc = dict(DESC)
    bad = SVC.validate_config(SVC.normalize_config({**PORTF_CFG,
                              "members": [{"family": "drive_reversal"}]}), desc, 60)
    assert not bad["ready"] and any("at least 2" in e for e in bad["errors"])

    bad_fam = SVC.validate_config(SVC.normalize_config({**PORTF_CFG, "members": [
        {"family": "supply_demand"}, {"family": "drive_reversal"}]}), desc, 60)
    assert not bad_fam["ready"]
    assert any("supply_demand" in e for e in bad_fam["errors"])

    bad_risk = SVC.validate_config(SVC.normalize_config({**PORTF_CFG, "risk_per_trade_pct": 999,
                                                         "max_concurrent_positions": 0}), desc, 60)
    assert not bad_risk["ready"]
    assert any("risk_per_trade_pct" in e for e in bad_risk["errors"])
    assert any("max_concurrent_positions" in e for e in bad_risk["errors"])

    ok = SVC.validate_config(SVC.normalize_config({**PORTF_CFG,
                              "members": [{"family": "drive_reversal"},
                                          {"family": "mean_reversion",
                                           "template": "bollinger_band"}]}), desc, 60)
    assert ok["ready"], ok


def test_results_persist_and_reload(tmp_path, monkeypatch):
    monkeypatch.setattr(SVC, "RUNS_DIR", tmp_path)
    records = make_records()
    res = SVC.execute_experiment(PORTF_CFG, records, 60, DESC)

    run = {"run_id": "lab_XAUUSD_portfolio_test", "status": "running",
           "config": res["config"]}
    SVC.persist_run_pre(run)
    SVC.persist_status({**run, "status": "done"})
    SVC.persist_run_results(run["run_id"], res)

    loaded = SVC.load_run(run["run_id"], full=True)
    assert loaded is not None
    assert loaded["results"]["meta"]["family"] == "portfolio_multi"
    assert loaded["results"]["config"]["members"] == PORTF_CFG["members"]
    assert any(r["experiment"] == "PORTFOLIO (combined)"
               for r in loaded["results"]["comparison_table"])

    report = (tmp_path / run["run_id"] / "report.md").read_text(encoding="utf-8")
    assert "Multi-Strategy Portfolio" in report
    assert "PORTFOLIO (combined)" in report
