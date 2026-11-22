"""Phase 4 audit: trading-cost verification from the connected MT5 terminal.

Read-only: symbol_info + historical bar spreads (the `spread` column recorded
per bar by the terminal IS historical broker spread data). No orders.

For each symbol reports, with source + confidence status:
  - historical spread: quantiles of the per-bar spread column (points and
    price units) over the most recent --bars candles per timeframe
  - commission: whatever the terminal exposes (not part of the MT5 Python
    symbol_info schema on most brokers) -> typically unverifiable here
  - swap / financing: swap_long / swap_short / swap_rollover3days + swap_mode
  - slippage: not observable from bar/tick snapshots here -> unverifiable
  - contract rules: contract size, tick size/value, calc mode, stops level,
    volume constraints

Anything unverifiable is marked status="unverified" and stays cost-unverified
for qualification (unknown costs are never treated as zero).

Results -> data/bench/costs_matrix.json
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

try:
    import MetaTrader5 as mt5
except ImportError:
    print("MetaTrader5 package not available", file=sys.stderr)
    sys.exit(1)

SYMBOLS = ("EURUSD", "GBPUSD", "XAUUSD", "Germany 40",
           "Volatility 75 Index", "Crash 1000 Index", "Step Index")
TIMEFRAMES = ("M1", "M5", "M15", "H1")
OUT = BACKEND_ROOT / "data" / "bench" / "costs_matrix.json"

SWAP_MODES = {
    0: "points", 1: "symbol_base_currency", 2: "interest_margin_currency",
    3: "interest_open_price", 4: "ticks_open_price", 5: "usd_per_tick_per_lot",
}


def spread_stats(symbol, tf_name, bars):
    tf = getattr(mt5, f"TIMEFRAME_{tf_name}", None)
    if tf is None:
        return None
    from numpy import concatenate
    parts = []
    for k in range(3):  # up to 30k bars
        rates = mt5.copy_rates_from_pos(symbol, tf, k * bars, bars)
        if rates is None or len(rates) == 0:
            break
        parts.append(np.asarray(rates["spread"], dtype=float))
        if len(rates) < bars:
            break
    if not parts:
        return None
    sp = concatenate(parts)
    info = mt5.symbol_info(symbol)
    point = info.point if info else None
    nonzero = sp[sp > 0]
    def q(a, p):
        return float(np.quantile(a, p)) if len(a) else None
    return {
        "bars_sampled": int(len(sp)),
        "nonzero_ratio": round(float((sp > 0).mean()), 4),
        "points_median": q(sp, 0.5), "points_mean": round(float(sp.mean()), 2),
        "points_p90": q(sp, 0.9), "points_max": float(sp.max()),
        "price_median": None if point is None else q(sp, 0.5) * point,
        "price_mean": None if point is None else round(float(sp.mean()) * point, 8),
        "source": "MT5 per-bar `spread` column (terminal-recorded)",
        "confidence": "high (terminal-recorded,full history)" if len(nonzero) else "none (all zero — possibly synthetic)",
        "status": "verified_from_history" if len(nonzero) else "unverified_zero_only",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bars", type=int, default=10000)
    args = ap.parse_args()
    if not mt5.initialize():
        print(f"MT5 initialize failed: {mt5.last_error()}", file=sys.stderr)
        sys.exit(1)
    out = {"captured_at": datetime.now(timezone.utc).isoformat(), "symbols": {}}
    for symbol in SYMBOLS:
        info = mt5.symbol_info(symbol)
        if info is None:
            out["symbols"][symbol] = {"status": "symbol_unavailable"}
            continue
        mt5.symbol_select(symbol, True)
        row = {}

        # ── swap / financing ──────────────────────────────────────────────
        mode = getattr(info, "swap_mode", None)
        row["swap"] = {
            "swap_mode": mode,
            "swap_mode_name": SWAP_MODES.get(mode, f"unknown({mode})"),
            "swap_long": getattr(info, "swap_long", None),
            "swap_short": getattr(info, "swap_short", None),
            "swap_rollover3days": getattr(info, "swap_rollover3days", None),
            "source": "MT5 symbol_info (live terminal)",
            "confidence": "high for CURRENT rates; historical swap values not exposed",
            "status": "verified_current_only",
        }

        # ── commission ────────────────────────────────────────────────────
        row["commission"] = {
            "status": "unverified",
            "source": "MT5 Python symbol_info does not expose commission; "
                      "requires broker tariff sheet or account statement",
        }

        # ── slippage ──────────────────────────────────────────────────────
        row["slippage"] = {
            "status": "unverified",
            "source": "not observable from candle history; requires tick-by-tick "
                      "execution studies or broker disclosure",
        }

        # ── contract rules ────────────────────────────────────────────────
        row["contract"] = {
            "contract_size": info.trade_contract_size,
            "tick_size": info.trade_tick_size,
            "tick_value": getattr(info, "trade_tick_value", None),
            "point": info.point, "digits": info.digits,
            "calc_mode": info.trade_calc_mode,
            "volume_min": info.volume_min, "volume_max": info.volume_max,
            "volume_step": info.volume_step,
            "stops_level_points": getattr(info, "trade_stops_level", None),
            "profit_currency": info.currency_profit,
            "source": "MT5 symbol_info (live terminal)",
            "confidence": "high", "status": "verified",
        }

        # ── historical spread per timeframe ───────────────────────────────
        row["spread"] = {}
        for tf_name in TIMEFRAMES:
            t0 = time.perf_counter()
            row["spread"][tf_name] = spread_stats(symbol, tf_name, args.bars)
            print(f"{symbol} {tf_name} spread done in {time.perf_counter()-t0:.1f}s", flush=True)

        out["symbols"][symbol] = row
        print(f"== {symbol} done", flush=True)
    mt5.shutdown()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1))
    print(f"saved: {OUT}")


if __name__ == "__main__":
    main()
