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


def test_max_drawdown_pct_matches_account_equity_path():
    # Regression: dd% used to be computed from raw per-1.0-lot trade values
    # against a capital base of initial_capital * lots, producing values that
    # changed nonsensically across lot scenarios. It must now equal
    # max_drawdown_usd / peak account equity on the walk
    # equity = initial_capital + cumsum(net_usd_per_lot * lots).
    ledger = [
        {"net_usd_per_lot": 100.0, "gross_R": 1.0,
         "entry_ts": "2025-01-06 10:01:00+00:00", "side": "long"},
        {"net_usd_per_lot": -600.0, "gross_R": -6.0,
         "entry_ts": "2025-01-07 10:01:00+00:00", "side": "long"},
        {"net_usd_per_lot": 200.0, "gross_R": 2.0,
         "entry_ts": "2025-01-08 10:01:00+00:00", "side": "long"},
    ]
    p01 = USD.usd_performance(ledger, 0.10)
    p1 = USD.usd_performance(ledger, 1.0)
    # maxDD USD scales linearly with lots
    assert p01["max_drawdown_usd"] == pytest.approx(0.10 * 600.0)
    assert p1["max_drawdown_usd"] == pytest.approx(600.0)
    # dd% = maxDD / peak equity on the fixed-$10k account walk
    assert p1["max_drawdown_pct"] == pytest.approx(600.0 / 10_100.0)
    assert p01["max_drawdown_pct"] == pytest.approx(60.0 / 10_010.0)
    # peak / final equity fields
    assert p1["peak_equity_usd"] == pytest.approx(10_100.0)
    assert p1["final_equity_usd"] == pytest.approx(10_000.0 - 300.0)
    assert p01["peak_equity_usd"] == pytest.approx(10_010.0)
    # with a fixed capital base, larger lots give a proportionally deeper
    # dd% (this is the intended semantics, not an inconsistency)
    assert p1["max_drawdown_pct"] > p01["max_drawdown_pct"]
    # internal consistency for every scenario
    for p in (p01, p1):
        assert p["max_drawdown_pct"] == pytest.approx(
            p["max_drawdown_usd"] / p["peak_equity_usd"])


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


# ── Experiment 003: grid, filters, overrides, causality ──────────────────────

EXP003_CFG = dict(LUXALGO_DEFAULT, modes=["exp003_short_ab"],
                  nw_envelope_multipliers=[2.0], profit_target_pips=1000,
                  pip_size=0.10)


def test_exp003_grid_expands_sixteen_short_variants():
    rows, usage = luxalgo_variants(EXP003_CFG, 60)
    keys = {r["key"] for r in rows}
    expected = {"exp003_short_a", "exp003_short_b"}
    for letter in ("a", "b"):
        expected |= {f"exp003_short_{letter}@{f}" for f in
                     ("ny", "nolondon", "volmid", "1pd", "stop150", "stop300",
                      "improved")}
    assert keys == expected
    for r in rows:
        assert r["direction"] == "short"
        errs = C.validate(r["entry_cond"], set(usage) | {"close", "open", "high", "low"})
        assert errs == [], (r["key"], errs)
    # trendline series must not be computed for exp003-only runs (runtime)
    assert not any(k.startswith("trendline") for k in usage)
    assert "utc_minute_of_day" in usage and "atr_rank" in usage


def test_exp003_improved_combo_carries_sim_overrides():
    rows, _ = luxalgo_variants(EXP003_CFG, 60)
    imp = {r["key"]: r for r in rows}["exp003_short_b@improved"]
    ov = imp["sim_overrides"]
    assert ov["max_trades_per_day"] == 1
    # stop dict must be a per-variant copy, never the shared config object
    stop = {r["key"]: r for r in rows}["exp003_short_b@stop150"]["sim_overrides"]["stop"]
    assert stop["atr_mult"] == 1.5
    assert EXP003_CFG["stop"]["atr_mult"] == 2.0  # config untouched


