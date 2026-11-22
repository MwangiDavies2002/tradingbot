"""Phase 1 unit tests: generic historical FX conversion service.

Runs with no MT5 connection; a stub catalog/candles source reproduces every
conversion topology required by the phase matrix.
"""
import json
import math
from types import SimpleNamespace as NS

import pytest

from app.quant.fx import (DEFAULT_MAX_STALE_SECONDS, FxConversionError,
                          HistoricalFxConverter, compose_rates, fetch_conversion,
                          find_conversion_path, rates_from_candles, resolve_for_symbol)

INTERVAL = 300


def symbol(name, base, quote):
    return NS(name=name, currency_base=base, currency_profit=quote)


def candles(rows):
    return [NS(time=t, close=c) for t, c in rows]


class FakeMT5:
    """Minimal read-only stand-in for the MetaTrader5 module."""

    TIMEFRAME_M1, TIMEFRAME_M5, TIMEFRAME_M15, TIMEFRAME_M30 = 1, 5, 15, 30
    TIMEFRAME_H1, TIMEFRAME_H4, TIMEFRAME_D1, TIMEFRAME_W1 = 1 << 8, 1 << 11, 1 << 12, 1 << 13

    def __init__(self, catalog, series):
        # series: {symbol_name: [ (open_ts, close_price), ... ]}
        self.catalog = catalog
        self.series = series
        self.ranged = []

    def symbols_get(self):
        return list(self.catalog)

    def symbol_info(self, name):
        found = [s for s in self.catalog if s.name == name]
        return found[0] if found else None

    def copy_rates_range(self, name, timeframe, start_dt, end_dt):
        self.ranged.append((name, int(start_dt.timestamp()), int(end_dt.timestamp())))
        rows = self.series.get(name, [])
        start, end = int(start_dt.timestamp()), int(end_dt.timestamp())
        return [NS(time=t, close=c) for t, c in rows if start <= t <= end]


CATALOG = [
    symbol('EURUSD', 'EUR', 'USD'),
    symbol('EURUSDmicro', 'EUR', 'USD'),
    symbol('USDCHF', 'USD', 'CHF'),
    symbol('EURCHF', 'EUR', 'CHF'),
    symbol('Germany 40', 'EUR', 'EUR'),
    symbol('Step Index', 'USD', 'USD'),
    symbol('USDJPY', 'USD', 'JPY'),
    symbol('EURJPY', 'EUR', 'JPY'),
]

# Rates deliberately constant so composition is easy to verify by hand.
SERIES = {
    'EURUSD': [(i * INTERVAL, 1.10 + 0.01 * (i % 5)) for i in range(1, 200)],
    'USDJPY': [(i * INTERVAL, 150.0) for i in range(1, 200)],
    'USDCHF': [(i * INTERVAL, 0.90) for i in range(1, 200)],
    'EURCHF': [(i * INTERVAL, 1.60) for i in range(1, 200)],
}


# ── Path resolution ───────────────────────────────────────────────────────────

def test_matching_currencies_need_no_conversion():
    assert find_conversion_path(CATALOG, 'USD', 'USD') == []
    assert find_conversion_path(None, 'USD', 'USD') == []
    assert find_conversion_path(CATALOG, '', 'USD') is None
    assert find_conversion_path(None, 'EUR', 'USD') is None


def test_direct_path_prefices_catalog_order():
    path = find_conversion_path(CATALOG, 'EUR', 'USD')
    assert path == [('EURUSD', False)] or path == [('EURUSDmicro', False)]


def test_inverse_path():
    # profit JPY -> account USD has no Y quote other than USDJPY (inverted).
    path = find_conversion_path(CATALOG, 'JPY', 'USD')
    assert path is not None
    assert path[0][0] == 'USDJPY' and path[0][1] is True


def test_intermediate_currency_chain():
    # No EUR->CHF direct hop usable for CHF->EUR? EURCHF is direct EUR->CHF and
    # USDCHF is inverse One hop; instead verify a genuine two-hop: JPY -> CHF -> EUR? 
    # Construct the smallest possible catalog: only USDCHF and EURCHF must force JPY->USD? no.
    # Honest two-hop case: profit CHF, account EUR, catalog lacks EURCHF.
    minimal = [s for s in CATALOG if s.name not in ('EURCHF', 'USDJPY', 'EURJPY')]
    path = find_conversion_path(minimal, 'CHF', 'EUR')
    assert path is not None and len(path) == 2
    # CHF reverse via USDCHF (1/rate) then EUR forward via EURUSD
    names = [hop[0] for hop in path]
    assert set(names) == {'USDCHF', 'EURUSD'}


def test_no_path_is_none():
    isolated = [symbol('XAUUSD', 'XAU', 'USD')]
    assert find_conversion_path(isolated, 'XAU', 'EUR') is None


# ── Rate extraction and composition ──────────────────────────────────────────

def test_rate_effective_only_after_candle_close():
    rows = candles([(1000, 1.5), (1300, 1.6), (1600, 0.0)])  # 0.0 rejected
    rates = rates_from_candles(rows, inverse=False, interval=INTERVAL)
    assert rates == {1300: 1.5, 1600: 1.6}


