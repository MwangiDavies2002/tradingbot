"""Regression tests: dedicated gold engines as portfolio_multi members.

level_limit_gold and gold_liquidity_trading_v3 run their own engines on the
connected MT5 XAUUSD M1 cache and contribute engine-executed trades to the
combined portfolio (shared merge, dedup and risk caps; per-strategy
attribution). Descriptive event studies (gold_breakout_reversal,
gold_liquidity_comparison) stay excluded, and gold members are pinned to the
connected MT5 dataset.
"""
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from app.api.routes import research_lab as RL
from app.quant.gold_liquidity_trading_v3 import MODE_SPECS
from app.quant.lab import portfolio as PORT
from app.quant.lab import service as SVC
from app.quant.lab import simulation as SIM
from test_lab_portfolio import DESC, PORTF_CFG, make_records

GOLD_DESC = {"dataset_id": RL.GOLD_MT5_DATASET_ID, "name": "Stored XAUUSD M1 · MT5 local cache",
             "symbol": "XAUUSD", "timeframe": 60, "timeframe_label": "M1",
             "provider": "connected MT5 demo + persistent local cache",
             "price_type": "bid OHLC", "row_count": 400000}

T0 = datetime(2024, 1, 2, 6, 0, tzinfo=timezone.utc)


def _fake_rates(span_days=400, n=50):
    """Minimal rates list spanning more than a year (v3's span requirement)."""
    rates = [{"time": int(T0.timestamp()), "open": 2000.0, "high": 2001.0,
              "low": 1999.0, "close": 2000.5, "tick_volume": 100, "spread": 20.0}]
    for i in range(n):
        rates.append({"time": int((T0 + timedelta(minutes=i + 1)).timestamp()),
                      "open": 2000.0, "high": 2001.0, "low": 1999.0,
                      "close": 2000.5, "tick_volume": 100, "spread": 20.0})
    rates.append({"time": int((T0 + timedelta(days=span_days)).timestamp()),
                  "open": 2000.0, "high": 2001.0, "low": 1999.0,
                  "close": 2000.5, "tick_volume": 100, "spread": 20.0})
    return rates


