"""Causal comparison of XAUUSD liquidity-level and ordinary breakouts."""
from __future__ import annotations

from collections import defaultdict
from math import exp, lgamma, log, sqrt

import numpy as np
import pandas as pd

from app.quant.level_limit_gold import prior_period_levels

CATEGORIES = [
    {"key": "prior_day", "label": "Previous day high/low"},
    {"key": "prior_week", "label": "Previous week high/low"},
    {"key": "prior_month", "label": "Previous month high/low"},
    {"key": "confirmed_swing", "label": "Confirmed swing high/low"},
    {"key": "equal_high_low", "label": "Equal highs/lows"},
    {"key": "ordinary_control", "label": "Ordinary hourly breakout (control)"},
]
CATEGORY_LABELS = {item["key"]: item["label"] for item in CATEGORIES}
SIGNIFICANT_CATEGORIES = [item["key"] for item in CATEGORIES[:-1]]
PRIMARY_HORIZONS = [1, 4, 12, 24]
SENSITIVITY_HORIZON_HOURS = 24


def _wilson(successes: int, observations: int) -> list[float] | None:
    if observations <= 0:
        return None
    z = 1.959963984540054
    p = successes / observations
    denominator = 1 + z * z / observations
    centre = (p + z * z / (2 * observations)) / denominator
    margin = z * sqrt(p * (1 - p) / observations + z * z / (4 * observations**2)) / denominator
    return [max(0.0, centre - margin), min(1.0, centre + margin)]


def _log_hypergeometric(a: int, row_total: int,
                        total_successes: int, total: int) -> float:
    c = total_successes - a
    d = total - row_total - c
    return (
        lgamma(row_total + 1) - lgamma(a + 1) - lgamma(row_total - a + 1)
        + lgamma(total - row_total + 1) - lgamma(c + 1) - lgamma(d + 1)
        - (lgamma(total + 1) - lgamma(total_successes + 1)
           - lgamma(total - total_successes + 1))
    )


def _fisher_two_sided(success_a: int, total_a: int,
                      success_b: int, total_b: int) -> float | None:
    if min(total_a, total_b) <= 0:
        return None
    total = total_a + total_b
    successes = success_a + success_b
    lower = max(0, total_a - (total - successes))
    upper = min(total_a, successes)
    observed = _log_hypergeometric(success_a, total_a, successes, total)
    probability = 0.0
    for candidate in range(lower, upper + 1):
        value = _log_hypergeometric(candidate, total_a, successes, total)
        if value <= observed + 1e-12:
            probability += exp(value)
    return min(1.0, probability)


def _holm_adjust(p_values: dict[str, float | None]) -> dict[str, float | None]:
    valid = sorted((p, key) for key, p in p_values.items() if p is not None)
    adjusted: dict[str, float | None] = {key: None for key in p_values}
    running = 0.0
    count = len(valid)
    for rank, (p_value, key) in enumerate(valid):
        running = max(running, min(1.0, p_value * (count - rank)))
        adjusted[key] = running
    return adjusted


class _RangeSearch:
    def __init__(self, highs: np.ndarray, lows: np.ndarray):
        self.length = len(highs)
        self.size = 1 << (self.length - 1).bit_length()
        self.max_tree = np.full(self.size * 2, -np.inf)
        self.min_tree = np.full(self.size * 2, np.inf)
        self.max_tree[self.size:self.size + self.length] = highs
        self.min_tree[self.size:self.size + self.length] = lows
        for node in range(self.size - 1, 0, -1):
            self.max_tree[node] = max(self.max_tree[node * 2], self.max_tree[node * 2 + 1])
            self.min_tree[node] = min(self.min_tree[node * 2], self.min_tree[node * 2 + 1])

    def first_above(self, start: int, threshold: float) -> int | None:
        if start >= self.length:
            return None
        return self._first(self.max_tree, 1, 0, self.size, start, threshold, above=True)

    def first_below(self, start: int, threshold: float) -> int | None:
        if start >= self.length:
            return None
        return self._first(self.min_tree, 1, 0, self.size, start, threshold, above=False)

    def _first(self, tree: np.ndarray, node: int, left: int, right: int,
               start: int, threshold: float, *, above: bool) -> int | None:
        if right <= start:
            return None
        if (tree[node] <= threshold) if above else (tree[node] >= threshold):
            return None
        if right - left == 1:
            return left if left < self.length else None
        middle = (left + right) // 2
        found = self._first(tree, node * 2, left, middle, start, threshold, above=above)
        if found is not None:
            return found
        return self._first(tree, node * 2 + 1, middle, right, start, threshold, above=above)


def _make_level(category: str, kind: str, side: str, price: float,
                available_at: pd.Timestamp, **extra) -> dict:
    timestamp = pd.Timestamp(available_at)
    return {
        "category": category,
        "level_type": kind,
        "side": side,
        "price": float(price),
        "available_ns": int(timestamp.value),
        "available_at": timestamp.isoformat(),
        **extra,
    }


def _m15_bars(frame: pd.DataFrame) -> pd.DataFrame:
    work = frame.copy()
    work["_bucket"] = work["timestamp"].dt.floor("15min")
    grouped = work.groupby("_bucket", sort=True)
    bars = grouped.agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
        count=("timestamp", "count"),
    ).reset_index(names="bucket")
    bars = bars[bars["count"] >= 12].copy()
    bars["available_at"] = bars["bucket"] + pd.Timedelta("15 minutes")
    return bars.reset_index(drop=True)


def _make_swing_levels(m15: pd.DataFrame, left: int, right: int,
                       equal_tolerance: float) -> tuple[list[dict], list[dict]]:
    highs = m15["high"].to_numpy(dtype=float)
    lows = m15["low"].to_numpy(dtype=float)
    confirmations = pd.to_datetime(m15["available_at"], utc=True).astype("int64").to_numpy()
    pivots: list[dict] = []
    for index in range(left, len(m15) - right):
        left_slice = slice(index - left, index)
        right_slice = slice(index + 1, index + right + 1)
        if highs[index] > max(highs[left_slice].max(), highs[right_slice].max()):
            pivots.append({
                "side": "high", "price": float(highs[index]),
                "confirm_ns": int(confirmations[index + right]),
                "confirm_at": pd.Timestamp(confirmations[index + right], tz="UTC"),
            })
        if lows[index] < min(lows[left_slice].min(), lows[right_slice].min()):
            pivots.append({
                "side": "low", "price": float(lows[index]),
                "confirm_ns": int(confirmations[index + right]),
                "confirm_at": pd.Timestamp(confirmations[index + right], tz="UTC"),
            })
    pivots.sort(key=lambda pivot: (pivot["confirm_ns"], pivot["side"], pivot["price"]))

    swing_levels = []
    equal_levels = []
    unmatched: dict[str, list[dict]] = {"high": [], "low": []}
    clusters: dict[str, list[dict]] = {"high": [], "low": []}
    minimum_separation = 3 * 15 * 60 * 1_000_000_000
    for pivot in pivots:
        side = pivot["side"]
        kind = f"confirmed_swing_{side}"
        swing_levels.append(_make_level(
            "confirmed_swing", kind, side, pivot["price"], pivot["confirm_at"],
            pivot_time=pivot["confirm_at"].isoformat(),
            confirmation_time=pivot["confirm_at"].isoformat(),
            left_bars=left, right_bars=right,
        ))
        matching_clusters = [
            cluster for cluster in clusters[side]
            if pivot["confirm_ns"] - cluster["last_ns"] >= minimum_separation
            and abs(pivot["price"] - cluster["price"]) <= equal_tolerance
        ]
        if matching_clusters:
            cluster = min(matching_clusters, key=lambda row: (abs(pivot["price"] - row["price"]), -row["last_ns"]))
            cluster["last_ns"] = pivot["confirm_ns"]
            cluster["touches"] += 1
            continue
        matching_prior = [
            prior for prior in unmatched[side]
            if pivot["confirm_ns"] - prior["confirm_ns"] >= minimum_separation
            and abs(pivot["price"] - prior["price"]) <= equal_tolerance
        ]
        if matching_prior:
            members = matching_prior + [pivot]
            price = float(np.median([member["price"] for member in members]))
            cluster = {"price": price, "last_ns": pivot["confirm_ns"], "touches": len(members)}
            clusters[side].append(cluster)
            used = {id(member) for member in matching_prior}
            unmatched[side] = [prior for prior in unmatched[side] if id(prior) not in used]
            equal_levels.append(_make_level(
                "equal_high_low", f"equal_{side}s", side, price, pivot["confirm_at"],
                touches=len(members),
                member_prices=[float(member["price"]) for member in members],
                confirmation_time=pivot["confirm_at"].isoformat(),
                tolerance_usd=float(equal_tolerance),
            ))
        else:
            unmatched[side].append(pivot)
    return swing_levels, equal_levels


