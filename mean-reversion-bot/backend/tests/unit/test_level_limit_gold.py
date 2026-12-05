import pandas as pd

from app.quant import level_limit_gold as L


def _bars(days):
    return pd.DataFrame({"timestamp": pd.to_datetime(days, utc=True), "open": [100] * len(days),
                         "high": [110 + i for i in range(len(days))], "low": [90 - i for i in range(len(days))],
                         "close": [100] * len(days), "volume": [1] * len(days)})


def test_prior_levels_are_not_available_inside_their_source_period():
    bars = _bars(["2026-01-01 12:00", "2026-01-01 23:45", "2026-01-02 00:00"])
    levels = L.prior_period_levels(bars)
    day_low = next(x for x in levels if x.kind == "prior_day_low")
    assert day_low.price == 90
    assert day_low.available_at == pd.Timestamp("2026-01-02 00:00", tz="UTC")


def test_correct_bid_ask_limit_fill_and_slippage():
    quote = pd.Series({"bid": 100.0, "ask": 100.2})
    assert L.fill_limit("buy", 100.2, quote, 0.1) == 100.3
    assert L.fill_limit("buy", 100.1, quote) is None
    assert L.fill_limit("sell", 100.0, quote, 0.1) == 99.9
    assert L.fill_limit("sell", 100.1, quote) is None


def test_expiry_rerolls_once_and_respects_cap(monkeypatch):
    config = L.LevelLimitGoldConfig(use_zscore_filter=False, use_regime_gate=False,
                                    order_ttl_bars=1, max_rerolls=1, approach_distance=2,
                                    tp_pips=10, reroll_pips=5)
    frame = _bars(["2026-01-02 00:00", "2026-01-02 00:15", "2026-01-02 00:30"])
    for name, value in {"atr": 2.0, "z": 0.0, "vr": 0.5, "hurst": 0.0, "half_life": 1.0}.items(): frame[name] = value
    level = L.Level("test_low", "buy", 99.0, frame.timestamp.iloc[0])
    monkeypatch.setattr(L, "add_indicators", lambda *_: frame)
    monkeypatch.setattr(L, "prior_period_levels", lambda *_: [level])
    monkeypatch.setattr(L, "prior_session_levels", lambda *_: [])
    log = L.LevelLimitGold(config).run(frame)
    cancelled = log[log.outcome == "cancelled"]
    assert list(cancelled.reroll_count) == [0, 1]
    assert len(cancelled) == 2


def test_tp_arithmetic_for_each_side():
    c = L.LevelLimitGoldConfig(tp_pips=1000, pip_size_usd=0.10)
    buy = L.PendingOrder(L.Level("x", "buy", 2000, pd.Timestamp("2026-01-01", tz="UTC")), "buy", 2000, 1, 2100, pd.Timestamp("2026-01-01", tz="UTC"), 1, 0, {})
    sell = L.PendingOrder(L.Level("x", "sell", 2000, pd.Timestamp("2026-01-01", tz="UTC")), "sell", 2000, 1, 1900, pd.Timestamp("2026-01-01", tz="UTC"), 1, 0, {})
    assert buy.tp == buy.entry + c.tp_pips * c.pip_size_usd
    assert sell.tp == sell.entry - c.tp_pips * c.pip_size_usd