@pytest.fixture
def fake_gold_history(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(RL, "_read_gold_m1_history",
                        lambda history_bars: (SimpleNamespace(point=0.01), _fake_rates()))


# ── level_limit_gold adapter ─────────────────────────────────────────────────

def test_level_limit_adapter_maps_realized_tp_trades(monkeypatch, fake_gold_history):
    from app.quant.level_limit_gold import LevelLimitGold

    log = pd.DataFrame([
        {"side": "buy", "order_time": str(T0), "fill_time": str(T0 + timedelta(hours=5)),
         "entry": 1999.0, "tp": 2004.0, "outcome": "tp", "outcome_usd": 50.0,
         "r_equivalent": 1.25},
        {"side": "sell", "order_time": str(T0 + timedelta(hours=1)), "fill_time": None,
         "entry": 2001.0, "tp": 1996.0, "outcome": "cancelled", "outcome_usd": None,
         "r_equivalent": None},
        {"side": "buy", "order_time": str(T0 + timedelta(hours=2)), "fill_time": str(T0 + timedelta(hours=3)),
         "entry": 1999.5, "tp": 2004.5, "outcome": "open", "outcome_usd": None,
         "r_equivalent": None},
    ])
    monkeypatch.setattr(LevelLimitGold, "run", lambda self, bars, m1: log)

    trades, notes = PORT._level_limit_gold_trades({"family": "level_limit_gold",
                                                   "history_bars": 10000})
    assert len(trades) == 1
    tr = trades[0]
    assert tr["side"] == "long"
    assert tr["entry_px"] == 1999.0 and tr["exit_px"] == 2004.0
    assert tr["gross_R"] == pytest.approx(1.25)
    assert tr["exit_reason"] == "tp"
    assert tr["stop_dist"] == pytest.approx(5.0)
    # cancelled/open rows are preserved in the methodology note, not invented
    assert any("cancelled=1" in n and "open=1" in n and "tp=1" in n for n in notes)


# ── gold_liquidity_trading_v3 adapter ────────────────────────────────────────

def _v3_record(mode, target, recovery, direction=1, filled=True, chain_r=0.5):
    return {
        "scenario": {"mode": mode, "target_pips": target, "pyramiding": False,
                     "recovery_variant": recovery, "recovery_target_pips": None,
                     "recovery_depth": 0},
        "leg": {"filled": filled, "direction": direction, "entry_price": 2000.0,
                "entry_time": str(T0 + timedelta(minutes=30)),
                "exit_time": str(T0 + timedelta(minutes=90)),
                "exit_price": 2005.0, "exit_reason": "target", "stop_price": 1995.0},
        "chain_r": chain_r,
    }


def test_v3_adapter_runs_baseline_configuration_and_filters(monkeypatch, fake_gold_history):
    import app.quant.gold_liquidity_trading_v3 as V3
    base_mode = MODE_SPECS[0]["key"]
    seen = {}

    def fake_run_study(bars, config=None, signal_writer=None, trade_writer=None,
                       cost_assumptions=None):
        seen["config"] = dict(config)
        seen["bars"] = len(bars)
        trade_writer(_v3_record(base_mode, 500, "none"))                  # kept
        trade_writer(_v3_record(MODE_SPECS[1]["key"], 500, "none"))       # other mode
        trade_writer(_v3_record(base_mode, 1000, "none"))                 # other target
        trade_writer(_v3_record(base_mode, 500, "A"))                     # recovery
        trade_writer(_v3_record(base_mode, 500, "none", filled=False))    # unfilled
        return {}

    monkeypatch.setattr(V3, "run_study", fake_run_study)
    trades, notes = PORT._gold_liquidity_v3_trades({"family": "gold_liquidity_trading_v3",
                                                    "history_bars": 400000,
                                                    "target_pips": [500, 1000, 1500]})
    assert seen["config"]["bootstrap_replicates"] == 0
    assert seen["config"]["target_pips"] == [500]
    assert seen["config"]["pyramid_enabled"] is False
    assert seen["config"]["recovery_variants"] == []
    assert seen["bars"] == len(_fake_rates())
    assert len(trades) == 1
    tr = trades[0]
    assert tr["side"] == "long"
    assert tr["entry_px"] == 2000.0 and tr["exit_px"] == 2005.0
    assert tr["gross_R"] == pytest.approx(0.5)
    assert tr["stop_dist"] == pytest.approx(5.0)
    assert any("baseline" in n for n in notes)


def test_v3_adapter_requires_one_year_of_history(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(RL, "_read_gold_m1_history",
                        lambda history_bars: (SimpleNamespace(point=0.01),
                                              _fake_rates(span_days=200)))
    with pytest.raises(ValueError, match="one year"):
        PORT._gold_liquidity_v3_trades({"family": "gold_liquidity_trading_v3",
                                        "history_bars": 400000})


# ── merged portfolio execution with a gold member ────────────────────────────

def test_execute_merges_gold_member_with_generic_stream(monkeypatch):
    # exact duplicate of the generic stream's first trade (same side, entry
    # timestamp, entry price and stop distance) → must be skipped as duplicate
    dup_gold_trade = [{"side": "long", "entry_ts": "2024-01-02 06:10:00+00:00",
                       "exit_ts": "2024-01-02 07:10:00+00:00", "entry_px": 100.0,
                       "exit_px": 101.0, "exit_reason": "tp", "stop_dist": 1.0,
                       "gross_R": 2.0}]
    gold_trades = [{
        "side": "long", "entry_ts": str(T0 + timedelta(minutes=100)),
        "exit_ts": str(T0 + timedelta(minutes=200)), "entry_px": 2000.0,
        "exit_px": 2010.0, "exit_reason": "tp", "stop_dist": 5.0, "gross_R": 2.0,
    }]
    monkeypatch.setattr(PORT, "_gold_member_trades",
                        lambda member_cfg: (dup_gold_trade + gold_trades,
                                            ["Level Limit member: test note"]))

    def fake_simulate(df, computed, entry_cond, params):
        t0 = df["ts"].iloc[10]    # duplicated by the gold member's first trade
        t2 = df["ts"].iloc[300]

        def mk(e, x, gross):
            return {"date": str(e.date()), "trigger_ts": str(e), "entry_ts": str(e),
                    "exit_ts": str(x), "horizon": 60, "exit_reason": "horizon",
                    "entry_px": 100.0, "exit_px": 101.0, "gross_R": gross,
                    "side": "long", "stop_dist": 1.0}

        return {"trades": [mk(t0, t0 + pd.Timedelta(minutes=60), 1.0),
                           mk(t2, t2 + pd.Timedelta(minutes=60), -0.5)], "events": []}

    monkeypatch.setattr(SIM, "simulate_variant", fake_simulate)
    cfg = {**PORTF_CFG, "cost_R_per_trade": 0.1,
           "members": [{"family": "drive_reversal"}, {"family": "level_limit_gold"}]}
    res = SVC.execute_experiment(cfg, make_records(), 60, DESC)

    fams = {a["family"] for a in res["portfolio"]["attribution"]}
    assert fams == {"drive_reversal", "level_limit_gold"}
    # every duplicate (generic-vs-generic and gold-vs-generic) is skipped and
    # preserved as a raw signal; 3 unique trades execute
    raw = res["portfolio"]["raw_signal_count"]
    assert len(res["portfolio"]["executed_trades"]) == 3
    assert res["portfolio"]["skipped"]["duplicate"] == raw - 3
    assert res["portfolio"]["raw_signal_count"] == raw
    for tr in res["portfolio"]["executed_trades"]:
        assert tr["net_R"] == pytest.approx(tr["gross_R"] - 0.1)
    gold_att = next(a for a in res["portfolio"]["attribution"]
                    if a["family"] == "level_limit_gold")
    assert gold_att["trades"] == 1 and gold_att["net_R"] == pytest.approx(1.9)
    # engine-executed gold trades keep their own exit semantics (documented)
    assert any("test note" in n for n in res["methodology"]["gold_members"])
    assert any(r["experiment"] == "PORTFOLIO (combined)" for r in res["comparison_table"])
    # attribution sums reconcile with portfolio totals
    att = res["portfolio"]["attribution"]
    assert sum(a["trades"] for a in att) == len(res["portfolio"]["executed_trades"])
    assert sum(a["net_R"] for a in att) == pytest.approx(
        res["portfolio"]["metrics"]["total_net_R"])


def test_gold_trades_subject_to_portfolio_risk_caps(monkeypatch):
    trades = [{"side": "long", "entry_ts": str(T0 + timedelta(minutes=i * 10)),
               "exit_ts": str(T0 + timedelta(minutes=i * 10 + 500)),
               "entry_px": 2000.0, "exit_px": 2001.0, "exit_reason": "tp",
               "stop_dist": 5.0, "gross_R": 0.2} for i in range(4)]
    monkeypatch.setattr(PORT, "_gold_member_trades",
                        lambda member_cfg: (trades, []))
    cfg = {**PORTF_CFG, "max_concurrent_positions": 2,
           "members": [{"family": "level_limit_gold"}, {"family": "level_limit_gold"}]}
    res = PORT.execute(cfg, make_records(), 60, DESC)
    # member 1: 2 execute, 2 hit the cap; member 2's first 2 are duplicates of
    # member 1's executed trades, its last 2 hit the cap again
    assert res["portfolio"]["skipped"]["duplicate"] == 2
    assert res["portfolio"]["skipped"]["max_concurrent_positions"] == 4
    assert len(res["portfolio"]["executed_trades"]) == 2


# ── validation ───────────────────────────────────────────────────────────────

def test_validation_accepts_gold_members_on_connected_mt5_dataset():
    cfg = SVC.normalize_config({**PORTF_CFG, "members": [
        {"family": "level_limit_gold"},
        {"family": "gold_liquidity_trading_v3"},
        {"family": "drive_reversal"}]})
    v = SVC.validate_config(cfg, GOLD_DESC, 60)
    assert v["ready"], v
    assert any("level_limit_gold" in w and "long run" in w for w in v["warnings"])
    assert any("gold_liquidity_trading_v3" in w and "long run" in w
               for w in v["warnings"])


def test_validation_rejects_gold_members_on_other_datasets():
    cfg = SVC.normalize_config({**PORTF_CFG, "members": [
        {"family": "level_limit_gold"}, {"family": "drive_reversal"}]})
    v = SVC.validate_config(cfg, dict(DESC, dataset_id="ds-csv"), 60)
    assert not v["ready"]
    assert any("connected MT5 XAUUSD M1 dataset" in e for e in v["errors"])


def test_validation_rejects_event_study_members_with_reason():
    cfg = SVC.normalize_config({**PORTF_CFG, "members": [
        {"family": "gold_breakout_reversal"},
        {"family": "gold_liquidity_comparison"},
        {"family": "drive_reversal"}]})
    v = SVC.validate_config(cfg, GOLD_DESC, 60)
    assert not v["ready"]
    joined = " | ".join(v["errors"])
    assert "without an execution model" in joined
    assert "gold_breakout_reversal" in joined and "gold_liquidity_comparison" in joined
    assert "level_limit_gold" in joined  # the combinable list is shown