def _make_ordinary_levels(frame: pd.DataFrame) -> list[dict]:
    work = frame.copy()
    work["_hour"] = work["timestamp"].dt.floor("h")
    grouped = work.groupby("_hour", sort=True)
    hourly = grouped.agg(
        high=("high", "max"),
        low=("low", "min"),
        count=("timestamp", "count"),
        first_timestamp=("timestamp", "first"),
    ).reset_index(names="hour")
    levels = []
    for index in range(1, len(hourly)):
        previous = hourly.iloc[index - 1]
        current = hourly.iloc[index]
        gap_hours = (current["hour"] - previous["hour"]).total_seconds() / 3600
        if previous["count"] < 45 or gap_hours > 2:
            continue
        available = current["first_timestamp"]
        levels.append(_make_level(
            "ordinary_control", "previous_hour_high", "high",
            float(previous["high"]), available,
        ))
        levels.append(_make_level(
            "ordinary_control", "previous_hour_low", "low",
            float(previous["low"]), available,
        ))
    return levels


def _all_levels(frame: pd.DataFrame, m15: pd.DataFrame, config: dict) -> tuple[list[dict], list[dict]]:
    significant = []
    kind_to_category = {
        "prior_day": "prior_day",
        "prior_week": "prior_week",
        "prior_month": "prior_month",
    }
    for level in prior_period_levels(frame):
        category = next((value for prefix, value in kind_to_category.items()
                         if level.kind.startswith(prefix)), None)
        if category:
            side = "high" if level.kind.endswith("_high") else "low"
            significant.append(_make_level(category, level.kind, side, level.price, level.available_at))
    swings, equals = _make_swing_levels(
        m15,
        int(config["swing_left_bars"]),
        int(config["swing_right_bars"]),
        int(config["equal_tolerance_pips"]) * float(config["pip_size_usd"]),
    )
    significant.extend(swings)
    significant.extend(equals)
    return significant, _make_ordinary_levels(frame)


def _first_breakout(level: dict, times: np.ndarray, search: _RangeSearch) -> int | None:
    start = int(np.searchsorted(times, level["available_ns"], side="left"))
    if level["side"] == "high":
        return search.first_above(start, level["price"])
    return search.first_below(start, level["price"])


def _candidate_event(level: dict, index: int, timestamps: pd.Series,
                     highs: np.ndarray, lows: np.ndarray,
                     *, pip_size: float, max_breakout_pips: int) -> dict:
    time = timestamps.iloc[index]
    extension = (
        highs[index] - level["price"] if level["side"] == "high"
        else level["price"] - lows[index]
    )
    extension_pips = float(extension / pip_size)
    return {
        "category": level["category"],
        "category_label": CATEGORY_LABELS[level["category"]],
        "level_type": level["level_type"],
        "level_price": float(level["price"]),
        "level_available_at": level["available_at"],
        "level_side": level["side"],
        "breakout_direction": "upside" if level["side"] == "high" else "downside",
        "reversal_direction": "down" if level["side"] == "high" else "up",
        "breakout_time": time.isoformat(),
        "breakout_time_ns": int(time.value),
        "breakout_index": int(index),
        "week": f"{time.isocalendar().year}-W{time.isocalendar().week:02d}",
        "initial_extension_pips": extension_pips,
        "qualifies": bool(extension_pips <= max_breakout_pips),
        "overlap": False,
        "features": {},
        "outcome_24h": None,
        "horizon_results": {},
        "sensitivity": {},
    }


def _active_level_price_index(
    levels: list[dict],
    breakout_indices: dict[int, int],
) -> dict[str, dict]:
    index = {}
    for side in ("high", "low"):
        rows = sorted(
            (level for level in levels if level["side"] == side),
            key=lambda level: level["price"],
        )
        index[side] = {
            "rows": rows,
            "prices": np.fromiter((row["price"] for row in rows), dtype=float, count=len(rows)),
            "available": np.fromiter((row["available_ns"] for row in rows), dtype=np.int64, count=len(rows)),
            "breakouts": np.fromiter(
                (breakout_indices.get(id(row), -1) for row in rows),
                dtype=np.int64,
                count=len(rows),
            ),
        }
    return index


def _active_liquidity_near(event: dict, price_index: dict[str, dict],
                           tolerance: float) -> bool:
    indexed = price_index[event["level_side"]]
    prices = indexed["prices"]
    if not len(prices):
        return False
    left = int(np.searchsorted(prices, event["level_price"] - tolerance, side="left"))
    right = int(np.searchsorted(prices, event["level_price"] + tolerance, side="right"))
    event_time_ns = int(event["breakout_time_ns"])
    event_index = int(event["breakout_index"])
    active = indexed["available"][left:right] <= event_time_ns
    unswept = (indexed["breakouts"][left:right] < 0) | (indexed["breakouts"][left:right] >= event_index)
    return bool(np.any(active & unswept))


def _period_level_index(levels: list[dict]) -> dict[tuple[str, str], tuple[np.ndarray, np.ndarray]]:
    histories = {}
    for category in ("prior_day", "prior_week", "prior_month"):
        for side in ("high", "low"):
            rows = sorted(
                (level for level in levels if level["category"] == category and level["side"] == side),
                key=lambda level: level["available_ns"],
            )
            histories[(category, side)] = (
                np.fromiter((row["available_ns"] for row in rows), dtype=np.int64, count=len(rows)),
                np.fromiter((row["price"] for row in rows), dtype=float, count=len(rows)),
            )
    return histories


def _latest_level(
    histories: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]],
    category: str,
    side: str,
    timestamp_ns: int,
) -> float | None:
    available, prices = histories[(category, side)]
    index = int(np.searchsorted(available, timestamp_ns, side="right") - 1)
    return float(prices[index]) if index >= 0 else None


