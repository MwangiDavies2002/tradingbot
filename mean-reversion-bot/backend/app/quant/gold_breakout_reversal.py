"""Descriptive XAUUSD breakout/reversal event study using completed M1 bars."""
from __future__ import annotations

from collections import Counter, defaultdict
from math import sqrt

import numpy as np
import pandas as pd

from app.quant.level_limit_gold import (
    LevelLimitGoldConfig,
    prior_period_levels,
    prior_session_levels,
)


def _wilson_interval(successes: int, observations: int) -> list[float] | None:
    if observations == 0:
        return None
    z = 1.959963984540054
    p = successes / observations
    denominator = 1 + z * z / observations
    centre = (p + z * z / (2 * observations)) / denominator
    margin = z * sqrt(p * (1 - p) / observations + z * z / (4 * observations * observations)) / denominator
    return [max(0.0, centre - margin), min(1.0, centre + margin)]


def run_study(
    bars: pd.DataFrame,
    *,
    pip_size_usd: float = 0.10,
    max_breakout_pips: int = 500,
    reversal_pips: int = 1000,
    horizon_hours: int = 24,
) -> dict:
    """Measure reversals after breaks of prior session/day/week/month levels.

    A reference level generates one event, at its first observed breakout.
    Breakouts initially within the overshoot cap qualify; later extension
    beyond that cap is a failure. M1 OHLC cannot determine the order of both
    barriers reached in one candle, so those events are reported as ambiguous.
    """
    if not np.isfinite(pip_size_usd) or pip_size_usd <= 0:
        raise ValueError("pip_size_usd must be finite and positive")
    if max_breakout_pips <= 0 or reversal_pips <= 0 or horizon_hours <= 0:
        raise ValueError("Breakout, reversal, and horizon thresholds must be positive")

    required = {"timestamp", "open", "high", "low", "close", "volume"}
    if not required.issubset(bars.columns):
        raise ValueError(f"bars must contain {sorted(required)}")
    frame = bars.loc[:, ["timestamp", "open", "high", "low", "close", "volume"]].copy()
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    if frame.empty:
        raise ValueError("No M1 bars supplied")
    if frame["timestamp"].duplicated().any() or not frame["timestamp"].is_monotonic_increasing:
        raise ValueError("M1 bar timestamps must be unique and strictly increasing")

    prices = frame[["open", "high", "low", "close", "volume"]].to_numpy(dtype=float)
    if not np.isfinite(prices).all():
        raise ValueError("M1 bars contain non-finite values")
    if (prices[:, :4] <= 0).any() or (prices[:, 4] < 0).any():
        raise ValueError("M1 prices must be positive and volume nonnegative")
    if ((prices[:, 2] > np.minimum(prices[:, 0], prices[:, 3])) |
            (prices[:, 1] < np.maximum(prices[:, 0], prices[:, 3]))).any():
        raise ValueError("M1 bars contain incoherent OHLC ranges")

    level_config = LevelLimitGoldConfig()
    levels = prior_period_levels(frame) + prior_session_levels(frame, level_config)
    timestamps = frame["timestamp"].astype("int64").to_numpy()
    highs = frame["high"].to_numpy(dtype=float)
    lows = frame["low"].to_numpy(dtype=float)
    maximum_extension = max_breakout_pips * pip_size_usd
    reversal_distance = reversal_pips * pip_size_usd
    horizon = pd.Timedelta(hours=horizon_hours)
    last_timestamp = frame["timestamp"].iloc[-1]
    events = []

    for level in levels:
        start = int(np.searchsorted(timestamps, level.available_at.value, side="left"))
        if start >= len(frame):
            continue
        crossed = np.flatnonzero(
            (highs[start:] > level.price) if level.side == "sell"
            else (lows[start:] < level.price)
        )
        if not len(crossed):
            continue

        breakout_index = start + int(crossed[0])
        breakout_time = frame["timestamp"].iloc[breakout_index]
        extreme = highs[breakout_index] if level.side == "sell" else lows[breakout_index]
        initial_extension = (
            extreme - level.price if level.side == "sell" else level.price - extreme
        )
        initial_extension_pips = initial_extension / pip_size_usd
        qualifies = initial_extension <= maximum_extension
        target = extreme - reversal_distance if level.side == "sell" else extreme + reversal_distance
        same_bar_hit = (
            lows[breakout_index] <= target if level.side == "sell"
            else highs[breakout_index] >= target
        )
        outcome = "breakout_over_500_initial"
        outcome_time = None
        outcome_index = None

        if qualifies and same_bar_hit:
            outcome = "ambiguous_same_m1_bar"
        elif qualifies:
            deadline = breakout_time + horizon
            outcome = "right_censored_end_of_data" if last_timestamp < deadline else "no_reversal_within_horizon"
            for index in range(breakout_index + 1, len(frame)):
                timestamp = frame["timestamp"].iloc[index]
                if timestamp > deadline:
                    break
                new_extreme = max(extreme, highs[index]) if level.side == "sell" else min(extreme, lows[index])
                target = new_extreme - reversal_distance if level.side == "sell" else new_extreme + reversal_distance
                target_hit = lows[index] <= target if level.side == "sell" else highs[index] >= target
                extension = new_extreme - level.price if level.side == "sell" else level.price - new_extreme
                extension_exceeded = extension > maximum_extension
                extreme_changed = new_extreme != extreme

                if target_hit and (extension_exceeded or extreme_changed):
                    outcome = "ambiguous_same_m1_bar"
                    outcome_time, outcome_index = timestamp, index
                    break
                if target_hit:
                    outcome = "reversal_hit"
                    outcome_time, outcome_index = timestamp, index
                    break
                if extension_exceeded:
                    outcome = "breakout_over_500_before_reversal"
                    outcome_time, outcome_index = timestamp, index
                    break
                extreme = new_extreme

        events.append({
            "level_type": level.kind,
            "level_price": float(level.price),
            "side": "short" if level.side == "sell" else "long",
            "breakout_time": breakout_time.isoformat(),
            "initial_extension_pips": float(initial_extension_pips),
            "qualifies": bool(qualifies),
            "breakout_extreme": float(extreme),
            "reversal_target": float(target),
            "outcome": outcome,
            "outcome_time": outcome_time.isoformat() if outcome_time is not None else None,
            "elapsed_minutes": (
                float((outcome_time - breakout_time).total_seconds() / 60)
                if outcome_time is not None else None
            ),
        })

    events.sort(key=lambda event: (event["breakout_time"], event["level_type"], event["level_price"]))
    qualifying = [event for event in events if event["qualifies"]]
    censored = sum(event["outcome"] == "right_censored_end_of_data" for event in qualifying)
    observed = len(qualifying) - censored
    hits = sum(event["outcome"] == "reversal_hit" for event in qualifying)
    outcomes = dict(Counter(event["outcome"] for event in events))

    grouped = defaultdict(list)
    for event in events:
        grouped[event["level_type"]].append(event)
    by_level = {}
    for name, rows in sorted(grouped.items()):
        group_qualifying = [row for row in rows if row["qualifies"]]
        group_censored = sum(row["outcome"] == "right_censored_end_of_data" for row in group_qualifying)
        group_observed = len(group_qualifying) - group_censored
        group_hits = sum(row["outcome"] == "reversal_hit" for row in group_qualifying)
        by_level[name] = {
            "breakout_events": len(rows),
            "qualifying_breakouts": len(group_qualifying),
            "reversal_hits": group_hits,
            "observed_qualifying": group_observed,
            "conservative_hit_rate": group_hits / group_observed if group_observed else None,
        }

    return {
        "method": "XAUUSD prior-level breakout/reversal event study",
        "definitions": {
            "levels": "Previous session and completed prior day, week, and month highs/lows; each level counted at its first breakout.",
            "breakout": "First M1 high/low that trades beyond a published level.",
            "qualifying_breakout": f"Initial extension is no more than {max_breakout_pips} pips from the level.",
            "reversal": f"Move of {reversal_pips} pips from the running breakout extreme in the opposite direction.",
            "time_horizon": f"{horizon_hours} elapsed hours after the breakout.",
            "pip_size_usd": pip_size_usd,
            "price_basis": "MT5 completed M1 bid OHLC; not tick replay or executable fills.",
        },
        "summary": {
            "breakout_events": len(events),
            "qualifying_breakouts": len(qualifying),
            "reversal_hits": hits,
            "observed_qualifying": observed,
            "right_censored": censored,
            "outcomes": outcomes,
            "conservative_hit_rate": hits / observed if observed else None,
            "wilson_95_ci": _wilson_interval(hits, observed),
            "by_level": by_level,
        },
        "events": events,
        "limitations": [
            "Prior-level events can overlap or cluster; observations are not statistically independent.",
            "M1 OHLC cannot resolve the sequence of barriers reached within the same minute; those cases are marked ambiguous.",
            "The event hit rate is not a strategy return: no entry/fill model, spread, slippage, commissions, stop, or position sizing is included.",
            "A reversal is measured from the running breakout extreme and ends when the extension exceeds the cap or the time horizon expires.",
        ],
    }
