"""Phase 1 live audit: historical FX conversion against the connected demo terminal.

Read-only: symbol_info, symbols_get, copy_rates_range and order_calc_profit
(a pure calculation). No order_send / runner activation.
"""
import json
import sys
from datetime import datetime, timezone
from bisect import bisect_right
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

try:
    import MetaTrader5 as mt5
except ImportError:
    mt5 = None

import app.quant.fx as fx

SYMBOLS = ("EURUSD", "GBPUSD", "XAUUSD", "Germany 40",
           "Volatility 75 Index", "Crash 1000 Index", "Step Index")
INTERVAL = 300  # M5 baseline; H1 exercised separately


def probe(symbol, interval):
    """Resolve the conversion path and fetch + cache the historical series."""
    info = mt5.symbol_info(symbol)
    if info is None:
        return {"status": "symbol_unavailable"}
    account = mt5.account_info()
    profit, account_ccy = info.currency_profit, account.currency
    catalog = mt5.symbols_get()
    chain = fx.find_conversion_path(catalog, profit, account_ccy)
    row = {"profit_currency": profit, "account_currency": account_ccy,
           "required": profit != account_ccy,
           "chain": [name for name, _ in (chain or [])]}
    if not row["required"]:
        row["status"] = "identity"
        return row
    if not chain:
        row["status"] = "no_path"
        return row
    # Instrument history window: last ~10,000 bars at this interval.
    period = getattr(mt5, f"TIMEFRAME_{ {60:'M1',300:'M5',900:'M15',3600:'H1'}[interval] }")
    recent = mt5.copy_rates_from_pos(symbol, period, 0, 2)
    if recent is None or not len(recent):
        row["status"] = "no_instrument_history"
        return row
    newest_open = int(recent[0]["time"])
    start = newest_open - 9998 * interval
    end = newest_open - interval  # last closed candle
    source, rates = fx.fetch_conversion(mt5, chain, interval, start, end)
    row["fx_source"] = source
    row["rate_count"] = len(rates)
    if not rates:
        row["status"] = "missing_history"
        return row
    converter = fx.HistoricalFxConverter(rates, max_stale_seconds=max(2 * interval, 2 * 86400))
    instrument = mt5.copy_rates_range(symbol, period,
                                      datetime.fromtimestamp(start, timezone.utc),
                                      datetime.fromtimestamp(end, timezone.utc))
    instrument_times = [] if instrument is None else [int(r["time"]) for r in instrument]
    coverage = converter.staleness_report(instrument_times)
    row["coverage"] = coverage
    row["status"] = "ok" if coverage["missing_history"] == 0 and coverage["stale"] == 0 \
        else "partial_coverage"
    # Strict no-extension bound for comparison.
    strict = fx.HistoricalFxConverter(rates, max_stale_seconds=2 * interval)
    row["strict_within_2_intervals"] = coverage["lookups"] - (
        strict.staleness_report(instrument_times)["ok"])
    row["minimal_staleness_bound"] = converter.required_max_staleness(instrument_times)
    return row


def cross_check_with_mt5(symbol, interval=300):
    """Compare our linear conversion against MT5's own profit calculation.

    order_calc_profit for 1 lot moved one point. MT5 uses the live quote for
    conversion, so the comparison is directional: our converter's latest
    no-lookahead rate vs the broker's current tick. Documented, not hidden.
    """
    info = mt5.symbol_info(symbol)
    account = mt5.account_info()
    if info is None or info.currency_profit == account.currency:
        return {"applicable": False, "reason": "profit currency equals account currency"}
    catalog = mt5.symbols_get()
    chain = fx.find_conversion_path(catalog, info.currency_profit, account.currency)
    if not chain:
        return {"applicable": False, "reason": "no conversion path"}
    period = getattr(mt5, f"TIMEFRAME_{ {60:'M1',300:'M5'}[interval] }")
    recent = mt5.copy_rates_from_pos(symbol, period, 0, 260)
    if recent is None or not len(recent):
        return {"applicable": False, "reason": "no instrument history"}
    newest_open = int(recent[0]["time"])
    start, end = newest_open - 258 * interval, newest_open - interval
    _, rates = fx.fetch_conversion(mt5, chain, interval, start, end,
                                   use_cache=(interval != 300))
    if not rates:
        return {"applicable": False, "reason": "no historical conversion series"}
    if len(chain) == 1 and chain[0][1]:
        pass  # inverse hop rate composition handled inside fetch_conversion
    converter = fx.HistoricalFxConverter(rates, max_stale_seconds=2 * 86400)
    times = [int(r["time"]) for r in recent]
    try:
        rate, effective, staleness = converter.lookup(times[0])
    except fx.FxConversionError as exc:
        return {"applicable": False, "reason": exc.message()}
    tick = mt5.symbol_info_tick(symbol)
    one_unit = mt5.order_calc_profit(mt5.ORDER_TYPE_BUY, symbol, 1.0, tick.ask, tick.ask + info.point)
    expected = info.trade_contract_size * info.point * rate
    return {
        "applicable": one_unit is not None and abs(one_unit) > 1e-12,
        "mt5_order_calc_profit_per_point_usd": one_unit,
        "our_contract_size_x_historical_rate": expected,
        "rate_effective": datetime.fromtimestamp(effective, timezone.utc).isoformat(),
        "rate_staleness_seconds": staleness,
        "note": "MT5 converts with the live quote; ours uses the last closed candle: small drift expected",
        "relative_difference": (abs(one_unit - expected) / abs(one_unit)) if one_unit else None,
    }


def main():
    if mt5 is None:
        print(json.dumps({"error": "MetaTrader5 package unavailable"}))
        return 2
    if not mt5.initialize():
        print(json.dumps({"error": "MT5 initialize failed", "terminal": mt5.last_error()}))
        return 2
    output = {"captured_at": datetime.now(timezone.utc).isoformat(),
              "server": mt5.account_info().server,
              "account_currency": mt5.account_info().currency, "m5": {}, "h1": {},
              "order_calc_cross_check": {}}
    try:
        for symbol in SYMBOLS:
            output["m5"][symbol] = probe(symbol, 300)
            output["h1"][symbol] = probe(symbol, 3600)
        # Linear cross-checks: direct (Germany 40 EUR->USD) and inverse (USDJPY JPY->USD).
        for symbol in ("Germany 40", "USDJPY", "EURJPY"):
            if mt5.symbol_info(symbol) is not None:
                output["order_calc_cross_check"][symbol] = cross_check_with_mt5(symbol)
    finally:
        mt5.shutdown()
    print(json.dumps(output, indent=2, sort_keys=True,
                     default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
