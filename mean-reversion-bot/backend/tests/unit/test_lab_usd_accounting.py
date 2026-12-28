"""Deterministic regression tests for the permanent USD accounting layer and
the fixed pip-target execution rule (Experiment 002 infrastructure).

Every case uses synthetic frames with KNOWN expected outputs (no randomness).
"""
from __future__ import annotations

import pandas as pd
import pytest

from app.quant.lab import conditions as C
from app.quant.lab.families import LUXALGO_DEFAULT, luxalgo_variants, compute_verdict
from app.quant.lab.simulation import simulate_variant
from app.quant.lab import usd_accounting as USD
from app.quant.lab.metadata import resolve_instrument

COND = {"op": "gt", "left": {"series": "sig"}, "right": {"const": 0.5}}


def make_frame(rows, sig_idx):
    df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])
    df["ts"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df["date"] = df["ts"].dt.date
    df["mod"] = 0
    computed = {"close": df["close"], "open": df["open"],
                "high": df["high"], "low": df["low"]}
    computed["sig"] = pd.Series([i in sig_idx for i in range(len(df))])
    return df, computed


def flat_rows(entry_px=2000.0, n=8, range_px=0.6):
    return [(i * 60, entry_px, entry_px + range_px, entry_px - range_px,
             entry_px, 10) for i in range(n)]


BASE_CFG = {
    "stop": {"mode": "none", "r_distance_pts": 100},
    "profit_target_pips": 1000, "pip_size": 0.10,
    "entry_after_min": 0, "entry_until_min": 1440, "eod_min": 1440,
    "exit_horizons_min": ["eod"], "max_trades_per_day": 3,
    "cost_scenarios": {"snapshot": 0.35}, "slippage_pts": 0.02,
}


def run(df, computed, direction, **over):
    cfg = dict(BASE_CFG)
    cfg.update(over)
    cfg["direction"] = direction
    return simulate_variant(df, computed, COND, cfg)


# ── fixed 1,000-pip target execution ─────────────────────────────────────────

def test_buy_reaches_exactly_1000_pips():
    # entry 2000 (bar4 open), bar5 high 2100 → +100.0 = 1,000 XAUUSD pips
    rows = flat_rows(2000.0, 4) + [
        (240, 2000.0, 2000.8, 1999.2, 2000.5, 10),
        (300, 2000.5, 2100.0, 2000.0, 2099.0, 10),
    ]
    df, c = make_frame(rows, {3})
    trades = run(df, c, "long")["trades"]
    assert len(trades) == 1
    t = trades[0]
    assert t["exit_reason"] == "target_1000pips"
    assert t["entry_px"] == 2000.0
    assert t["exit_px"] == pytest.approx(2100.0)
    assert t["pip_movement"] == pytest.approx(1000.0)


def test_sell_reaches_exactly_1000_pips():
    rows = flat_rows(2000.0, 4) + [
        (240, 2000.0, 2000.8, 1999.2, 1999.5, 10),
        (300, 1999.5, 2000.0, 1900.0, 1901.0, 10),
    ]
    df, c = make_frame(rows, {3})
    trades = run(df, c, "short")["trades"]
    assert len(trades) == 1
    t = trades[0]
    assert t["exit_reason"] == "target_1000pips"
    assert t["exit_px"] == pytest.approx(1900.0)
    assert t["pip_movement"] == pytest.approx(1000.0)


def test_stop_before_target():
    # ATR stop: ranges ~1.2 → stop_dist ≈ 2×ATR ≈ 2.4; bar5 dips 3 points
    rows = flat_rows(2000.0, 4) + [
        (240, 2000.0, 2000.8, 1999.2, 2000.5, 10),
        (300, 2000.5, 2001.0, 1996.0, 1997.0, 10),
    ]
    df, c = make_frame(rows, {3})
    cfg = dict(BASE_CFG)
    cfg.update({"stop": {"mode": "atr", "atr_n": 3, "atr_mult": 2.0},
                "direction": "long"})
    trades = simulate_variant(df, c, COND, cfg)["trades"]
    assert len(trades) == 1
    assert trades[0]["exit_reason"] == "stop"
    assert trades[0]["gross_R"] == pytest.approx(-1.0, abs=1e-6)


def test_stop_wins_when_both_touched_same_candle():
    # bar5 touches the stop (1800) and the target (2100) — conservative stop-first
    rows = flat_rows(2000.0, 4) + [
        (240, 2000.0, 2000.8, 1999.2, 2000.5, 10),
        (300, 2000.5, 2100.0, 1800.0, 2000.0, 10),
    ]
    df, c = make_frame(rows, {3})
    cfg = dict(BASE_CFG)
    cfg.update({"stop": {"mode": "atr", "atr_n": 3, "atr_mult": 2.0},
                "direction": "long"})
    trades = simulate_variant(df, c, COND, cfg)["trades"]
    assert len(trades) == 1
    assert trades[0]["exit_reason"] == "stop"


def test_neither_reached_falls_back_to_session_exit():
    rows = flat_rows(2000.0, 4) + [
        (240, 2000.0, 2000.8, 1999.2, 2000.5, 10),
        (300, 2000.5, 2050.0, 1999.0, 2049.0, 10),
    ]
    df, c = make_frame(rows, {3})
    trades = run(df, c, "long")["trades"]
    assert len(trades) == 1
    assert trades[0]["exit_reason"] == "eod"


def test_missing_pip_size_raises():
    rows = flat_rows(2000.0, 6)
    df, c = make_frame(rows, {3})
    cfg = dict(BASE_CFG)
    cfg.pop("pip_size")
    cfg["direction"] = "long"
    with pytest.raises(ValueError, match="pip_size"):
        simulate_variant(df, c, COND, cfg)


def test_no_lookahead_entry_at_next_bar_open():
    # signal bar closes at 2000; next bar OPENS at 1999.7 — the entry must be
    # the NEXT bar's open, never the signal bar's close
    rows = [(i * 60, 2000.0, 2000.6, 1999.4, 2000.0, 10) for i in range(4)] + [
        (240, 1999.7, 2000.0, 1999.0, 1999.5, 10),
        (300, 1999.5, 2100.0, 1999.0, 2099.0, 10),
    ]
    df, c = make_frame(rows, {3})
    trades = run(df, c, "long")["trades"]
    assert trades[0]["entry_px"] == pytest.approx(1999.7)
    assert trades[0]["exit_reason"] == "target_1000pips"
    assert trades[0]["exit_px"] == pytest.approx(1999.7 + 100.0)


def test_duplicate_signal_while_trade_open_is_skipped():
    # consecutive trigger bars — one open position blocks re-entry until exit
    rows = flat_rows(2000.0, 4) + [
        (240, 2000.0, 2000.8, 1999.2, 2000.5, 10),
        (300, 2000.5, 2100.0, 2000.0, 2099.0, 10),
        (360, 2099.0, 2101.0, 2098.0, 2100.0, 10),   # still signal & open
    ]
    df, c = make_frame(rows, {3, 4})
    trades = run(df, c, "long")["trades"]
    assert len(trades) == 1


# ── USD conversion ────────────────────────────────────────────────────────────

SPEC = resolve_instrument("XAUUSD")


def _trade(side, entry, exit_, gross_r=1.0, stop_dist=100.0, reason="target_1000pips"):
    return {
        "date": "2025-01-06", "trigger_ts": "2025-01-06 10:00:00+00:00",
        "entry_ts": "2025-01-06 10:01:00+00:00",
        "exit_ts": "2025-01-06 12:00:00+00:00",
        "horizon": "eod", "exit_reason": reason,
        "entry_px": entry, "exit_px": exit_, "gross_R": gross_r,
        "pip_movement": abs(exit_ - entry) / 0.10, "side": side,
        "stop_dist": stop_dist,
    }


def test_usd_conversion_contract_size():
    built = USD.build_trade_ledger(
        [_trade("long", 2000.0, 2100.0)], SPEC,
        {"cost_scenarios": {"snapshot": 0.35}, "slippage_pts": 0.02})
    row = built["ledger"][0]
    # +100.0 price move × 100 oz = +10,000 USD gross per 1.0 lot
    assert row["gross_usd_per_lot"] == pytest.approx(10_000.0)
    # round-trip costs: (0.35/2 + 0.02) × 2 = 0.39 pts × 100 oz = 39 USD
    assert row["spread_cost_usd_per_lot"] + row["slippage_cost_usd_per_lot"] == pytest.approx(39.0)
    assert row["net_usd_per_lot"] == pytest.approx(10_000.0 - 39.0)
    assert built["assumptions"]["fx_rate_quote_to_usd"] == 1.0
    # pip movement recorded on the verified 0.10 pip
    assert row["pip_movement"] == pytest.approx(1000.0)


def test_usd_costs_deducted_and_sign():
    # losing short: entry 2000, stop out at 2100 → -100 pts
    built = USD.build_trade_ledger(
        [_trade("short", 2000.0, 2100.0, gross_r=-1.0, reason="stop")], SPEC,
        {"cost_scenarios": {"snapshot": 0.35}, "slippage_pts": 0.02})
    row = built["ledger"][0]
    assert row["gross_usd_per_lot"] == pytest.approx(-10_000.0)
    assert row["net_usd_per_lot"] == pytest.approx(-10_000.0 - 39.0)


def test_lot_scenarios_scale_linearly():
    perf = USD.usd_performance(
        [{"net_usd_per_lot": 100.0, "entry_ts": "2025-01-06 10:01:00+00:00",
          "gross_R": 1.0, "side": "long"}], 0.10)
    assert perf["net_profit_usd"] == pytest.approx(10.0)
    for lots in USD.LOT_SCENARIOS:
        p = USD.usd_performance(
            [{"net_usd_per_lot": 100.0, "entry_ts": "2025-01-06 10:01:00+00:00",
              "gross_R": 1.0, "side": "long"}], lots)
        assert p["net_profit_usd"] == pytest.approx(100.0 * lots)


def test_usd_expectancy_is_mean_net():
    ledger = [{"net_usd_per_lot": v, "entry_ts": f"2025-01-0{d} 10:01:00+00:00",
               "gross_R": r, "side": "long"}
              for v, r, d in [(100.0, 1.0, 1), (-50.0, -0.5, 2), (200.0, 2.0, 3)]]
    perf = USD.usd_performance(ledger, 1.0)
    assert perf["expectancy_usd"] == pytest.approx(250.0 / 3.0)
    assert perf["net_profit_usd"] == pytest.approx(250.0)
    assert perf["gross_profit_usd"] == pytest.approx(300.0)
    assert perf["gross_loss_usd"] == pytest.approx(-50.0)
    assert perf["largest_winning_trade_usd"] == pytest.approx(200.0)
    assert perf["largest_losing_trade_usd"] == pytest.approx(-50.0)
    assert perf["max_consecutive_wins"] == 1
    assert perf["max_consecutive_losses"] == 1
    # long/short split
    assert perf["long_side"]["n"] == 3


def test_long_short_split():
    ledger = [
        {"net_usd_per_lot": 100.0, "entry_ts": "2025-01-06 10:01:00+00:00",
         "gross_R": 1.0, "side": "long"},
        {"net_usd_per_lot": -30.0, "entry_ts": "2025-01-07 10:01:00+00:00",
         "gross_R": -0.3, "side": "short"},
    ]
    perf = USD.usd_performance(ledger, 1.0)
    assert perf["long_side"]["net_profit_usd"] == pytest.approx(100.0)
    assert perf["short_side"]["net_profit_usd"] == pytest.approx(-30.0)


def test_r_and_usd_expectancy_from_same_ledger():
    trades = [
        _trade("long", 2000.0, 2100.0, gross_r=1.0),
        _trade("long", 2000.0, 1900.0, gross_r=-1.0, reason="stop"),
    ]
    trades[1]["entry_ts"] = "2025-01-07 10:01:00+00:00"
    trades[1]["exit_ts"] = "2025-01-07 12:00:00+00:00"
    built = USD.build_trade_ledger(trades, SPEC,
                                   {"cost_scenarios": {"snapshot": 0.35},
                                    "slippage_pts": 0.02})
    perf = USD.usd_performance(built["ledger"], 1.0)
    # R expectancy: (1 + -1)/2 = 0 gross; USD expectancy is negative by costs
    assert perf["expectancy_usd"] < 0
    assert sum(t["gross_R"] for t in trades) / 2 == pytest.approx(0.0)
    assert perf["n_trades"] == 2


def test_cumulative_equity_and_drawdown():
    ledger = [
        {"net_usd_per_lot": 100.0, "gross_R": 1.0,
         "entry_ts": "2025-01-06 10:01:00+00:00", "side": "long"},
        {"net_usd_per_lot": -250.0, "gross_R": -2.5,
         "entry_ts": "2025-01-07 10:01:00+00:00", "side": "long"},
        {"net_usd_per_lot": 80.0, "gross_R": 0.8,
         "entry_ts": "2025-01-08 10:01:00+00:00", "side": "long"},
    ]
    curves = USD.equity_curves(ledger, 1.0)
    pts = curves["points"]
    assert len(pts) == 3
    assert pts[0]["equity_usd"] == pytest.approx(100.0)
    assert pts[1]["equity_usd"] == pytest.approx(-150.0)
    assert pts[2]["equity_usd"] == pytest.approx(-70.0)
    assert pts[1]["drawdown_usd"] == pytest.approx(250.0)   # peak 100 → -150
    assert pts[2]["drawdown_usd"] == pytest.approx(170.0)   # peak 100 → -70
    assert pts[2]["equity_R"] == pytest.approx(-0.7)


def test_monthly_and_session_split():
    ledger = [
        {"net_usd_per_lot": 100.0, "entry_ts": "2025-01-06 03:00:00+00:00",
         "gross_R": 1.0, "side": "long"},     # asian
        {"net_usd_per_lot": -30.0, "entry_ts": "2025-02-07 15:30:00+00:00",
         "gross_R": -0.3, "side": "short"},   # new_york
    ]
    months = USD.monthly_usd(ledger, 1.0)
    assert [m["month"] for m in months] == ["2025-01", "2025-02"]
    sessions = USD.session_usd(ledger, 1.0)
    by_name = {s["session"]: s for s in sessions}
    assert by_name["asian"]["n"] == 1
    assert by_name["new_york"]["n"] == 1


def test_ledger_most_recent_first():
    trades = [
        _trade("long", 2000.0, 2100.0),
        _trade("long", 2000.0, 1900.0, gross_r=-1.0, reason="stop"),
    ]
    trades[1]["entry_ts"] = "2025-01-07 10:01:00+00:00"
    trades[1]["exit_ts"] = "2025-01-07 12:00:00+00:00"
    built = USD.build_trade_ledger(trades, SPEC, {})
    ts_list = [r["entry_ts"] for r in built["ledger"]]
    assert ts_list == sorted(ts_list, reverse=True)


def test_missing_broker_specs_flagged_estimates():
    class BareSpec:
        symbol = "XXXUSD"
        price_currency = "USD"
        contract_size = None
        pip_size = None
        pip_source = None

    built = USD.build_trade_ledger([_trade("long", 1.0, 2.0)], BareSpec(), {})
    assert built["assumptions"]["is_estimate"] is True
    assert any("contract_size" in r for r in built["assumptions"]["estimate_reasons"])
    assert built["ledger"][0]["gross_usd_per_lot"] is None
    perf = USD.usd_performance(built["ledger"], 1.0)
    assert perf["n_trades"] == 0 and perf["net_profit_usd"] is None


def test_non_usd_quote_without_fx_is_estimate():
    class EurSpec:
        symbol = "DE40EUR"
        price_currency = "EUR"
        contract_size = 1.0
        pip_size = 1.0
        pip_source = "index point"

    built = USD.build_trade_ledger([_trade("long", 1.0, 2.0)], EurSpec(), {})
    assert built["assumptions"]["is_estimate"] is True
    assert any("usd_fx_rate" in r for r in built["assumptions"]["estimate_reasons"])


# ── Experiment 002 grid + verdict regression ─────────────────────────────────

def test_exp002_grid_expands_six_variants():
    cfg = dict(LUXALGO_DEFAULT)
    cfg["modes"] = ["exp002_nw_reversion"]
    cfg["nw_envelope_multipliers"] = [2.0]
    rows, usage = luxalgo_variants(cfg, 60)
    keys = {r["key"] for r in rows}
    assert keys == {
        "exp002_short@immediate", "exp002_short@close_back_inside",
        "exp002_short@structure_shift", "exp002_long@immediate",
        "exp002_long@close_back_inside", "exp002_long@structure_shift"}
    for r in rows:
        errs = C.validate(r["entry_cond"], set(usage) | {"close", "open", "high", "low"})
        assert errs == [], (r["key"], errs)


def test_verdict_picks_maximum_oos_expectancy():
    # regression for the +0.254R vs +0.509R aggregation bug: the best row
    # must be the MAXIMUM OOS expectancy, not the last positive row
    rows = [
        {"key": "first", "cohort_summary": {"cohorts": {"snapshot": {
            "oos": {"n": 50, "expectancy_R": 0.254, "p_value": 0.2}}}}},
        {"key": "second", "cohort_summary": {"cohorts": {"snapshot": {
            "oos": {"n": 664, "expectancy_R": 0.509, "p_value": 0.006}}}}},
    ]
    verdict = compute_verdict(rows, 2)
    assert verdict["best"] == "second"