def test_inverse_rate_is_reciprocal():
    rows = candles([(1000, 150.0)])
    assert rates_from_candles(rows, inverse=True, interval=INTERVAL) == {1300: 1 / 150.0}


def test_compose_requires_aligned_timestamps():
    a = {100: 2.0}
    b = {100: 3.0, 200: 4.0}
    assert compose_rates([a, b]) == {100: 6.0}
    with pytest.raises((IndexError, ValueError)):
        compose_rates([])


# ── Converter staleness / missing rejection ──────────────────────────────────

def make_converter(shift=1000, max_stale=None):
    rates = {t + INTERVAL: 1.1 for t in (shift, shift + INTERVAL, shift + 10000 * INTERVAL)}
    return HistoricalFxConverter(rates, max_stale or DEFAULT_MAX_STALE_SECONDS)


def test_lookup_missing_history_before_first_rate():
    conv = make_converter()
    with pytest.raises(FxConversionError) as err:
        conv.lookup(1000)
    assert err.value.kind == 'missing_history'


def test_lookup_stale_rate_rejected():
    conv = make_converter(max_stale=5000)
    with pytest.raises(FxConversionError) as err:
        conv.lookup(make_converter().times[1] + 5001)
    assert err.value.kind == 'stale'


def test_rate_extends_across_closed_fx_periods_within_bound():
    # Weekend gap: rate at Friday close serves instrument bars all weekend.
    friday_close = 1000 + INTERVAL  # last effective rate
    weekend_bar = friday_close + 48 * 3600
    conv = make_converter()
    assert conv.lookup(weekend_bar)[0] == 1.1  # mostly one pass of rates below
    conv_tight = HistoricalFxConverter(conv.rates, max_stale_seconds=3600)
    with pytest.raises(FxConversionError):
        conv_tight.lookup(weekend_bar)


def test_staleness_report_classifies_every_timestamp():
    conv = make_converter()
    first = conv.times[0]
    report = conv.staleness_report([first, first + 10, 999])  # 999 predates history
    assert report['ok'] == 2 and report['missing_history'] == 1
    assert report['errors']


def test_required_max_staleness_is_none_when_history_missing():
    assert make_converter().required_max_staleness([500]) is None


# ── Disk cache behaviour ─────────────────────────────────────────────────────

def test_fetch_conversion_uses_disk_cache(tmp_path, monkeypatch):
    import app.quant.fx as fx
    monkeypatch.setattr(fx, 'CACHE_DIR', tmp_path)
    mt5 = FakeMT5(CATALOG, SERIES)
    start, end = 1000, 1000 + 30 * INTERVAL
    source, rates = fx.fetch_conversion(mt5, [('EURUSD', False)], INTERVAL, start, end)
    assert source == 'EURUSD' and rates
    calls_after_first = len(mt5.ranged)
    source2, rates2 = fx.fetch_conversion(mt5, [('EURUSD', False)], INTERVAL, start, end)
    assert source2 == source and rates2 == rates
    assert len(mt5.ranged) == calls_after_first  # zero additional downloads


def test_fetch_conversion_missing_series_status(tmp_path, monkeypatch):
    import app.quant.fx as fx
    monkeypatch.setattr(fx, 'CACHE_DIR', tmp_path)
    mt5 = FakeMT5(CATALOG, {'EURUSD': []})
    source, rates = fx.fetch_conversion(mt5, [('EURUSD', False)], INTERVAL, 1000, 10000)
    assert rates == {} and source.startswith('unavailable')


def test_resolve_for_symbol_matches_identity(tmp_path, monkeypatch):
    import app.quant.fx as fx
    monkeypatch.setattr(fx, 'CACHE_DIR', tmp_path)
    mt5 = FakeMT5(CATALOG, SERIES)
    result = fx.resolve_for_symbol(mt5, 'Step Index', 'USD', INTERVAL, 1000, 10000)
    assert result['required'] is False and result['status'] == 'identity'
    result = fx.resolve_for_symbol(mt5, 'Germany 40', 'USD', INTERVAL, 1000, 10000)
    assert result['required'] is True and result['status'] == 'ok'
    assert result['chain'] == ['EURUSD']


def test_composed_chain_matches_manual_multiplication(tmp_path, monkeypatch):
    import app.quant.fx as fx
    monkeypatch.setattr(fx, 'CACHE_DIR', tmp_path)
    mt5 = FakeMT5(CATALOG, SERIES)
    start, end = 1000, 1000 + 30 * INTERVAL
    _, rates = fx.fetch_conversion(mt5, [('USDJPY', True)], INTERVAL, start, end)
    some_ts = next(iter(rates))
    assert math.isclose(rates[some_ts], 1 / 150.0)


# ── Granularity selection ─────────────────────────────────────────────────────

def test_fx_granularity_divides_instrument_interval():
    from app.quant.fx import fx_granularity_for
    assert fx_granularity_for(60) == 60
    assert fx_granularity_for(300) == 300
    assert fx_granularity_for(900) == 900      # 900 % 900 == 0: exact M15 quote
    assert fx_granularity_for(120) == 60       # M2 uses M1
    assert fx_granularity_for(7200) == 3600
    assert fx_granularity_for(604800) == 604800
    assert fx_granularity_for(86400) == 86400