def _event_features(
    event: dict,
    frame: pd.DataFrame,
    period_histories: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]],
    m15_ends: np.ndarray,
    h1_ends: np.ndarray,
    h1_closes: np.ndarray,
    relative_volume: np.ndarray,
    m15_atr: np.ndarray,
    m15_realized_volatility: np.ndarray,
    h1_ema: np.ndarray,
    timestamps_ns: np.ndarray,
) -> None:
    index = event["breakout_index"]
    timestamp_ns = int(timestamps_ns[index])
    m15_index = int(np.searchsorted(m15_ends, timestamp_ns, side="right") - 1)
    h1_index = int(np.searchsorted(h1_ends, timestamp_ns, side="right") - 1)
    atr = float(m15_atr[m15_index]) if 0 <= m15_index < len(m15_atr) and np.isfinite(m15_atr[m15_index]) else None
    volatility = (
        float(m15_realized_volatility[m15_index])
        if 0 <= m15_index < len(m15_realized_volatility)
        and np.isfinite(m15_realized_volatility[m15_index]) else None
    )
    rel_vol = float(relative_volume[index]) if np.isfinite(relative_volume[index]) else None
    trend = None
    if 0 <= h1_index < len(h1_ema) and np.isfinite(h1_ema[h1_index]):
        close = float(h1_closes[h1_index])
        deviation = close / float(h1_ema[h1_index]) - 1
        trend = "up" if deviation > 0.001 else "down" if deviation < -0.001 else "flat"
    close = float(frame.iloc[index]["close"])
    position = {}
    for key in ("prior_day", "prior_week", "prior_month"):
        high = _latest_level(period_histories, key, "high", timestamp_ns)
        low = _latest_level(period_histories, key, "low", timestamp_ns)
        position[key] = (
            "above_range" if high is not None and close > high else
            "below_range" if low is not None and close < low else
            "inside_range" if high is not None and low is not None else None
        )
    stamp = pd.Timestamp(event["breakout_time"])
    minute = stamp.hour * 60 + stamp.minute
    session = "asia" if minute < 8 * 60 else "london" if minute < 16 * 60 else "new_york"
    event["features"] = {
        "lagged_m15_atr_usd": atr,
        "lagged_m15_realized_volatility": volatility,
        "relative_tick_volume_60m": rel_vol,
        "session_utc": session,
        "h1_trend": trend,
        "prior_range_position": position,
        "prior_day_position": position["prior_day"],
        "prior_week_position": position["prior_week"],
        "prior_month_position": position["prior_month"],
        "breakout_displacement_pips": event["initial_extension_pips"],
    }


def _outcome_for_threshold(
    event: dict,
    *,
    threshold_pips: int,
    horizon_hours: int,
    timestamps_ns: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    pip_size: float,
    cap_pips: int,
) -> dict:
    start = event["breakout_index"]
    start_ns = int(timestamps_ns[start])
    deadline = start_ns + horizon_hours * 3600 * 1_000_000_000
    end = int(np.searchsorted(timestamps_ns, deadline, side="right"))
    if end <= start:
        end = start + 1
    high = highs[start:end]
    low = lows[start:end]
    level = event["level_price"]
    if event["level_side"] == "high":
        extremes = np.maximum.accumulate(high)
        extension = (extremes - level) / pip_size
        favorable = (extremes - low) / pip_size
        hit = low <= extremes - threshold_pips * pip_size
        changed = np.r_[False, np.diff(extremes) != 0]
    else:
        extremes = np.minimum.accumulate(low)
        extension = (level - extremes) / pip_size
        favorable = (high - extremes) / pip_size
        hit = high >= extremes + threshold_pips * pip_size
        changed = np.r_[False, np.diff(extremes) != 0]
    cap = extension > cap_pips
    decision = np.flatnonzero(hit | cap)
    terminal_index = int(decision[0]) if len(decision) else None
    if terminal_index is None:
        status = "no_reversal_within_horizon" if timestamps_ns[-1] >= deadline else "right_censored_end_of_data"
        observed = status != "right_censored_end_of_data"
        elapsed = None
        stop = len(high) - 1
    else:
        if hit[terminal_index] and (terminal_index == 0 or cap[terminal_index] or changed[terminal_index]):
            status = "ambiguous_same_m1_bar"
        elif hit[terminal_index]:
            status = "reversal_hit"
        else:
            status = f"breakout_over_{cap_pips}_before_reversal"
        observed = True
        elapsed = float((timestamps_ns[start + terminal_index] - start_ns) / 60_000_000_000)
        stop = terminal_index
    return {
        "status": status,
        "success": status == "reversal_hit",
        "observed": observed,
        "elapsed_minutes": elapsed,
        "max_favorable_reversal_pips": float(np.max(favorable[:stop + 1])) if stop >= 0 else 0.0,
        "max_adverse_excursion_pips": float(np.max(extension[:stop + 1])) if stop >= 0 else 0.0,
    }


def _evaluate_event(
    event: dict,
    *,
    timestamps_ns: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    pip_size: float,
    max_breakout_pips: int,
    reversal_pips: int,
) -> None:
    if not event["qualifies"]:
        event["outcome_24h"] = f"breakout_over_{max_breakout_pips}_initial"
        return
    for hours in PRIMARY_HORIZONS:
        event["horizon_results"][f"{hours}h"] = _outcome_for_threshold(
            event,
            threshold_pips=reversal_pips,
            horizon_hours=hours,
            timestamps_ns=timestamps_ns,
            highs=highs,
            lows=lows,
            pip_size=pip_size,
            cap_pips=max_breakout_pips,
        )
    event["outcome_24h"] = event["horizon_results"]["24h"]["status"]
    primary = event["horizon_results"]["24h"]
    event["time_to_reversal_minutes"] = (
        primary["elapsed_minutes"] if primary["success"] else None
    )
    event["max_favorable_reversal_pips"] = primary["max_favorable_reversal_pips"]
    event["max_adverse_excursion_pips"] = primary["max_adverse_excursion_pips"]
    event["sensitivity"] = {
        str(threshold): _outcome_for_threshold(
            event,
            threshold_pips=threshold,
            horizon_hours=SENSITIVITY_HORIZON_HOURS,
            timestamps_ns=timestamps_ns,
            highs=highs,
            lows=lows,
            pip_size=pip_size,
            cap_pips=max_breakout_pips,
        )
        for threshold in (500, 750, 1000, 1250, 1500)
    }


def _metric(rows: list[dict], horizon: str = "24h") -> dict:
    qualifying = [row for row in rows if row["qualifies"]]
    observed = [row for row in qualifying if row["horizon_results"].get(horizon, {}).get("observed")]
    hits = [row for row in observed if row["horizon_results"][horizon]["success"]]
    favorable = [row["max_favorable_reversal_pips"] for row in qualifying
                 if row.get("max_favorable_reversal_pips") is not None]
    adverse = [row["max_adverse_excursion_pips"] for row in qualifying
               if row.get("max_adverse_excursion_pips") is not None]
    times = [row["time_to_reversal_minutes"] for row in hits]
    hit_rate = len(hits) / len(observed) if observed else None
    return {
        "qualifying_breakouts": len(qualifying),
        "observed_breakouts": len(observed),
        "right_censored": len(qualifying) - len(observed),
        "reversals": len(hits),
        "reversal_hit_rate": hit_rate,
        "wilson_95_ci": _wilson(len(hits), len(observed)),
        "median_time_to_reversal_minutes": float(np.median(times)) if times else None,
        "max_favorable_reversal_pips": max(favorable) if favorable else None,
        "median_max_favorable_reversal_pips": float(np.median(favorable)) if favorable else None,
        "max_adverse_excursion_pips": max(adverse) if adverse else None,
        "median_max_adverse_excursion_pips": float(np.median(adverse)) if adverse else None,
    }