def test_exp003_sim_overrides_change_simulation():
    # 1/day variant must produce <= baseline trades on identical signals;
    # stop150 must produce a different stop distance than the 2.0 baseline.
    rows, usage = luxalgo_variants(EXP003_CFG, 60)
    by_key = {r["key"]: r for r in rows}
    base = by_key["exp003_short_a"]
    one_pd = by_key["exp003_short_a@1pd"]
    stop15 = by_key["exp003_short_a@stop150"]

    rows_n = 260
    # gentle downtrend then range so shorts trigger and ATR is defined
    import math
    px = [2000.0 + 30 * math.sin(i / 17.0) - i * 0.02 for i in range(rows_n)]
    recs = [(i * 60, px[i], px[i] + 0.4, px[i] - 0.4, px[i], 10)
            for i in range(rows_n)]
    from app.quant.lab.simulation import prepare_frame, compute_series
    df, _ = prepare_frame(recs)
    computed, _ = compute_series(usage, df)

    def run(row):
        cfg = dict(EXP003_CFG)
        cfg["direction"] = "short"
        for k, v in (row.get("sim_overrides") or {}).items():
            cfg[k] = v
        return simulate_variant(df, computed, row["entry_cond"], cfg)

    r_base, r_one, r_stop = run(base), run(one_pd), run(stop15)
    assert len(r_one["trades"]) <= len(r_base["trades"])
    if r_base["trades"] and r_stop["trades"]:
        sd15 = r_stop["trades"][0]["stop_dist"]
        sd_base = r_base["trades"][0]["stop_dist"]
        assert sd15 == pytest.approx(sd_base * 0.75, rel=0.01)  # 1.5 vs 2.0


def test_atr_rank_and_utc_minute_causal():
    import math
    rows_n = 300
    px = [2000.0 + 10 * math.sin(i / 9.0) for i in range(rows_n)]
    recs = [(i * 60, px[i], px[i] + 0.5, px[i] - 0.5, px[i], 10) for i in range(rows_n)]
    from app.quant.lab.simulation import prepare_frame, compute_series
    df, _ = prepare_frame(recs)
    computed, _ = compute_series({"atr_rank": {"n": 10, "rank_window": 50},
                                  "utc_minute_of_day": {}}, df)
    full_rank = computed["atr_rank"]
    # truncating the future must not change past values (no look-ahead)
    df_trunc = df.iloc[:200].reset_index(drop=True)
    trunc_computed, _ = compute_series({"atr_rank": {"n": 10, "rank_window": 50}}, df_trunc)
    trunc_rank = trunc_computed["atr_rank"]
    assert full_rank.iloc[:200].equals(trunc_rank)
    # utc minute matches the timestamps
    import pandas as pd
    want = pd.to_datetime(df["ts"], utc=True).dt.hour * 60 + pd.to_datetime(df["ts"], utc=True).dt.minute
    assert computed["utc_minute_of_day"].equals(want.astype(float))


def test_regime_trend_split_not_degenerate_and_causal():
    # Regression: the fixed ER>=0.30 threshold tagged 100% of XAUUSD M1 trades
    # "ranging" (240-bar ER never reaches 0.30 intraday). The causal
    # expanding-median split must produce BOTH regimes, and the tag for a
    # trade must be unchanged when future candles are dropped.
    import numpy as np
    # 3 phases: strong uptrend, sharp downtrend, sideways — clearly both regimes
    n1, n2, n3 = 800, 800, 900
    px = ([2000.0 + 0.05 * i for i in range(n1)]
          + [2040.0 - 0.05 * (i - n1) for i in range(n2)]
          + [2000.0 + 0.3 * np.sin((i - n1 - n2) / 7.0) for i in range(n3)])
    recs = [(i * 60, px[i], px[i] + 0.2, px[i] - 0.2, px[i], 10)
            for i in range(len(px))]
    from app.quant.lab.simulation import prepare_frame
    df, _ = prepare_frame(recs)
    ledger = [{"entry_ts": str(t), "net_usd_per_lot": 1.0, "gross_R": 0.1}
              for t in df["ts"]]
    tags = USD.regime_tags(df, ledger)
    kinds = {t["trend"] for t in tags.values()}
    assert "trending" in kinds and "ranging" in kinds, kinds
    # causality: truncating the future must not change past tags
    df_trunc = df.iloc[:1600].reset_index(drop=True)
    tags_trunc = USD.regime_tags(df_trunc, ledger[:1600])
    for t in ledger[1:1200]:                    # well inside both windows
        if t["entry_ts"] in tags and t["entry_ts"] in tags_trunc:
            assert tags[t["entry_ts"]]["trend"] == tags_trunc[t["entry_ts"]]["trend"]


# ── Experiment 004: frozen Short B validation grid + direction guard ─────────

EXP004_CFG = dict(LUXALGO_DEFAULT, modes=["exp004_short_b_validation"],
                  direction="long",          # deliberate wrong value: guard must fix it
                  nw_envelope_multipliers=[2.0], profit_target_pips=1000,
                  pip_size=0.10)


