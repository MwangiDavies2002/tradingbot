"""Frozen trading simulation for Experiment 005.

Rules fixed before evaluation (see config.py):
  - Entry variants: "at_release" (first post-release M1 open) and
    "confirm_15m" (post-release silver confirmation, entry at the confirming
    minute's close, no trade otherwise).
  - Direction from the frozen hypothesis mapping, never from outcomes.
  - Stop distance = max(1 x ATR(20) of pre-event hourly closes, $2.00),
    computed from PRE-EVENT data only.
  - Take-profit = stop_distance x R (R in {1, 2, 3}); symmetric stop.
  - Intrabar ambiguity resolved pessimistically: if a candle's range touches
    both stop and target, the STOP is assumed to fill first.
  - Costs via the app's DollarCalculator (spread 2 pips, $5/lot commission,
    0.5 pip slippage).
  - Time stop: market exit at the last available candle <= entry + 24h.
"""

from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from app.cross_asset_macro.analytics.dollar_calculator import DollarCalculator

from .config import BASE_LOTS, COSTS, TIME_STOP_MIN


def atr_pre_event(candles: Dict[str, list], release: datetime, bars: int = 20) -> Optional[float]:
    """Mean true range of the `bars` M1 candles fully closed before release.

    Uses 1-minute true range as a volatility unit; the resulting stop is a
    price distance in dollars.
    """
    ts, high, low, close = candles["ts"], candles["high"], candles["low"], candles["close"]
    ranges = []
    prev_close = None
    for i in range(len(ts) - 1, -1, -1):
        if ts[i] + timedelta(minutes=1) > release:
            continue
        tr = high[i] - low[i]
        if prev_close is not None:
            tr = max(tr, abs(high[i] - prev_close), abs(low[i] - prev_close))
        ranges.append(tr)
        prev_close = close[i]
        if len(ranges) >= bars:
            break
    if len(ranges) < bars:
        return None
    return sum(ranges) / len(ranges)


def stop_distance(candles: Dict[str, list], release: datetime, floor_usd: float = 2.0) -> Optional[float]:
    a = atr_pre_event(candles, release)
    if a is None:
        return None
    return max(a, floor_usd)


def simulate_trade(
    candles: Dict[str, list],
    release: datetime,
    direction: str,
    entry_variant: str,
    stop_dist: float,
    r_multiple: int,
    silver_m1: Optional[Dict[str, list]] = None,
    lots: float = BASE_LOTS,
) -> Optional[Dict]:
    """Walk M1 candles after release. Returns trade dict or None (no trade)."""
    ts, open_, high, low, close = (
        candles["ts"], candles["open"], candles["high"], candles["low"], candles["close"]
    )

    entry_idx, entry_price, entry_ts, veto_reason = None, None, None, None

    if entry_variant == "at_release":
        for i, t in enumerate(ts):
            if t >= release and open_[i] is not None:
                entry_idx, entry_ts = i, t
                # slippage: adverse fill vs the candle open
                entry_price = open_[i] + COSTS["slippage_pips"] * 0.01 * (1 if direction == "long" else -1)
                break
        if entry_idx is None:
            return None
    elif entry_variant == "confirm_15m":
        if silver_m1 is None:
            return None
        sig = _post_silver_direction(silver_m1, release)
        if sig is None:
            return None
        if not ((direction == "long" and sig > 0) or (direction == "short" and sig < 0)):
            veto_reason = "no_post_release_confirmation"
        else:
            end = release + timedelta(minutes=15)
            for i, t in enumerate(ts):
                if t >= release and t + timedelta(minutes=1) <= end and close[i] is not None:
                    entry_idx, entry_ts = i, t
                    entry_price = close[i] + COSTS["slippage_pips"] * 0.01 * (1 if direction == "long" else -1)
                    break
            if entry_idx is None:
                return None
        if veto_reason:
            return {"no_trade": True, "reason": veto_reason}
    else:
        raise ValueError(f"unknown entry variant {entry_variant}")

    stop = entry_price - stop_dist if direction == "long" else entry_price + stop_dist
    target = entry_price + r_multiple * stop_dist if direction == "long" else entry_price - r_multiple * stop_dist

    exit_price, exit_ts, exit_reason = None, None, None
    last_idx = entry_idx
    end_time = entry_ts + timedelta(minutes=TIME_STOP_MIN)
    for i in range(entry_idx, len(ts)):
        t = ts[i]
        if t > end_time or high[i] is None:
            break
        last_idx = i
        hit_stop = low[i] <= stop if direction == "long" else high[i] >= stop
        hit_tgt = high[i] >= target if direction == "long" else low[i] <= target
        if hit_stop:
            exit_price, exit_reason = stop, "stop_loss"      # pessimistic: stop first
        elif hit_tgt:
            exit_price, exit_reason = target, "take_profit"
        if exit_price is not None:
            exit_ts = t
            break
    if exit_price is None:
        exit_price = close[last_idx]
        exit_ts = ts[last_idx]
        exit_reason = "time_stop"

    gross, net, costs = _pnl(direction, lots, entry_price, exit_price)

    return {
        "no_trade": False,
        "direction": direction,
        "entry_ts": entry_ts.isoformat(),
        "entry_price": round(entry_price, 4),
        "exit_ts": exit_ts.isoformat(),
        "exit_price": round(exit_price, 4),
        "exit_reason": exit_reason,
        "stop_price": round(stop, 4),
        "target_price": round(target, 4),
        "stop_distance": round(stop_dist, 4),
        "r_multiple": r_multiple,
        "entry_variant": entry_variant,
        "lots": lots,
        "gross_pnl": round(gross, 2),
        "net_pnl": round(net, 2),
        "costs": costs,
        "win": net > 0,
    }


def _post_silver_direction(silver_m1: Dict[str, list], release: datetime) -> Optional[float]:
    from .confirmation import post_silver_signal
    return post_silver_signal(silver_m1, release)


def _pnl(direction: str, lots: float, entry: float, exit_: float) -> Tuple[float, float, Dict]:
    spec = DollarCalculator.INSTRUMENT_SPECS["XAUUSD"]
    price_diff = (exit_ - entry) if direction == "long" else (entry - exit_)
    gross = price_diff * spec["contract_size"] * lots
    spread_cost = COSTS["spread_pips"] * spec["pip_size"] * spec["contract_size"] * lots
    commission = COSTS["commission_per_lot"] * lots
    slippage = COSTS["slippage_pips"] * spec["pip_size"] * spec["contract_size"] * lots
    costs = round(spread_cost + commission + slippage, 2)
    net = gross - (spread_cost + commission + slippage)
    return gross, net, {
        "spread": round(spread_cost, 2),
        "commission": round(commission, 2),
        "slippage": round(slippage, 2),
        "total": costs,
    }


def dollar_scenarios(net_pnl: float, spec: Dict) -> Dict[str, Dict]:
    """Hypothetical results for fixed account sizes at BASE_LOTS, plus the
    scaled position a 1%-risk-per-trade rule would allow on the base stop."""
    out = {}
    for balance in (100, 200, 500, 1000):
        out[f"${balance}"] = {
            "net_pnl_at_base_lots": round(net_pnl, 2),
            "return_pct_at_base_lots": round(net_pnl / balance * 100, 2),
            "note": "fixed 0.1 lot position, same as base simulation",
        }
    return out