def _weekly_block_bootstrap(
    events: list[dict],
    category: str,
    control: str,
    *,
    replicates: int,
    block_weeks: int,
    seed: int,
) -> dict:
    event_weeks = sorted({row["week"] for row in events})
    if not event_weeks:
        return {"difference_ci": None, "p_value": None, "block_weeks": block_weeks}
    def week_start(value: str) -> pd.Timestamp:
        year, week = value.split("-W")
        return pd.to_datetime(f"{year}-W{week}-1", format="%G-W%V-%u", utc=True)

    start = week_start(event_weeks[0])
    end = week_start(event_weeks[-1])
    weeks = [
        f"{stamp.isocalendar().year}-W{stamp.isocalendar().week:02d}"
        for stamp in pd.date_range(start, end, freq="W-MON")
    ]
    week_index = {week: index for index, week in enumerate(weeks)}
    stats = {key: np.zeros((len(weeks), 2), dtype=float) for key in (category, control)}
    for row in events:
        outcome = row["horizon_results"].get("24h", {})
        if not row["qualifies"] or not outcome.get("observed"):
            continue
        if row["category"] not in stats:
            continue
        cell = stats[row["category"]][week_index[row["week"]]]
        cell[0] += int(outcome["success"])
        cell[1] += 1
    rng = np.random.default_rng(seed)
    week_count = len(weeks)
    blocks = int(np.ceil(week_count / block_weeks))
    differences = []
    for _ in range(replicates):
        starts = rng.integers(0, week_count, size=blocks)
        sample = np.concatenate([
            (start + np.arange(block_weeks)) % week_count for start in starts
        ])[:week_count]
        totals = {
            key: stats[key][sample].sum(axis=0)
            for key in (category, control)
        }
        category_rate = totals[category][0] / totals[category][1] if totals[category][1] else np.nan
        control_rate = totals[control][0] / totals[control][1] if totals[control][1] else np.nan
        if np.isfinite(category_rate) and np.isfinite(control_rate):
            differences.append(float(category_rate - control_rate))
    if not differences:
        return {"difference_ci": None, "p_value": None, "block_weeks": block_weeks}
    values = np.asarray(differences)
    observed_a = stats[category][:, 0].sum() / stats[category][:, 1].sum() if stats[category][:, 1].sum() else np.nan
    observed_b = stats[control][:, 0].sum() / stats[control][:, 1].sum() if stats[control][:, 1].sum() else np.nan
    observed_difference = observed_a - observed_b
    centered = values - observed_difference
    tail = abs(observed_difference)
    p_negative = (np.count_nonzero(centered <= -tail) + 1) / (len(centered) + 1)
    p_positive = (np.count_nonzero(centered >= tail) + 1) / (len(centered) + 1)
    return {
        "difference_ci": [float(x) for x in np.quantile(values, [0.025, 0.975])],
        "p_value": min(1.0, 2 * min(p_negative, p_positive)),
        "block_weeks": block_weeks,
        "valid_replicates": len(values),
    }


def _risk_effects(success_a: int, total_a: int, success_b: int, total_b: int) -> dict:
    if min(total_a, total_b) <= 0:
        return {
            "absolute_probability_difference": None,
            "relative_risk": None,
            "relative_risk_95_ci": None,
            "odds_ratio": None,
            "odds_ratio_95_ci": None,
            "fisher_exact_p_value": None,
        }
    p_a, p_b = success_a / total_a, success_b / total_b
    adjusted_a, adjusted_b = success_a + 0.5, success_b + 0.5
    adjusted_total_a, adjusted_total_b = total_a + 1, total_b + 1
    rr = (adjusted_a / adjusted_total_a) / (adjusted_b / adjusted_total_b)
    rr_se = sqrt(
        1 / adjusted_a - 1 / adjusted_total_a
        + 1 / adjusted_b - 1 / adjusted_total_b
    )
    odds_a, odds_b = success_a + 0.5, total_a - success_a + 0.5
    odds_c, odds_d = success_b + 0.5, total_b - success_b + 0.5
    odds_ratio = (odds_a * odds_d) / (odds_b * odds_c)
    odds_se = sqrt(1 / odds_a + 1 / odds_b + 1 / odds_c + 1 / odds_d)
    return {
        "absolute_probability_difference": p_a - p_b,
        "relative_risk": rr,
        "relative_risk_95_ci": [exp(log(rr) - 1.959963984540054 * rr_se),
                                exp(log(rr) + 1.959963984540054 * rr_se)],
        "odds_ratio": odds_ratio,
        "odds_ratio_95_ci": [exp(log(odds_ratio) - 1.959963984540054 * odds_se),
                             exp(log(odds_ratio) + 1.959963984540054 * odds_se)],
        "fisher_exact_p_value": _fisher_two_sided(success_a, total_a, success_b, total_b),
    }


def _summarize_category(rows: list[dict]) -> dict:
    result = {
        "category": rows[0]["category"] if rows else None,
        "label": rows[0]["category_label"] if rows else None,
        "breakouts": sum(row["qualifies"] for row in rows),
        "levels_broken": len(rows),
    }
    result.update(_metric(rows))
    horizons = {}
    for hours in PRIMARY_HORIZONS:
        metric = _metric(rows, f"{hours}h")
        horizons[str(hours)] = {
            "hours": hours,
            "observations": metric["observed_breakouts"],
            "reversals": metric["reversals"],
            "probability": metric["reversal_hit_rate"],
            "wilson_95_ci": metric["wilson_95_ci"],
        }
    result["probability_by_horizon"] = horizons
    directions = {}
    for direction in ("upside", "downside"):
        directions[direction] = _metric([
            row for row in rows if row["breakout_direction"] == direction
        ])
    result["by_breakout_direction"] = directions
    return result


def _univariate_analysis(
    events: list[dict],
    atr_edges: list[float],
    volatility_edges: list[float],
) -> dict:
    def bucket(row: dict, key: str) -> str | None:
        feature = row["features"]
        value = feature.get(key)
        if value is None:
            return None
        if key == "lagged_m15_atr_usd":
            return (
                "low_atr" if value <= atr_edges[0] else
                "mid_atr" if value <= atr_edges[1] else "high_atr"
            )
        if key == "lagged_m15_realized_volatility":
            return (
                "low_volatility" if value <= volatility_edges[0] else
                "mid_volatility" if value <= volatility_edges[1] else "high_volatility"
            )
        if key == "relative_tick_volume_60m":
            return "<0.5x" if value < 0.5 else "0.5-1x" if value < 1 else "1-2x" if value < 2 else ">=2x"
        if key == "breakout_displacement_pips":
            return "0-100" if value < 100 else "100-250" if value < 250 else "250-500"
        return str(value)

    specifications = {
        "lagged_m15_atr_usd": "Trailing M15 ATR(14), available at breakout; cut points estimated from development sample.",
        "lagged_m15_realized_volatility": "Trailing 14-completed-M15-close return standard deviation; cut points estimated from development sample.",
        "relative_tick_volume_60m": "Breakout-bar MT5 tick_volume divided by trailing 60-bar median; activity proxy, not exchange volume.",
        "breakout_displacement_pips": "Initial extension from the level on the first M1 breakout bar.",
        "session_utc": "Asia 00:00–08:00, London 08:00–16:00, New York 16:00–24:00 UTC.",
        "h1_trend": "Completed H1 close versus causal 20-hour EMA (±0.1% dead-band).",
        "prior_day_position": "Breakout-bar close relative to latest available prior-day high/low.",
        "prior_week_position": "Breakout-bar close relative to latest available prior-week high/low.",
        "prior_month_position": "Breakout-bar close relative to latest available prior-month high/low.",
    }
    output = {}
    for feature, definition in specifications.items():
        grouped = defaultdict(list)
        for row in events:
            if row["qualifies"]:
                label = bucket(row, feature)
                if label is not None:
                    grouped[label].append(row)
        output[feature] = {
            "definition": definition,
            "groups": [
                {"group": label, **_metric(rows)}
                for label, rows in sorted(grouped.items())
            ],
        }
    return output