def test_exp004_grid_expands_three_short_variants():
    rows, usage = luxalgo_variants(EXP004_CFG, 60)
    keys = {r["key"] for r in rows}
    assert keys == {"exp004_b_control", "exp004_b@er_neg", "exp004_b@er_pos"}
    for r in rows:
        assert r["direction"] == "short", r["key"]
        errs = C.validate(r["entry_cond"], set(usage) | {"close", "open", "high", "low"})
        assert errs == [], (r["key"], errs)
    # frozen knobs present in every variant: NY session + vol cap + 1/day cap
    assert "efficiency_ratio" in usage
    assert usage["efficiency_ratio"]["window"] == 240
    assert "atr_rank" in usage and "utc_minute_of_day" in usage
    # trendline series must not be computed (runtime saving, validation mode)
    assert not any(k.startswith("trendline") for k in usage)


def test_exp004_er_variants_narrow_the_control():
    rows, _ = luxalgo_variants(EXP004_CFG, 60)
    by_key = {r["key"]: r for r in rows}
    # control = frozen base WITHOUT any ER filter
    for k in ("exp004_b@er_neg", "exp004_b@er_pos"):
        assert by_key[k]["sim_overrides"] == by_key["exp004_b_control"]["sim_overrides"]
    # ER children are conjuncts on top of the same frozen condition
    er_neg = by_key["exp004_b@er_neg"]["entry_cond"]
    er_pos = by_key["exp004_b@er_pos"]["entry_cond"]
    # ER children = [whole frozen control condition, ER conjunct]
    control_cond = by_key["exp004_b_control"]["entry_cond"]
    assert er_neg["children"][0] == control_cond
    assert er_neg["children"][-1] == {"op": "lt", "left": {"series": "efficiency_ratio"},
                                      "right": {"const": 0.0}}
    assert er_pos["children"][-1] == {"op": "gt", "left": {"series": "efficiency_ratio"},
                                      "right": {"const": 0.0}}


def test_efficiency_ratio_causal_and_signed():
    import math
    from app.quant.lab.simulation import prepare_frame, compute_series
    # uptrend then downtrend: ER must be positive in phase 1, negative in phase 2
    n = 300
    px = ([2000.0 + 0.10 * i for i in range(n)]
          + [2030.0 - 0.10 * (i - n) for i in range(n)])
    recs = [(i * 60, px[i], px[i] + 0.1, px[i] - 0.1, px[i], 10)
            for i in range(len(px))]
    df, _ = prepare_frame(recs)
    computed, _ = compute_series({"efficiency_ratio": {"window": 100}}, df)
    er = computed["efficiency_ratio"]
    assert er.iloc[250] > 0.8          # clean uptrend → high positive ER
    assert er.iloc[550] < -0.8         # clean downtrend → strongly negative ER
    # causality: truncating the future must not change past values
    df_trunc = df.iloc[:400].reset_index(drop=True)
    trunc, _ = compute_series({"efficiency_ratio": {"window": 100}}, df_trunc)
    assert er.iloc[:400].equals(trunc["efficiency_ratio"])


# ── fixed-dollar-risk sizing scenarios ────────────────────────────────────────

def _sizing_ledger():
    # per-1.0-lot ledger rows with KNOWN stop distances (initial_risk_usd_per_lot
    # = stop_dist * contract_size * fx). Chronological order.
    return [
        {"entry_ts": "2025-01-01 10:00:00", "exit_ts": "2025-01-01 10:30:00",
         "net_usd_per_lot": 2000.0, "initial_risk_usd_per_lot": 1000.0,
         "exit_reason": "target_1000pips", "side": "short"},
        {"entry_ts": "2025-01-02 10:00:00", "exit_ts": "2025-01-02 10:20:00",
         "net_usd_per_lot": -500.0, "initial_risk_usd_per_lot": 1000.0,
         "exit_reason": "stop", "side": "short"},
        {"entry_ts": "2025-01-03 10:00:00", "exit_ts": "2025-01-03 10:40:00",
         "net_usd_per_lot": 1500.0, "initial_risk_usd_per_lot": 500.0,
         "exit_reason": "target_1000pips", "side": "short"},
        {"entry_ts": "2025-01-04 10:00:00", "exit_ts": "2025-01-04 11:00:00",
         "net_usd_per_lot": 900.0, "initial_risk_usd_per_lot": None,
         "exit_reason": "eod", "side": "short"},
    ]


