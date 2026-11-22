"""Generic point-in-time FX conversion for historical research P&L.

Design rules (extracted from the phase requirements):
- Identify the instrument's profit currency and the account currency and
  decide whether any conversion is needed at all.
- Resolve a conversion path from the broker catalog: direct quote, inverse
  quote, or a two-hop chain through an intermediate currency.
- Prices in the path use only historical candle closes at the correct
  timestamps; a rate becomes effective when its source candle *closes*
  (no-lookahead: the close is never applied inside its own candle).
- Missing or stale historical rates are rejected; current exchange rates
  are never substituted for historical ones.
- Series are cached on disk under data/fx_cache so experiments do not
  download the same conversion history repeatedly.

Read-only: this module never places orders and never mutates broker state
beyond `symbol_select`, which only enables history display.
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path

CACHE_DIR = Path(__file__).resolve().parents[2] / 'data' / 'fx_cache'
# A resolved rate may stay valid across FX-closed periods (evenings, weekends,
# holidays) until the next quote completes. Extension beyond this limit is
# rejected as "stale"; it is configurable per experiment.
DEFAULT_MAX_STALE_SECONDS = 4 * 86400  # covers a long weekend of closed FX


class FxConversionError(ValueError):
    """Raised when no verified point-in-time conversion rate exists."""

    def __init__(self, kind, timestamp, detail=''):
        self.kind = kind          # 'missing_history' | 'stale' | 'nonpositive' | 'no_path'
        self.timestamp = timestamp
        self.detail = detail
        super().__init__(self.message())

    def message(self):
        stamp = datetime.fromtimestamp(self.timestamp, timezone.utc).isoformat() if self.timestamp else 'n/a'
        return f'No usable point-in-time FX conversion ({self.kind}) at {stamp}: {self.detail}'


def find_conversion_path(catalog, profit_currency, account_currency, max_hops=2):
    """Resolve the cheapest route profit -> account using broker symbol metadata.

    Each hop is ``(symbol_name, inverted)``: the hop rate is the quoted close
    when the symbol quotes ``other -> next`` directly, or its reciprocal when
    inverted. Breadth-first search guarantees the shortest chain; among equal
    depths direct hops (not inverted) and lower symbol names win.

    Returns a list of ``(symbol_name, inverted)`` hops in conversion order:
    one hop for direct/inverse quotes, two hops through an intermediate
    currency when no one-hop quote exists, empty when no conversion is needed,
    or ``None`` when the catalog cannot price profit -> account.
    """
    if not profit_currency or not account_currency:
        return None
    if profit_currency == account_currency:
        return []
    if not catalog:
        return None
    edges = {}
    for sym in catalog:
        base = getattr(sym, 'currency_base', '')
        quote = getattr(sym, 'currency_profit', '')
        if not base or not quote or base == quote:
            continue
        edges.setdefault(base, []).append((quote, sym.name, False))
        edges.setdefault(quote, []).append((base, sym.name, True))
    frontier = [(profit_currency, [])]
    visited = {profit_currency}
    for _ in range(max_hops):
        next_frontier = []
        for current, path in frontier:
            for nxt, name, inverted in sorted(edges.get(current, []), key=lambda hop: (hop[2], hop[1])):
                if nxt == account_currency:
                    return path + [(name, inverted)]
                if nxt not in visited:
                    visited.add(nxt)
                    next_frontier.append((nxt, path + [(name, inverted)]))
        frontier = next_frontier
    return None


def _field(row, name):
    """Read a field from either a mapping-style row (numpy void) or an object."""
    try:
        return row[name]
    except TypeError:
        return getattr(row, name)


def rates_from_candles(rows, inverse, interval, *, start=None, end=None):
    """Build {effective_timestamp: rate} from raw broker candles.

    The close of a candle is only known at its end, so the rate becomes
    effective at ``open + interval``. This is the same no-lookahead contract
    sources.mt5_snapshot has always used.
    """
    rates = {}
    for row in rows:
        open_ts = int(_field(row, 'time'))
        close = float(_field(row, 'close'))
        if not math.isfinite(close) or close <= 0:
            continue
        effective = open_ts + interval
        if start is not None and effective < start:
            continue
        if end is not None and effective > end:
            continue
        price = 1.0 / close if inverse else close
        if math.isfinite(price) and price > 0:
            rates[effective] = price
    return rates


def compose_rates(chain_series):
    """Multiply aligned hop series into one combined rate dict.

    A combined rate is produced only at timestamps where every hop has a rate;
    the strict intersection avoids silently stretching one hop's staleness
    beyond what the other hops can confirm.
    """
    combined = dict(chain_series[0])
    for other in chain_series[1:]:
        merged = {}
        for ts, rate in combined.items():
            next_rate = other.get(ts)
            if next_rate is not None:
                value = rate * next_rate
                if math.isfinite(value) and value > 0:
                    merged[ts] = value
        combined = merged
    return combined


class HistoricalFxConverter:
    """Deterministic point-in-time lookup over one combined rate series.

    ``rates`` maps effective timestamp -> profit-to-account rate. A rate stays
    valid from its effective timestamp until the next rate becomes effective;
    lookups older than ``max_stale_seconds`` reject, so no lookup is ever
    answered with a rate state that did not exist at that historical moment.
    """

    def __init__(self, rates, max_stale_seconds=DEFAULT_MAX_STALE_SECONDS):
        self.times = sorted(rates)
        self.rates = rates
        if max_stale_seconds is None or max_stale_seconds <= 0:
            raise ValueError('max_stale_seconds must be a positive staleness bound')
        self.max_stale_seconds = int(max_stale_seconds)

    def __len__(self):
        return len(self.times)

    def lookup(self, timestamp):
        """Return (rate, effective_timestamp, staleness_seconds)."""
        i = bisect_right(self.times, timestamp) - 1
        if i < 0:
            raise FxConversionError('missing_history', timestamp,
                                    'request predates the first historical conversion rate')
        effective = self.times[i]
        staleness = timestamp - effective
        if staleness > self.max_stale_seconds:
            raise FxConversionError('stale', timestamp,
                                    f'rate is {staleness}s old (limit {self.max_stale_seconds}s)')
        return self.rates[effective], effective, staleness

    def rate(self, timestamp):
        return self.lookup(timestamp)[0]

    def staleness_report(self, timestamps):
        """Classify every requested timestamp; never fabricates rates."""
        report = {'lookups': len(timestamps), 'ok': 0, 'stale': 0, 'missing_history': 0,
                  'errors': [], 'max_staleness_seconds': None, 'max_stale_at': None}
        for ts in timestamps:
            try:
                _, _, staleness = self.lookup(ts)
            except FxConversionError as exc:
                report[exc.kind] += 1
                if len(report['errors']) < 10:
                    report['errors'].append(exc.message())
                continue
            report['ok'] += 1
            if report['max_staleness_seconds'] is None or staleness > report['max_staleness_seconds']:
                report['max_staleness_seconds'] = staleness
                report['max_stale_at'] = ts
        return report

    def required_max_staleness(self, timestamps):
        """Smallest staleness bound that serves every timestamp, or None."""
        bound = 0
        for ts in timestamps:
            i = bisect_right(self.times, ts) - 1
            if i < 0:
                return None
            bound = max(bound, ts - self.times[i])
        return bound


def cache_path(chain_names, interval, start, end):
    key = hashlib.sha256(json.dumps([chain_names, interval, start, end], sort_keys=True).encode()).hexdigest()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return CACHE_DIR / f"{key}.json"


def fetch_conversion(mt5, chain, interval, start, end, use_cache=True):
    """Fetch (or reuse) historical candles for each hop and compose the series."""
    if not chain:
        return 'identity', {}
    names = [name for name, _ in chain]
    cache = cache_path(names, interval, start, end)
    if use_cache and cache.exists():
        payload = json.loads(cache.read_text())
        rates = {int(ts): float(rate) for ts, rate in payload['rates'].items()}
        if rates:
            return payload['source'], rates
    chain_series, sources = [], []
    for symbol_name, inverted in chain:
        rows = mt5.copy_rates_range(
            symbol_name,
            _timeframe_for_interval(mt5, interval),
            datetime.fromtimestamp(start - 2 * interval, timezone.utc),
            datetime.fromtimestamp(end, timezone.utc),
        )
        if rows is None or len(rows) == 0:
            continue
        rates = rates_from_candles(rows, inverted, interval, start=start, end=end)
        if not rates:
            continue
        chain_series.append(rates)
        sources.append(symbol_name)
    if len(chain_series) != len(chain):
        return 'unavailable: ' + ','.join(names), {}
    combined = compose_rates(chain_series)
    if combined and use_cache:
        cache.write_text(json.dumps({'source': '+'.join(sources), 'interval': interval,
                                     'start': start, 'end': end,
                                     'rates': {str(ts): r for ts, r in combined.items()}},
                                    sort_keys=True))
    return '+'.join(sources), combined


def _timeframe_for_interval(mt5, interval):
    mapping = {
        60: 'TIMEFRAME_M1', 300: 'TIMEFRAME_M5', 900: 'TIMEFRAME_M15',
        1800: 'TIMEFRAME_M30', 3600: 'TIMEFRAME_H1', 14400: 'TIMEFRAME_H4',
        86400: 'TIMEFRAME_D1', 604800: 'TIMEFRAME_W1',
    }
    name = mapping.get(interval, 'TIMEFRAME_M1')
    return getattr(mt5, name)


def fx_granularity_for(interval, available=(60, 300, 900, 1800, 3600, 14400, 86400, 604800)):
    """Largest standard FX timeframe that divides the instrument interval evenly.

    Divisibility keeps rate keys (candle open + granularity) valid for the whole
    instrument bar: the rate is known by the instrument bar's close exactly when
    its effective timestamp is reached, so no granularity mismatch can create
    look-ahead or unneeded staleness.
    """
    fitting = [g for g in available if g <= interval and interval % g == 0]
    return max(fitting) if fitting else min(available)


def resolve_for_symbol(mt5, symbol, account_currency, interval, start, end,
                       use_cache=True, max_stale_seconds=None):
    """One-call service: decide, retrieve, compose and validate conversion.

    Returns a dict describing the resolution (or the explicit reason none is
    possible). Never returns a fabricated or current rate.
    """
    info = mt5.symbol_info(symbol)
    if info is None:
        return {'required': False, 'status': 'symbol_unavailable'}
    profit_currency = getattr(info, 'currency_profit', '')
    catalog = mt5.symbols_get()
    if catalog is None:
        return {'required': profit_currency != account_currency, 'status': 'catalog_unavailable'}
    chain = find_conversion_path(catalog, profit_currency, account_currency)
    result = {'required': profit_currency != account_currency,
              'profit_currency': profit_currency, 'account_currency': account_currency,
              'chain': [name for name, _ in (chain or [])]}
    if not chain:
        result.update(status='no_path' if profit_currency != account_currency else 'identity')
        return result
    granularity = fx_granularity_for(interval)
    source, rates = fetch_conversion(mt5, chain, granularity, start, end, use_cache)
    result['fx_source'] = source
    result['fx_granularity_seconds'] = granularity
    if not rates:
        result.update(status='missing_history')
        return result
    stale_limit = (max_stale_seconds if max_stale_seconds is not None
                   else max(2 * interval, 2 * 86400))
    converter = HistoricalFxConverter(rates, stale_limit)
    # Coverage is measured over the instrument's own trading timestamps.
    instrument_rows = mt5.copy_rates_range(
        symbol, _timeframe_for_interval(mt5, interval),
        datetime.fromtimestamp(start, timezone.utc),
        datetime.fromtimestamp(end, timezone.utc))
    instrument_times = ([] if instrument_rows is None
                        else [int(r['time']) for r in instrument_rows])
    result['coverage'] = converter.staleness_report(instrument_times)
    result['rate_count'] = len(rates)
    result['status'] = 'ok'
    result['max_stale_seconds'] = stale_limit
    return result