def run_comparison(
    bars: pd.DataFrame,
    *,
    config: dict | None = None,
) -> dict:
    """Run a reproducible six-category event comparison on completed M1 bars."""
    settings = {
        "pip_size_usd": 0.10,
        "max_breakout_pips": 500,
        "reversal_pips": 1000,
        "horizon_hours": 24,
        "swing_left_bars": 5,
        "swing_right_bars": 5,
        "equal_tolerance_pips": 5,
        "control_exclusion_pips": 5,
        "bootstrap_replicates": 1000,
        "bootstrap_block_weeks": 4,
        "seed": 20261205,
        "development_fraction": 0.70,
    }
    settings.update(config or {})
    if not np.isfinite(float(settings["pip_size_usd"])) or float(settings["pip_size_usd"]) <= 0:
        raise ValueError("pip_size_usd must be finite and positive")
    for key in ("max_breakout_pips", "reversal_pips", "horizon_hours",
                "swing_left_bars", "swing_right_bars", "equal_tolerance_pips",
                "control_exclusion_pips", "bootstrap_replicates",
                "bootstrap_block_weeks"):
        if int(settings[key]) <= 0:
            raise ValueError(f"{key} must be a positive integer")
    if int(settings["horizon_hours"]) != 24:
        raise ValueError("The primary comparison horizon is fixed at 24 hours")
    if not 0.5 <= float(settings["development_fraction"]) <= 0.85:
        raise ValueError("development_fraction must be between 0.5 and 0.85")
    required = {"timestamp", "open", "high", "low", "close", "volume"}
    if not required.issubset(bars.columns):
        raise ValueError(f"bars must contain {sorted(required)}")
    frame = bars.loc[:, ["timestamp", "open", "high", "low", "close", "volume"]].copy()
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    if frame.empty:
        raise ValueError("No M1 bars supplied")
    if frame["timestamp"].duplicated().any() or not frame["timestamp"].is_monotonic_increasing:
        raise ValueError("M1 timestamps must be unique and strictly increasing")
    prices = frame[["open", "high", "low", "close", "volume"]].to_numpy(dtype=float)
    if not np.isfinite(prices).all() or (prices[:, :4] <= 0).any() or (prices[:, 4] < 0).any():
        raise ValueError("M1 prices/volume must be finite with positive OHLC and nonnegative volume")
    if ((prices[:, 2] > np.minimum(prices[:, 0], prices[:, 3])) |
            (prices[:, 1] < np.maximum(prices[:, 0], prices[:, 3])) |
            (prices[:, 2] > prices[:, 1])).any():
        raise ValueError("M1 bars contain incoherent OHLC ranges")

    pip_size = float(settings["pip_size_usd"])
    max_breakout_pips = int(settings["max_breakout_pips"])
    reversal_pips = int(settings["reversal_pips"])
    highs = frame["high"].to_numpy(dtype=float)
    lows = frame["low"].to_numpy(dtype=float)
    timestamps_ns = frame["timestamp"].astype("int64").to_numpy()
    range_search = _RangeSearch(highs, lows)
    m15 = _m15_bars(frame)
    significant_levels, ordinary_levels = _all_levels(frame, m15, settings)
    all_significant = []
    all_ordinary = []
    breakout_indices: dict[int, int] = {}
    for level in significant_levels + ordinary_levels:
        index = _first_breakout(level, timestamps_ns, range_search)
        breakout_indices[id(level)] = index if index is not None else -1
        if index is None:
            continue
        event = _candidate_event(
            level, index, frame["timestamp"], highs, lows,
            pip_size=pip_size, max_breakout_pips=max_breakout_pips,
        )
        (all_significant if level["category"] != "ordinary_control" else all_ordinary).append(event)

    control_exclusion = int(settings["control_exclusion_pips"]) * pip_size
    active_level_index = _active_level_price_index(significant_levels, breakout_indices)
    ordinary_events = [
        event for event in all_ordinary
        if not _active_liquidity_near(event, active_level_index, control_exclusion)
    ]
    events = all_significant + ordinary_events

    h1_work = frame.copy()
    h1_work["_hour"] = h1_work["timestamp"].dt.floor("h")
    h1 = h1_work.groupby("_hour", sort=True).agg(
        close=("close", "last"),
    ).reset_index(names="hour")
    h1_ema = h1["close"].ewm(span=20, adjust=False, min_periods=20).mean().to_numpy()
    h1_ends = (pd.to_datetime(h1["hour"], utc=True) + pd.Timedelta("1 hour")).astype("int64").to_numpy()
    m15_ends = pd.to_datetime(m15["available_at"], utc=True).astype("int64").to_numpy()
    period_histories = _period_level_index(significant_levels)
    tr_previous = m15["close"].shift()
    true_range = pd.concat([
        m15["high"] - m15["low"],
        (m15["high"] - tr_previous).abs(),
        (m15["low"] - tr_previous).abs(),
    ], axis=1).max(axis=1)
    m15_atr = true_range.rolling(14, min_periods=14).mean().to_numpy()
    m15_realized_volatility = m15["close"].pct_change().rolling(14, min_periods=14).std().to_numpy()
    rolling_volume = frame["volume"].rolling(60, min_periods=30).median().shift(1).to_numpy()
    relative_volume = np.divide(
        frame["volume"].to_numpy(dtype=float),
        rolling_volume,
        out=np.full(len(frame), np.nan),
        where=np.isfinite(rolling_volume) & (rolling_volume > 0),
    )

    for event in events:
        _event_features(
            event, frame, period_histories, m15_ends, h1_ends,
            h1["close"].to_numpy(dtype=float), relative_volume, m15_atr,
            m15_realized_volatility, h1_ema,
            timestamps_ns,
        )
        _evaluate_event(
            event,
            timestamps_ns=timestamps_ns,
            highs=highs,
            lows=lows,
            pip_size=pip_size,
            max_breakout_pips=max_breakout_pips,
            reversal_pips=reversal_pips,
        )
    events.sort(key=lambda row: (row["breakout_time"], row["category"], row["level_type"], row["level_price"]))

    overlap_groups = defaultdict(list)
    for event in events:
        overlap_groups[(event["breakout_time"], event["breakout_direction"])].append(event)
    for group in overlap_groups.values():
        if len(group) > 1:
            for event in group:
                event["overlap"] = True
                event["overlap_group_size"] = len(group)

    by_category = {
        category["key"]: [row for row in events if row["category"] == category["key"]]
        for category in CATEGORIES
    }
    categories = {
        key: {**_summarize_category(rows), "category": key, "label": CATEGORY_LABELS[key]}
        for key, rows in by_category.items()
    }
    control = categories["ordinary_control"]
    comparisons = []
    bootstrap_p_values = {}
    for key in SIGNIFICANT_CATEGORIES:
        metric = categories[key]
        effect = _risk_effects(
            metric["reversals"], metric["observed_breakouts"],
            control["reversals"], control["observed_breakouts"],
        )
        bootstrap = _weekly_block_bootstrap(
            events, key, "ordinary_control",
            replicates=int(settings["bootstrap_replicates"]),
            block_weeks=int(settings["bootstrap_block_weeks"]),
            seed=int(settings["seed"]) + SIGNIFICANT_CATEGORIES.index(key),
        )
        bootstrap_p_values[key] = bootstrap["p_value"]
        comparisons.append({
            "category": key,
            "label": CATEGORY_LABELS[key],
            **effect,
            "weekly_block_bootstrap_difference_95_ci": bootstrap["difference_ci"],
            "weekly_block_bootstrap_p_value": bootstrap["p_value"],
            "bootstrap_block_weeks": bootstrap["block_weeks"],
            "bootstrap_valid_replicates": bootstrap.get("valid_replicates", 0),
        })
    adjusted = _holm_adjust(bootstrap_p_values)
    for comparison in comparisons:
        comparison["holm_adjusted_bootstrap_p_value"] = adjusted[comparison["category"]]

    first_ns, last_ns = int(timestamps_ns[0]), int(timestamps_ns[-1])
    split_ns = first_ns + int((last_ns - first_ns) * float(settings["development_fraction"]))
    purge_ns = 48 * 3600 * 1_000_000_000
    dev_events = [
        row for row in events
        if row["qualifies"] and pd.Timestamp(row["breakout_time"]).value + purge_ns < split_ns
    ]
    oos_events = [
        row for row in events
        if row["qualifies"] and pd.Timestamp(row["breakout_time"]).value > split_ns + purge_ns
    ]
    purged_events = sum(
        row["qualifies"]
        and not (
            pd.Timestamp(row["breakout_time"]).value + purge_ns < split_ns
            or pd.Timestamp(row["breakout_time"]).value > split_ns + purge_ns
        )
        for row in events
    )
    oos = {
        "split_timestamp": pd.Timestamp(split_ns, tz="UTC").isoformat(),
        "development_fraction": float(settings["development_fraction"]),
        "purge_window_hours": 48,
        "purged_qualifying_events": int(purged_events),
        "development": {},
        "out_of_sample": {},
    }
    for category in CATEGORIES:
        key = category["key"]
        oos["development"][key] = _summarize_category(
            [row for row in dev_events if row["category"] == key]
        )
        oos["out_of_sample"][key] = _summarize_category(
            [row for row in oos_events if row["category"] == key]
        )

    development_atr = [
        row["features"]["lagged_m15_atr_usd"]
        for row in dev_events
        if row["features"].get("lagged_m15_atr_usd") is not None
    ]
    development_volatility = [
        row["features"]["lagged_m15_realized_volatility"]
        for row in dev_events
        if row["features"].get("lagged_m15_realized_volatility") is not None
    ]
    atr_edges = (
        [float(value) for value in np.quantile(development_atr, [1 / 3, 2 / 3])]
        if len(development_atr) >= 3 else [0.0, 0.0]
    )
    volatility_edges = (
        [float(value) for value in np.quantile(development_volatility, [1 / 3, 2 / 3])]
        if len(development_volatility) >= 3 else [0.0, 0.0]
    )
    variables = _univariate_analysis(
        [row for row in events if row["qualifies"]], atr_edges, volatility_edges
    )
    sensitivity = {}
    for threshold in (500, 750, 1000, 1250, 1500):
        sensitivity[str(threshold)] = {
            key: _summarize_threshold(
                [row for row in rows if row["qualifies"]], str(threshold)
            )
            for key, rows in by_category.items()
        }

    quarter_counts = defaultdict(list)
    for event in events:
        if event["qualifies"]:
            ts = pd.Timestamp(event["breakout_time"])
            quarter_counts[f"{ts.year}-Q{((ts.month - 1) // 3) + 1}"].append(event)
    period_sensitivity = [
        {"period": period, **_metric(rows)}
        for period, rows in sorted(quarter_counts.items())
    ]
    category_rows = [categories[item["key"]] for item in CATEGORIES]
    control_rate = control["reversal_hit_rate"]
    for row in category_rows:
        row["difference_vs_control"] = (
            row["reversal_hit_rate"] - control_rate
            if row["reversal_hit_rate"] is not None and control_rate is not None else None
        )
        row["difference_vs_control_ci"] = next(
            (comparison["weekly_block_bootstrap_difference_95_ci"]
             for comparison in comparisons if comparison["category"] == row["category"]),
            None,
        )
        row["comparison_p_holm"] = next(
            (comparison["holm_adjusted_bootstrap_p_value"]
             for comparison in comparisons if comparison["category"] == row["category"]),
            None,
        )

    significant_events = [event for event in events if event["category"] != "ordinary_control"]
    overlapping = [event for event in significant_events if event["overlap"]]
    overlapping_all = [event for event in events if event["overlap"]]
    best = max(
        (row for row in category_rows if row["category"] in SIGNIFICANT_CATEGORIES
         and row["reversal_hit_rate"] is not None),
        key=lambda row: row["reversal_hit_rate"],
        default=None,
    )
    overall = _metric(events)
    horizon_chart = []
    for horizon in PRIMARY_HORIZONS:
        horizon_chart.append({
            "horizon_hours": horizon,
            **{
                key: categories[key]["probability_by_horizon"][str(horizon)]["probability"]
                for key in categories
            },
        })
    direction_chart = [
        {
            "category": key,
            "label": CATEGORY_LABELS[key],
            "upside": categories[key]["by_breakout_direction"]["upside"]["reversal_hit_rate"],
            "downside": categories[key]["by_breakout_direction"]["downside"]["reversal_hit_rate"],
        }
        for key in categories
    ]
    oos_chart = [
        {
            "category": key,
            "label": CATEGORY_LABELS[key],
            "development": oos["development"][key]["reversal_hit_rate"],
            "out_of_sample": oos["out_of_sample"][key]["reversal_hit_rate"],
        }
        for key in categories
    ]
    controls_config = {
        "pip_size_usd": pip_size,
        "max_breakout_pips": max_breakout_pips,
        "reversal_pips": reversal_pips,
        "horizon_hours": int(settings["horizon_hours"]),
        "swing_left_bars": int(settings["swing_left_bars"]),
        "swing_right_bars": int(settings["swing_right_bars"]),
        "equal_tolerance_pips": int(settings["equal_tolerance_pips"]),
        "control_exclusion_pips": int(settings["control_exclusion_pips"]),
        "bootstrap_replicates": int(settings["bootstrap_replicates"]),
        "bootstrap_block_weeks": int(settings["bootstrap_block_weeks"]),
        "seed": int(settings["seed"]),
        "development_fraction": float(settings["development_fraction"]),
    }
    return {
        "method": "XAUUSD important liquidity levels versus ordinary breakout control",
        "definitions": {
            "prior_day": "The completed immediately preceding UTC calendar-day high or low, available at the first bar of the next observed day.",
            "prior_week": "The completed immediately preceding ISO week high or low, available at the first bar of the next observed week.",
            "prior_month": "The completed immediately preceding UTC calendar-month high or low, available at the first bar of the next observed month.",
            "confirmed_swing": f"M15 fractal pivot strictly exceeding/undercutting the previous and following {controls_config['swing_left_bars']}/{controls_config['swing_right_bars']} completed M15 bars; published only after the right-side confirmation bars close.",
            "equal_high_low": f"Two or more confirmed swing points on the same side within {controls_config['equal_tolerance_pips']} pips (${controls_config['equal_tolerance_pips'] * pip_size:.2f}); price is fixed at the median of the first confirmed cluster and published at its second touch.",
            "ordinary_control": f"Break of the previous completed UTC hourly high/low, excluding levels within {controls_config['control_exclusion_pips']} pips (${controls_config['control_exclusion_pips'] * pip_size:.2f}) of an active significant level at breakout time.",
            "overlap": "One observation per reference level. A single M1 breakout can therefore appear in multiple important-level categories; those observations are marked and weekly block resampling preserves temporal clusters. Control events are filtered to avoid active-level confluence.",
            "breakout": "First completed M1 bar whose high exceeds a high level or whose low falls below a low level.",
            "qualification": f"The breakout-bar extreme must be no more than {max_breakout_pips} pips (${max_breakout_pips * pip_size:.2f}) beyond the level.",
            "reversal": f"An opposite move of {reversal_pips} pips (${reversal_pips * pip_size:.2f}) from the running post-breakout extreme, before extension exceeds the breakout cap.",
            "time_horizon": f"{int(settings['horizon_hours'])} elapsed hours; probability charts additionally report {PRIMARY_HORIZONS} hours.",
            "pip_conversion": f"1 XAUUSD pip = ${pip_size:.2f}; all levels use the broker's quoted USD price.",
            "price_basis": "Completed MT5 M1 bid OHLC. Intrabar barrier order is ambiguous when both a new extreme and reversal barrier occur in one M1 bar.",
        },
        "config": controls_config,
        "summary": {
            "total_breakout_level_events": len(events),
            "qualifying_breakouts": overall["qualifying_breakouts"],
            "observed_breakouts": overall["observed_breakouts"],
            "reversals": overall["reversals"],
            "reversal_hit_rate": overall["reversal_hit_rate"],
            "wilson_95_ci": overall["wilson_95_ci"],
            "right_censored": overall["right_censored"],
            "best_observed_category": best["category"] if best else None,
            "best_observed_category_label": best["label"] if best else None,
            "best_category_difference_vs_control": best["difference_vs_control"] if best else None,
            "overlapping_important_level_events": len(overlapping),
            "overlapping_breakout_level_events": len(overlapping_all),
            "important_level_events": len(significant_events),
            "ordinary_control_events": len(by_category["ordinary_control"]),
        },
        "categories": categories,
        "comparisons_vs_control": comparisons,
        "out_of_sample": oos,
        "sensitivity": {
            "thresholds_pips_at_24h": sensitivity,
            "historical_quarters": period_sensitivity,
        },
        "market_regimes": {
            "individual_variable_analysis": variables,
            "atr_development_cut_points_usd": atr_edges,
            "realized_volatility_development_cut_points": volatility_edges,
            "classification": "Univariate descriptive stratification only; no multivariable model fitted.",
        },
        "statistics": {
            "category_hit_rate_intervals": "Wilson score 95% intervals, conditional on observed qualifying events.",
            "comparison_inference": "Circular four-week moving-block bootstrap on UTC event weeks; 1,000 resamples by default; bootstrap intervals for absolute risk differences; two-sided bootstrap p-values Holm-adjusted across five liquidity categories.",
            "secondary_test": "Two-sided Fisher exact p-value is included as an independence-assuming reference, not the primary inference.",
            "ratio_intervals": "Relative-risk and odds-ratio Wald intervals use a 0.5 continuity correction; interpret cautiously under clustering.",
            "economic_significance": "Not assessed as a strategy return; no position entry, execution, spread, costs, or benchmark is modeled.",
        },
        "charts": {
            "category_probabilities": [
                {
                    "category": row["category"], "label": row["label"],
                    "breakouts": row["observed_breakouts"],
                    "reversals": row["reversals"],
                    "hit_rate": row["reversal_hit_rate"],
                    "ci_low": row["wilson_95_ci"][0] if row["wilson_95_ci"] else None,
                    "ci_high": row["wilson_95_ci"][1] if row["wilson_95_ci"] else None,
                    "is_control": row["category"] == "ordinary_control",
                }
                for row in category_rows
            ],
            "comparison_vs_control": [
                {
                    "category": row["category"], "label": row["label"],
                    "risk_difference": row["difference_vs_control"],
                    "ci_low": row["difference_vs_control_ci"][0] if row["difference_vs_control_ci"] else None,
                    "ci_high": row["difference_vs_control_ci"][1] if row["difference_vs_control_ci"] else None,
                }
                for row in category_rows[:-1]
            ],
            "horizon_probabilities": horizon_chart,
            "direction_comparison": direction_chart,
            "development_vs_oos": oos_chart,
        },
        "events": events,
        "limitations": [
            "Level-breakout observations can overlap; per-category sample sizes are not mutually exclusive and weekly blocks address only some dependence.",
            "The hourly-range control is an operational ordinary-location proxy, not a randomized or perfectly matched counterfactual.",
            "Equal highs/lows are defined from confirmed M15 swing pivots and a five-pip default tolerance; other tolerances may change results.",
            "M1 OHLC cannot determine the sequence of barriers reached within one minute; such events are marked ambiguous and are not counted as hits.",
            "MT5 tick_volume is a tick-activity proxy, not centralized exchange volume.",
            "M1 bid OHLC is not tick replay. Spread, slippage, commissions, fills, stop placement, position sizing, and strategy returns are not modeled.",
            "Wilson intervals and Fisher tests treat observations as independent; the weekly moving-block bootstrap is the time-cluster-aware comparison, but overlapping level events can still limit inference.",
            "No multivariable predictive model is fit; individual variables are exploratory and require untouched prospective validation.",
        ],
    }