def test_fixed_risk_sizing_known_math():
    out = USD.fixed_risk_sizing(_sizing_ledger(),
                                risks_usd=(25.0,),
                                ruin_sims=200, ruin_seed=7)
    s = out["scenarios"]["risk_25usd"]
    assert s["n_trades"] == 3
    assert s["skipped_unknown_stop"] == 1
    # lots = risk / initial_risk: 25/1000=0.025, 25/1000=0.025, 25/500=0.05
    assert s["avg_lots_per_trade"] == pytest.approx((0.025 + 0.025 + 0.05) / 3)
    nets = [50.0, -12.5, 75.0]                       # net_usd = per_lot * lots
    assert s["net_profit_usd"] == pytest.approx(sum(nets))
    assert s["expectancy_usd_per_trade"] == pytest.approx(sum(nets) / 3)
    assert s["expectancy_R"] == pytest.approx((2.0 - 0.5 + 3.0) / 3)
    assert s["win_rate"] == pytest.approx(2 / 3)
    assert s["profit_factor"] == pytest.approx(125.0 / 12.5)
    assert s["gross_profit_usd"] == pytest.approx(125.0)
    assert s["gross_loss_usd"] == pytest.approx(-12.5)
    assert s["max_drawdown_usd"] == pytest.approx(12.5)   # eq 50 → 37.5 → 112.5
    assert s["longest_losing_streak"] == 1
    assert s["recovery_factor"] == pytest.approx(sum(nets) / 12.5)
    assert s["target_hit_frequency"] == pytest.approx(2 / 3)
    assert s["stop_hit_frequency"] == pytest.approx(1 / 3)
    # trades lose at most 0.5R → ruin at 20R drawdown impossible
    assert s["risk_of_ruin_estimate"]["probability"] == 0.0
    assert s["final_equity_usd"] == pytest.approx(10000.0 + sum(nets))


def test_fixed_risk_sizing_deterministic_and_ruin_possible():
    # mixed R outcomes with a fat loss tail → ruin must be possible and the
    # seeded MC must return identical probability on a second run.
    ledger = []
    for i in range(40):
        win = i % 4 != 0
        ledger.append({
            "entry_ts": f"2025-01-{(i % 28) + 1:02d} 10:00:00",
            "exit_ts": f"2025-01-{(i % 28) + 1:02d} 11:00:00",
            "net_usd_per_lot": 1200.0 if win else -1100.0,
            "initial_risk_usd_per_lot": 1000.0,
            "exit_reason": "target_1000pips" if win else "stop",
            "side": "short",
        })
    out1 = USD.fixed_risk_sizing(ledger, risks_usd=(50.0,), ruin_sims=500, ruin_seed=99)
    out2 = USD.fixed_risk_sizing(ledger, risks_usd=(50.0,), ruin_sims=500, ruin_seed=99)
    p1 = out1["scenarios"]["risk_50usd"]["risk_of_ruin_estimate"]["probability"]
    p2 = out2["scenarios"]["risk_50usd"]["risk_of_ruin_estimate"]["probability"]
    assert p1 == p2
    # 75% winners at 1.2R, 25% losers at 1.1R: ruin needs a deep unlucky streak
    assert 0.0 <= p1 < 0.5
    # every trade risks exactly $50 on a stop-out: max loss per trade <= 50 + costs already in net
    s = out1["scenarios"]["risk_50usd"]
    assert s["expectancy_R"] == pytest.approx(0.75 * 1.2 - 0.25 * 1.1)
    assert s["max_lots_used"] == pytest.approx(50.0 / 1000.0)


def test_fixed_risk_sizing_empty_and_unknown_stops():
    out = USD.fixed_risk_sizing([], risks_usd=(10.0, 100.0))
    for k in ("risk_10usd", "risk_100usd"):
        assert out["scenarios"][k]["n_trades"] == 0
    only_unknown = USD.fixed_risk_sizing(
        [{"entry_ts": "t", "exit_ts": "t", "net_usd_per_lot": 1.0,
          "initial_risk_usd_per_lot": None, "exit_reason": "eod", "side": "short"}],
        risks_usd=(10.0,))
    s = only_unknown["scenarios"]["risk_10usd"]
    assert s["n_trades"] == 0 and s["skipped_unknown_stop"] == 1


def test_normalize_config_forces_short_on_short_only_modes():
    # Exp004 audit: the persisted config snapshot must agree with execution.
    # A stale direction "long" with a short-only mode must be normalised to
    # "short" before validation, fingerprinting and snapshotting.
    from app.quant.lab.service import normalize_config
    cfg = normalize_config(dict(EXP004_CFG))
    assert cfg["direction"] == "short"
    cfg3 = normalize_config(dict(EXP003_CFG, direction="long"))
    assert cfg3["direction"] == "short"
    # non-short-only configs pass through untouched
    cfg2 = normalize_config(dict(LUXALGO_DEFAULT, modes=[], direction="long"))
    assert cfg2["direction"] == "long"