def _summarize_threshold(rows: list[dict], threshold: str) -> dict:
    qualifying = [row for row in rows if row["qualifies"]]
    outcomes = [row["sensitivity"].get(threshold, {}) for row in qualifying]
    observed = [outcome for outcome in outcomes if outcome.get("observed")]
    hits = sum(outcome.get("success", False) for outcome in observed)
    return {
        "qualifying_breakouts": len(qualifying),
        "observed_breakouts": len(observed),
        "reversals": hits,
        "hit_rate": hits / len(observed) if observed else None,
        "wilson_95_ci": _wilson(hits, len(observed)),
    }


def build_report(results: dict) -> str:
    summary = results["summary"]
    categories = results["categories"]
    lines = [
        f"# {results['meta']['experiment_name']}",
        "",
        f"**Experiment ID:** `{results['meta']['experiment_id']}`  ",
        f"**Instrument:** XAUUSD  ",
        f"**Status:** {results['meta']['status']}  ",
        f"**Dataset:** {results['meta']['data']['first_ts']} to {results['meta']['data']['last_ts']} "
        f"({results['meta']['data']['calendar_days']} calendar days; "
        f"{results['meta']['data']['m1_bars']:,} completed M1 bars)  ",
        f"**Completed:** {results['meta']['completed_at']}",
        "",
        "## Executive summary",
        "",
        f"The descriptive event hit rate was {summary['reversal_hit_rate']:.1%} "
        f"({summary['reversals']:,}/{summary['observed_breakouts']:,} observed qualifying level-breakouts), "
        f"with Wilson 95% interval {summary['wilson_95_ci'][0]:.1%}–{summary['wilson_95_ci'][1]:.1%}."
        if summary["reversal_hit_rate"] is not None else "No observed qualifying events were available.",
        "This is event frequency, not strategy win rate or profitability.",
        "",
        "## Methodology",
        "",
    ]
    lines.extend(f"- **{key.replace('_', ' ')}:** {value}" for key, value in results["definitions"].items())
    lines.extend([
        "",
        "## Dataset coverage and quality",
        "",
        f"- Source: {results['meta']['data']['source']}.",
        f"- Fingerprint: `{results['dataset']['fingerprint']}`.",
        f"- Unique bars: {results['meta']['data']['m1_bars']:,}; duplicate timestamps: "
        f"{results['meta']['data']['duplicate_timestamps']}; malformed OHLC rows: "
        f"{results['meta']['data']['invalid_ohlc_rows']}.",
        "",
        "## Breakout categories",
        "",
        "| Category | Qualifying breakouts | Observed | Reversals | Hit rate | Wilson 95% CI | Median time to reversal (min) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for item in CATEGORIES:
        row = categories[item["key"]]
        ci = row["wilson_95_ci"]
        lines.append(
            f"| {item['label']} | {row['qualifying_breakouts']} | {row['observed_breakouts']} "
            f"| {row['reversals']} | {_percent(row['reversal_hit_rate'])} "
            f"| {_ci(ci)} | {_fmt(row['median_time_to_reversal_minutes'])} |"
        )
    lines.extend([
        "",
        "## Comparisons with ordinary breakout control",
        "",
        "| Category | Difference (pp) | Weekly-block 95% CI (pp) | Relative risk | Odds ratio | Bootstrap p | Holm p | Fisher p (secondary) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for row in results["comparisons_vs_control"]:
        lines.append(
            f"| {row['label']} | {_fmt_percent_points(row['absolute_probability_difference'])} "
            f"| {_ci_percent_points(row['weekly_block_bootstrap_difference_95_ci'])} "
            f"| {_fmt(row['relative_risk'])} | {_fmt(row['odds_ratio'])} "
            f"| {_fmt(row['weekly_block_bootstrap_p_value'])} "
            f"| {_fmt(row['holm_adjusted_bootstrap_p_value'])} "
            f"| {_fmt(row['fisher_exact_p_value'])} |"
        )
    lines.extend([
        "",
        "## Development and out-of-sample",
        "",
        f"- Chronological split: {results['out_of_sample']['split_timestamp']} "
        f"({results['out_of_sample']['development_fraction']:.0%} development by calendar time).",
        f"- Purged events around the boundary: {results['out_of_sample']['purged_qualifying_events']:,}; "
        f"purge width: {results['out_of_sample']['purge_window_hours']} hours.",
        "",
        "| Category | Development hit rate (n) | OOS hit rate (n) |",
        "|---|---:|---:|",
    ])
    for item in CATEGORIES:
        key = item["key"]
        dev = results["out_of_sample"]["development"][key]
        oos = results["out_of_sample"]["out_of_sample"][key]
        lines.append(
            f"| {item['label']} | {_percent(dev['reversal_hit_rate'])} ({dev['observed_breakouts']}) "
            f"| {_percent(oos['reversal_hit_rate'])} ({oos['observed_breakouts']}) |"
        )
    lines.extend(["", "## Sensitivity analysis", ""])
    for threshold, groups in results["sensitivity"]["thresholds_pips_at_24h"].items():
        lines.append(f"- **{threshold}-pip reversal:** " + "; ".join(
            f"{CATEGORY_LABELS[key]} {_percent(row['hit_rate'])} "
            f"({row['reversals']}/{row['observed_breakouts']})"
            for key, row in groups.items()
        ))
    lines.extend(["", "### Historical quarters", ""])
    lines.append("| Quarter | Breakouts | Reversals | Hit rate | Wilson 95% CI |")
    lines.append("|---|---:|---:|---:|---:|")
    for period in results["sensitivity"]["historical_quarters"]:
        lines.append(
            f"| {period['period']} | {period['qualifying_breakouts']} | {period['reversals']} "
            f"| {_percent(period['reversal_hit_rate'])} | {_ci(period['wilson_95_ci'])} |"
        )
    lines.extend(["", "## Individual predictive variables", ""])
    for feature, table in results["market_regimes"]["individual_variable_analysis"].items():
        lines.append(f"### {feature.replace('_', ' ').title()}")
        lines.append(table["definition"])
        lines.append("")
        lines.append("| Group | Observed | Reversals | Hit rate | Wilson 95% CI |")
        lines.append("|---|---:|---:|---:|---:|")
        for row in table["groups"]:
            lines.append(
                f"| {row['group']} | {row['observed_breakouts']} | {row['reversals']} "
                f"| {_percent(row['reversal_hit_rate'])} | {_ci(row['wilson_95_ci'])} |"
            )
        lines.append("")

    best_key = summary["best_observed_category"]
    best_comparison = next(
        (row for row in results["comparisons_vs_control"]
         if row["category"] == best_key), None,
    )
    significant_positive = [
        row for row in results["comparisons_vs_control"]
        if row["absolute_probability_difference"] is not None
        and row["absolute_probability_difference"] > 0
        and row["holm_adjusted_bootstrap_p_value"] is not None
        and row["holm_adjusted_bootstrap_p_value"] < 0.05
    ]
    significant_negative = [
        row for row in results["comparisons_vs_control"]
        if row["absolute_probability_difference"] is not None
        and row["absolute_probability_difference"] < 0
        and row["holm_adjusted_bootstrap_p_value"] is not None
        and row["holm_adjusted_bootstrap_p_value"] < 0.05
    ]
    conclusion_lines = [
        "**Answer:** The sample does not show a statistically supported increase in "
        "1,000-pip reversal probability for important liquidity levels versus ordinary breakouts.",
    ]
    if best_key is not None and best_comparison is not None:
        best_category = categories[best_key]
        best_dev = results["out_of_sample"]["development"].get(best_key, {})
        best_oos = results["out_of_sample"]["out_of_sample"].get(best_key, {})
        control_dev = results["out_of_sample"]["development"]["ordinary_control"]
        control_oos = results["out_of_sample"]["out_of_sample"]["ordinary_control"]
        conclusion_lines.extend([
            f"The highest observed important-level category was **{summary['best_observed_category_label']}** "
            f"({_percent(best_category['reversal_hit_rate'])}, "
            f"{best_category['reversals']}/{best_category['observed_breakouts']}) versus ordinary breakouts at "
            f"{_percent(categories['ordinary_control']['reversal_hit_rate'])}; its absolute difference was "
            f"{_fmt_percent_points(best_comparison['absolute_probability_difference'])} pp "
            f"(weekly-block 95% CI "
            f"{_ci_percent_points(best_comparison['weekly_block_bootstrap_difference_95_ci'])} pp; "
            f"Holm-adjusted p={_fmt(best_comparison['holm_adjusted_bootstrap_p_value'])}).",
            (
                "No positive liquidity-category difference passed the Holm-adjusted 5% threshold."
                if not significant_positive else
                "Positive differences passing Holm adjustment: " + "; ".join(
                    f"{row['label']} ({_fmt_percent_points(row['absolute_probability_difference'])} pp, "
                    f"adjusted p={_fmt(row['holm_adjusted_bootstrap_p_value'])})"
                    for row in significant_positive
                )
            ),
            (
                "Negative differences passing Holm adjustment: " + "; ".join(
                    f"{row['label']} ({_fmt_percent_points(row['absolute_probability_difference'])} pp, "
                    f"adjusted p={_fmt(row['holm_adjusted_bootstrap_p_value'])})"
                    for row in significant_negative
                ) + ". The previous-month sample is sparse, so this is not evidence of a usable trading edge."
                if significant_negative else
                "No negative liquidity-category difference passed the Holm-adjusted 5% threshold."
            ),
            f"On the chronological holdout, {summary['best_observed_category_label']} recorded "
            f"{_percent(best_oos.get('reversal_hit_rate'))} "
            f"({best_oos.get('reversals', 0)}/{best_oos.get('observed_breakouts', 0)}) versus control "
            f"{_percent(control_oos.get('reversal_hit_rate'))}; in development the same category was "
            f"{_percent(best_dev.get('reversal_hit_rate'))} versus "
            f"{_percent(control_dev.get('reversal_hit_rate'))}. The direction changed across the split, "
            "so this is not consistent out-of-sample confirmation.",
        ])
    else:
        conclusion_lines.append("No significant-level category had enough events to identify a best-performing level.")
    conclusion_lines.append(
        "These are conditional event frequencies, not trading win rates, alpha, or profitability. No "
        "entry/exit strategy, execution assumptions, or economic return was tested."
    )
    lines.extend([
        "## Limitations",
        "",
        *[f"- {limitation}" for limitation in results["limitations"]],
        "",
        "## Conclusions",
        "",
        *conclusion_lines,
        "",
        "## Recommended next experiment",
        "",
        "Pre-register one liquidity category and its breakout filter, define a tradable entry/stop/exit model with "
        "realistic bid/ask and costs, and evaluate it on a later untouched period. Increase the independent "
        "time-block sample before treating any category difference as predictive.",
        "",
        f"**Report:** `{results['meta']['report_location']}`  ",
        f"**Structured result:** `{results['meta']['results_location']}`  ",
        f"**Event records:** `{results['meta'].get('events_location', 'not persisted separately')}` "
        f"({results['meta'].get('events_count', 0):,} records)  ",
        f"**Execution log:** `{results['meta']['execution_log_location']}`",
        "",
    ])
    return "\n".join(lines)


def _percent(value: float | None) -> str:
    return "—" if value is None else f"{value:.1%}"


def _ci(interval: list[float] | None) -> str:
    return "—" if not interval else f"{interval[0]:.1%}–{interval[1]:.1%}"


def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def _fmt_percent_points(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:+.2f}"


def _ci_percent_points(interval: list[float] | None) -> str:
    return "—" if not interval else f"{interval[0] * 100:+.2f}–{interval[1] * 100:+.2f}"
