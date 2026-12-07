"""Pre-registered gross XAUUSD liquidity-breakout strategy study (v3)."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time as datetime_time
from math import ceil
from typing import Callable
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from app.quant.level_limit_gold import prior_period_levels
from app.quant.gold_liquidity_comparison import (
    _active_level_price_index,
    _active_liquidity_near,
    _first_breakout,
    _make_swing_levels,
    _RangeSearch,
)

PIP_USD = 0.10
RISK_PIPS = 500
TARGETS_PIPS = (500, 1000, 1500)
RECOVERY_TARGETS_PIPS = (500, 1000)
LEVEL_PRIORITY = {
    "prior_month": 0,
    "prior_week": 1,
    "prior_day": 2,
    "session_asia": 3,
    "session_london": 4,
    "session_new_york": 5,
    "equal_high_low": 6,
    "confirmed_swing": 7,
    "ordinary_control": 8,
}
LEVEL_LABELS = {
    "prior_day": "Previous day high/low",
    "prior_week": "Previous week high/low",
    "prior_month": "Previous month high/low",
    "session_asia": "Asia session high/low",
    "session_london": "London session high/low",
    "session_new_york": "New York session high/low",
    "confirmed_swing": "Confirmed M15 swing high/low",
    "equal_high_low": "Equal highs/lows",
    "ordinary_control": "Previous completed M15 high/low (control)",
    "prior_month_week_day_combined": "Previous month + week + day",
    "prior_month_week_day_equal_combined": "Previous month + week + day + equal highs/lows",
    "sessions_combined": "Asia + London + New York sessions",
    "prior_month_week_day_sessions_combined": "Previous month + week + day + sessions",
}
SESSION_WINDOWS = {
    "session_asia": {
        "label": "Asia",
        "timezone": "Asia/Tokyo",
        "start": datetime_time(0, 0),
        "end": datetime_time(9, 0),
    },
    "session_london": {
        "label": "London",
        "timezone": "Europe/London",
        "start": datetime_time(8, 0),
        "end": datetime_time(17, 0),
    },
    "session_new_york": {
        "label": "New York",
        "timezone": "America/New_York",
        "start": datetime_time(8, 0),
        "end": datetime_time(17, 0),
    },
}
COMPOSITE_LEVEL_SCOPES = {
    "prior_month_week_day_combined": {"prior_month", "prior_week", "prior_day"},
    "prior_month_week_day_equal_combined": {
        "prior_month", "prior_week", "prior_day", "equal_high_low",
    },
    "sessions_combined": set(SESSION_WINDOWS),
    "prior_month_week_day_sessions_combined": {
        "prior_month", "prior_week", "prior_day", *SESSION_WINDOWS,
    },
}
ALL_LEVEL_CATEGORIES = tuple(LEVEL_PRIORITY)
MODE_SPECS = (
    {"key": "always_reversal", "kind": "close", "direction": "reverse"},
    {"key": "always_continuation", "kind": "close", "direction": "with"},
    {"key": "switch_3", "kind": "switch", "sweep_window": 3},
    {"key": "switch_5", "kind": "switch", "sweep_window": 5},
    {"key": "trend_breakout", "kind": "trend", "entry": "breakout"},
    {"key": "trend_pullback", "kind": "trend", "entry": "pullback"},
)
FLAG_NAMES = (
    "sweep_close_back_inside_3",
    "sweep_close_back_inside_5",
    "structure_shift",
    "wick_ratio_bin",
    "displacement_bin",
    "atr_regime",
    "trend_alignment",
    "breakout_direction",
    "session",
    "relative_tick_volume_bin",
)


def _resample(frame: pd.DataFrame, minutes: int, min_count: int) -> pd.DataFrame:
    work = frame.copy()
    work["timestamp"] = pd.to_datetime(work["timestamp"], utc=True)
    work["_bucket"] = work["timestamp"].dt.floor(f"{minutes}min")
    grouped = work.groupby("_bucket", sort=True)
    bars = grouped.agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
        count=("timestamp", "count"),
    ).reset_index(names="timestamp")
    bars["end"] = bars["timestamp"] + pd.Timedelta(minutes=minutes)
    complete_through = work["timestamp"].max() + pd.Timedelta(minutes=1)
    bars = bars[(bars["count"] >= min_count) & (bars["end"] <= complete_through)].copy()
    return bars.reset_index(drop=True)


def _prepare_bars(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    required = {"timestamp", "open", "high", "low", "close", "volume"}
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"XAUUSD bars missing columns: {', '.join(sorted(missing))}")
    m1 = frame.loc[:, sorted(required)].copy()
    m1["timestamp"] = pd.to_datetime(m1["timestamp"], utc=True)
    m1 = m1.sort_values("timestamp").drop_duplicates("timestamp", keep="last").reset_index(drop=True)
    if m1.empty:
        raise ValueError("XAUUSD M1 dataset is empty")
    prices = m1[["open", "high", "low", "close"]].to_numpy(dtype=float)
    if not np.isfinite(prices).all() or np.any(prices[:, 2] > prices[:, 1]):
        raise ValueError("XAUUSD M1 dataset contains invalid OHLC values")
    m5 = _resample(m1, 5, 4)
    m15 = _resample(m1, 15, 12)
    if m5.empty or m15.empty:
        raise ValueError("Not enough completed M1 data to build M5 and M15 bars")
    return m1, m5, m15


def _make_session_levels(
    m1: pd.DataFrame,
    categories: set[str] | None = None,
) -> list[dict]:
    """Create completed local-session highs/lows, published at session close."""
    levels: list[dict] = []
    timestamps = pd.to_datetime(m1["timestamp"], utc=True)
    sample_start = timestamps.min()
    sample_end = timestamps.max() + pd.Timedelta(minutes=1)
    frame = pd.DataFrame({
        "timestamp": timestamps,
        "high": m1["high"].to_numpy(dtype=float),
        "low": m1["low"].to_numpy(dtype=float),
    })

    for category, window in SESSION_WINDOWS.items():
        if categories is not None and category not in categories:
            continue
        timezone = ZoneInfo(window["timezone"])
        local = timestamps.dt.tz_convert(timezone)
        local_minute = local.dt.hour * 60 + local.dt.minute
        start_minute = window["start"].hour * 60 + window["start"].minute
        end_minute = window["end"].hour * 60 + window["end"].minute
        in_session = (local_minute >= start_minute) & (local_minute < end_minute)
        session_frame = frame.loc[in_session].copy()
        session_frame["_local_date"] = local.loc[in_session].dt.date.to_numpy()

        duration_minutes = end_minute - start_minute
        for local_date, rows in session_frame.groupby("_local_date", sort=True):
            start_local = pd.Timestamp(datetime.combine(local_date, window["start"]), tz=timezone)
            end_local = pd.Timestamp(datetime.combine(local_date, window["end"]), tz=timezone)
            start_utc = start_local.tz_convert("UTC")
            end_utc = end_local.tz_convert("UTC")
            if start_utc < sample_start or end_utc > sample_end:
                continue
            observed = rows["timestamp"]
            if (
                observed.min() > start_utc + pd.Timedelta(minutes=5)
                or observed.max() < end_utc - pd.Timedelta(minutes=5)
                or observed.nunique() < duration_minutes * 0.8
            ):
                continue

            available_at = end_utc.isoformat()
            available_ns = int(end_utc.value)
            local_date_text = local_date.isoformat()
            coverage = float(observed.nunique() / duration_minutes)
            for side, field in (("high", "high"), ("low", "low")):
                levels.append({
                    "category": category,
                    "level_type": f"{window['label'].lower().replace(' ', '_')}_{side}",
                    "side": side,
                    "price": float(rows[field].max() if side == "high" else rows[field].min()),
                    "available_at": available_at,
                    "available_ns": available_ns,
                    "session_name": window["label"],
                    "session_timezone": window["timezone"],
                    "session_local_date": local_date_text,
                    "session_start_at": start_utc.isoformat(),
                    "session_end_at": available_at,
                    "session_bar_coverage": coverage,
                })
    return levels


def _make_levels(
    m15: pd.DataFrame,
    config: dict,
    *,
    m1: pd.DataFrame | None = None,
) -> tuple[list[dict], list[dict]]:
    significant: list[dict] = []
    categories = set(config.get("level_categories", ALL_LEVEL_CATEGORIES))
    period_map = {
        "prior_day": "prior_day",
        "prior_week": "prior_week",
        "prior_month": "prior_month",
    }
    for level in prior_period_levels(m15[["timestamp", "high", "low"]]):
        category = next((value for prefix, value in period_map.items()
                         if level.kind.startswith(prefix)), None)
        if category is None or category not in categories:
            continue
        side = "high" if level.kind.endswith("_high") else "low"
        stamp = pd.Timestamp(level.available_at)
        significant.append({
            "category": category, "level_type": level.kind, "side": side,
            "price": float(level.price), "available_at": stamp.isoformat(),
            "available_ns": int(stamp.value),
        })

    if "confirmed_swing" in categories:
        swing_rows, _ = _make_swing_levels(
            m15.rename(columns={"end": "available_at"}),
            5,
            5,
            float(config["equal_tolerance_pips"]) * PIP_USD,
        )
        significant.extend(swing_rows)
    if "equal_high_low" in categories:
        significant.extend(_make_equal_touch_levels(
            m15, float(config["equal_tolerance_pips"]) * PIP_USD,
        ))
    if m1 is not None and categories.intersection(SESSION_WINDOWS):
        significant.extend(_make_session_levels(m1, categories))

    ordinary: list[dict] = []
    if "ordinary_control" in categories:
        starts = pd.to_datetime(m15["timestamp"], utc=True).astype("int64").to_numpy()
        for index in range(1, len(m15)):
            previous = m15.iloc[index - 1]
            available = int(starts[index])
            for side, field in (("high", "high"), ("low", "low")):
                stamp = pd.Timestamp(available, tz="UTC")
                ordinary.append({
                    "category": "ordinary_control",
                    "level_type": f"previous_m15_{side}",
                    "side": side,
                    "price": float(previous[field]),
                    "available_at": stamp.isoformat(),
                    "available_ns": available,
                })
    return significant, ordinary


def _make_equal_touch_levels(m15: pd.DataFrame, tolerance: float) -> list[dict]:
    """Publish a fixed equal-high/low level only after its second M15 touch."""
    ends = pd.to_datetime(m15["end"], utc=True)
    levels: list[dict] = []
    candidates: dict[str, dict[int, list[tuple[int, float]]]] = {
        "high": defaultdict(list), "low": defaultdict(list),
    }
    clusters: dict[str, dict[int, list[dict]]] = {
        "high": defaultdict(list), "low": defaultdict(list),
    }
    for index, row in m15.iterrows():
        for side, price in (("high", float(row["high"])), ("low", float(row["low"]))):
            bucket = int(np.floor(price / tolerance))
            neighbors = (bucket - 1, bucket, bucket + 1)
            cluster_matches = [
                item for neighbor in neighbors for item in clusters[side][neighbor]
                if abs(price - item["price"]) <= tolerance
            ]
            cluster = min(cluster_matches, key=lambda item: abs(price - item["price"])) \
                if cluster_matches else None
            if cluster is not None:
                cluster["last_touch_index"] = index
                continue
            matches = [
                candidate
                for neighbor in neighbors
                for candidate in candidates[side][neighbor]
                if candidate[0] != index and abs(price - candidate[1]) <= tolerance
            ]
            if matches:
                prior = min(matches, key=lambda candidate: abs(price - candidate[1]))
                for candidate in matches:
                    candidates[side][int(np.floor(candidate[1] / tolerance))].remove(candidate)
                level_price = float((price + prior[1]) / 2.0)
                available_at = ends.iloc[index]
                level = {
                    "category": "equal_high_low",
                    "level_type": f"equal_{side}s",
                    "side": side,
                    "price": level_price,
                    "available_at": available_at.isoformat(),
                    "available_ns": int(available_at.value),
                    "touches": 2,
                    "member_prices": [float(prior[1]), price],
                    "second_touch_time": available_at.isoformat(),
                    "tolerance_usd": float(tolerance),
                }
                levels.append(level)
                clusters[side][int(np.floor(level_price / tolerance))].append({
                    "price": level_price,
                    "last_touch_index": index,
                })
            else:
                candidates[side][bucket].append((index, price))
    return levels


def _m5_swings(m5: pd.DataFrame, left: int = 2, right: int = 2) -> dict[str, list[tuple[int, float]]]:
    highs = m5["high"].to_numpy(dtype=float)
    lows = m5["low"].to_numpy(dtype=float)
    ends = pd.to_datetime(m5["end"], utc=True).astype("int64").to_numpy()
    output: dict[str, list[tuple[int, float]]] = {"high": [], "low": []}
    for index in range(left, len(m5) - right):
        if highs[index] > max(highs[index - left:index].max(), highs[index + 1:index + right + 1].max()):
            output["high"].append((int(ends[index + right]), float(highs[index])))
        if lows[index] < min(lows[index - left:index].min(), lows[index + 1:index + right + 1].min()):
            output["low"].append((int(ends[index + right]), float(lows[index])))
    return output


def _session_regime_label(timestamp: pd.Timestamp) -> str:
    active = []
    stamp = pd.Timestamp(timestamp)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    else:
        stamp = stamp.tz_convert("UTC")
    for window in SESSION_WINDOWS.values():
        local = stamp.tz_convert(ZoneInfo(window["timezone"]))
        minute = local.hour * 60 + local.minute
        start = window["start"].hour * 60 + window["start"].minute
        end = window["end"].hour * 60 + window["end"].minute
        if start <= minute < end:
            active.append(window["label"].lower().replace(" ", "_"))
    return "+".join(active) if active else "off_session"


def _features(m1: pd.DataFrame, m5: pd.DataFrame, m15: pd.DataFrame,
              levels: list[dict], breakout_indices: dict[int, int],
              config: dict) -> list[dict]:
    m15_starts = pd.to_datetime(m15["timestamp"], utc=True).astype("int64").to_numpy()
    m15_ends = pd.to_datetime(m15["end"], utc=True).astype("int64").to_numpy()
    m15_high = m15["high"].to_numpy(dtype=float)
    m15_low = m15["low"].to_numpy(dtype=float)
    m15_close = m15["close"].to_numpy(dtype=float)
    m15_open = m15["open"].to_numpy(dtype=float)
    m15_vol = m15["volume"].to_numpy(dtype=float)

    prior_close = pd.Series(m15_close).shift(1)
    tr = pd.concat([
        pd.Series(m15_high - m15_low),
        pd.Series(np.abs(m15_high - prior_close.to_numpy())),
        pd.Series(np.abs(m15_low - prior_close.to_numpy())),
    ], axis=1).max(axis=1)
    atr = tr.rolling(14, min_periods=14).mean().to_numpy(dtype=float)
    ema50 = pd.Series(m15_close).ewm(span=50, adjust=False).mean().to_numpy(dtype=float)
    m15_slope = np.r_[np.nan, np.diff(ema50)]
    previous_volume_median = pd.Series(m15_vol).shift(1).rolling(60, min_periods=60).median().to_numpy(dtype=float)

    h1 = _resample(m1, 60, 45)
    h1_end_ns = pd.to_datetime(h1["end"], utc=True).astype("int64").to_numpy()
    h1_close = h1["close"].to_numpy(dtype=float)
    h1_ema20 = pd.Series(h1_close).ewm(span=20, adjust=False).mean().to_numpy(dtype=float)

    quarter_ids = np.array([
        int(ts.year) * 4 + ((int(ts.month) - 1) // 3)
        for ts in pd.to_datetime(m15["timestamp"], utc=True)
    ], dtype=np.int32)
    atr_regime = np.full(len(m15), "unavailable_first_quarter", dtype=object)
    for quarter in np.unique(quarter_ids):
        current = quarter_ids == quarter
        prior = (quarter_ids < quarter) & np.isfinite(atr)
        values = atr[prior]
        if len(values) < 30:
            continue
        low_cut, high_cut = np.quantile(values, [1 / 3, 2 / 3])
        selected = np.flatnonzero(current)
        usable = selected[np.isfinite(atr[selected])]
        atr_regime[usable[atr[usable] <= low_cut]] = "low"
        atr_regime[usable[(atr[usable] > low_cut) & (atr[usable] <= high_cut)]] = "mid"
        atr_regime[usable[atr[usable] > high_cut]] = "high"

    periods = defaultdict(list)
    for level in levels:
        periods[(level["category"], level["side"])].append(level)
    for rows in periods.values():
        rows.sort(key=lambda row: row["available_ns"])

    feature_rows: list[dict] = []
    for index in range(len(m15)):
        end_ns = int(m15_ends[index])
        h1_index = int(np.searchsorted(h1_end_ns, end_ns, side="right") - 1)
        h1_trend = "unavailable"
        if h1_index >= 0:
            deviation = h1_close[h1_index] / h1_ema20[h1_index] - 1
            h1_trend = "up" if deviation > 0.001 else "down" if deviation < -0.001 else "flat"
        slope = m15_slope[index]
        m15_trend = "unavailable" if not np.isfinite(slope) else "up" if slope > 0 else "down" if slope < 0 else "flat"
        prior_median = previous_volume_median[index]
        relative_volume = m15_vol[index] / prior_median if np.isfinite(prior_median) and prior_median > 0 else None
        if relative_volume is None:
            relative_volume_bin = "unavailable"
        elif relative_volume < 0.8:
            relative_volume_bin = "low"
        elif relative_volume > 1.2:
            relative_volume_bin = "high"
        else:
            relative_volume_bin = "normal"
        session = _session_regime_label(pd.Timestamp(m15["end"].iloc[index]))
        position = {}
        for category in ("prior_day", "prior_week", "prior_month"):
            side_prices = {}
            for side in ("high", "low"):
                candidates = periods[(category, side)]
                position_level = next(
                    (row for row in reversed(candidates) if row["available_ns"] <= m15_starts[index]),
                    None,
                )
                side_prices[side] = position_level["price"] if position_level else None
            close = float(m15_close[index])
            position[category] = (
                "above_range" if side_prices["high"] is not None and close > side_prices["high"] else
                "below_range" if side_prices["low"] is not None and close < side_prices["low"] else
                "inside_range" if side_prices["high"] is not None and side_prices["low"] is not None else
                "unavailable"
            )
        feature_rows.append({
            "h1_trend": h1_trend,
            "m15_trend": m15_trend,
            "atr_usd": float(atr[index]) if np.isfinite(atr[index]) else None,
            "atr_regime": str(atr_regime[index]),
            "relative_tick_volume": float(relative_volume) if relative_volume is not None else None,
            "relative_tick_volume_bin": relative_volume_bin,
            "session": session,
            "prior_day_position": position["prior_day"],
            "prior_week_position": position["prior_week"],
            "prior_month_position": position["prior_month"],
        })
    return feature_rows


def _inside_sweep(index: int, side: str, price: float, m15_close: np.ndarray,
                  max_bars: int) -> int | None:
    end = min(len(m15_close), index + max_bars + 1)
    if side == "high":
        hits = np.flatnonzero(m15_close[index + 1:end] <= price)
    else:
        hits = np.flatnonzero(m15_close[index + 1:end] >= price)
    return index + 1 + int(hits[0]) if len(hits) else None


def _structure_shift(index: int, direction: str, m15_end_ns: np.ndarray,
                     m5_end_ns: np.ndarray, m5_close: np.ndarray,
                     swings: dict[str, tuple[np.ndarray, np.ndarray]]) -> tuple[bool, str | None]:
    signal_ns = int(m15_end_ns[index])
    against_side = "low" if direction == "up" else "high"
    swing_times, swing_prices = swings[against_side]
    prior_index = int(np.searchsorted(swing_times, signal_ns, side="right") - 1)
    if prior_index < 0:
        return False, None
    pivot_price = float(swing_prices[prior_index])
    start = int(np.searchsorted(m5_end_ns, signal_ns, side="right"))
    end = int(np.searchsorted(m5_end_ns, signal_ns + 24 * 60 * 60 * 1_000_000_000, side="right"))
    if direction == "up":
        hits = np.flatnonzero(m5_close[start:end] < pivot_price)
    else:
        hits = np.flatnonzero(m5_close[start:end] > pivot_price)
    if not len(hits):
        return False, None
    timestamp = pd.Timestamp(m5_end_ns[start + int(hits[0])], tz="UTC").isoformat()
    return True, timestamp


def _build_events(m1: pd.DataFrame, m5: pd.DataFrame, m15: pd.DataFrame,
                  config: dict) -> tuple[list[dict], dict]:
    significant, ordinary = _make_levels(m15, config, m1=m1)
    m15_starts = pd.to_datetime(m15["timestamp"], utc=True).astype("int64").to_numpy()
    m15_ends = pd.to_datetime(m15["end"], utc=True).astype("int64").to_numpy()
    highs = m15["high"].to_numpy(dtype=float)
    lows = m15["low"].to_numpy(dtype=float)
    closes = m15["close"].to_numpy(dtype=float)
    open_prices = m15["open"].to_numpy(dtype=float)
    pip_size = float(config["pip_size_usd"])
    search = _RangeSearch(highs, lows)
    significant_breakouts = {id(level): _first_breakout(level, m15_starts, search) for level in significant}
    active_index = _active_level_price_index(
        significant,
        {key: value if value is not None else -1 for key, value in significant_breakouts.items()},
    )
    all_levels = significant + ordinary
    breakout_indices = {}
    candidates: list[dict] = []
    excluded_control = 0
    for level in all_levels:
        if level["category"] == "ordinary_control":
            level_event_idx = _first_breakout(level, m15_starts, search)
            if level_event_idx is None:
                breakout_indices[id(level)] = -1
                continue
            temporary = {
                "level_side": level["side"],
                "level_price": level["price"],
                "breakout_time_ns": int(m15_starts[level_event_idx]),
                "breakout_index": int(level_event_idx),
            }
            if _active_liquidity_near(
                temporary, active_index, int(config["control_exclusion_pips"]) * pip_size,
            ):
                excluded_control += 1
                breakout_indices[id(level)] = level_event_idx
                continue
        else:
            level_event_idx = significant_breakouts[id(level)]
        breakout_indices[id(level)] = level_event_idx if level_event_idx is not None else -1
        if level_event_idx is None:
            continue
        extension = (
            highs[level_event_idx] - level["price"] if level["side"] == "high"
            else level["price"] - lows[level_event_idx]
        )
        extension_pips = max(0.0, float(extension / pip_size))
        if extension_pips > int(config["max_breakout_pips"]):
            continue
        direction = "up" if level["side"] == "high" else "down"
        stamp = pd.Timestamp(m15["end"].iloc[level_event_idx])
        candidates.append({
            "candidate_id": f"{level['category']}:{level['level_type']}:{level_event_idx}:{level['price']:.5f}",
            "bar_index": int(level_event_idx),
            "timestamp": stamp.isoformat(),
            "timestamp_ns": int(m15_ends[level_event_idx]),
            "category": level["category"],
            "level_type": level["level_type"],
            "level_price": float(level["price"]),
            "level_side": level["side"],
            "direction": direction,
            "extension_pips": extension_pips,
        })

    by_bar: dict[int, list[dict]] = defaultdict(list)
    for row in candidates:
        by_bar[row["bar_index"]].append(row)
    features = _features(m1, m5, m15, significant, significant_breakouts, config)
    raw_m5_swings = _m5_swings(m5)
    m5_swings = {
        side: (
            np.asarray([row[0] for row in rows], dtype=np.int64),
            np.asarray([row[1] for row in rows], dtype=float),
        )
        for side, rows in raw_m5_swings.items()
    }
    m5_end_ns = pd.to_datetime(m5["end"], utc=True).astype("int64").to_numpy()
    m5_close = m5["close"].to_numpy(dtype=float)
    events: list[dict] = []
    for bar_index, rows in sorted(by_bar.items()):
        priority = sorted(rows, key=lambda row: (
            LEVEL_PRIORITY[row["category"]],
            row["level_type"], row["level_price"],
            0 if row["direction"] == "up" else 1,
        ))
        primary = priority[0]
        directions = sorted({row["direction"] for row in rows})
        direction_conflict = len(directions) > 1
        bar_open = float(open_prices[bar_index])
        bar_high = float(highs[bar_index])
        bar_low = float(lows[bar_index])
        bar_close = float(closes[bar_index])
        span = bar_high - bar_low
        wick = (
            bar_high - max(bar_open, bar_close) if primary["direction"] == "up"
            else min(bar_open, bar_close) - bar_low
        )
        wick_ratio = min(1.0, max(0.0, wick / span)) if span > 0 else None
        if wick_ratio is None:
            wick_bin = "unavailable"
        elif wick_ratio < 0.3:
            wick_bin = "low"
        elif wick_ratio > 0.6:
            wick_bin = "high"
        else:
            wick_bin = "mid"
        ext = primary["extension_pips"]
        displacement = "0-100" if ext <= 100 else "100-250" if ext <= 250 else "250-500"
        feature = features[bar_index]
        h1 = feature["h1_trend"]
        m15trend = feature["m15_trend"]
        if h1 == primary["direction"] and m15trend == primary["direction"]:
            alignment = "with_trend"
        elif h1 == ("down" if primary["direction"] == "up" else "up") and m15trend == h1:
            alignment = "counter_trend"
        else:
            alignment = "mixed"
        sweep3 = _inside_sweep(bar_index, primary["level_side"], primary["level_price"], closes, 3)
        sweep5 = _inside_sweep(bar_index, primary["level_side"], primary["level_price"], closes, 5)
        m5_shift, shift_time = _structure_shift(
            bar_index, primary["direction"], m15_ends, m5_end_ns, m5_close, m5_swings,
        )
        event = {
            "event_id": f"xau-v3-{bar_index:06d}",
            "bar_index": bar_index,
            "signal_time": primary["timestamp"],
            "signal_time_ns": primary["timestamp_ns"],
            "breakout_direction": primary["direction"],
            "primary_level_type": primary["category"],
            "primary_level_label": LEVEL_LABELS[primary["category"]],
            "primary_level_name": primary["level_type"],
            "primary_level_price": primary["level_price"],
            "level_types_broken": sorted({row["category"] for row in rows},
                                         key=lambda key: LEVEL_PRIORITY[key]),
            "level_names_broken": sorted({row["level_type"] for row in rows}),
            "all_broken_levels": [
                {"category": row["category"], "level_type": row["level_type"],
                 "side": row["level_side"], "price": row["level_price"]}
                for row in priority
            ],
            "direction_conflict": direction_conflict,
            "direction_conflict_rule": (
                "Priority-level direction; month > week > day > Asia > London > New York "
                "> equal > swing > control."
            ),
            "level_events_before_dedup": len(rows),
            "initial_displacement_pips": ext,
            "cooldown_suppressed": False,
            "flags": {
                "sweep_close_back_inside_3": sweep3 is not None,
                "sweep_close_back_inside_5": sweep5 is not None,
                "sweep_3_confirmation_time": pd.Timestamp(m15["end"].iloc[sweep3]).isoformat() if sweep3 is not None else None,
                "sweep_3_confirmation_index": sweep3,
                "sweep_5_confirmation_time": pd.Timestamp(m15["end"].iloc[sweep5]).isoformat() if sweep5 is not None else None,
                "sweep_5_confirmation_index": sweep5,
                "structure_shift": m5_shift,
                "structure_shift_time": shift_time,
                "wick_ratio": wick_ratio,
                "wick_ratio_bin": wick_bin,
                "displacement_bin": displacement,
                "atr_usd": feature["atr_usd"],
                "atr_regime": feature["atr_regime"],
                "h1_trend": feature["h1_trend"],
                "m15_trend": feature["m15_trend"],
                "trend_alignment": alignment,
                "breakout_direction": primary["direction"],
                "session": feature["session"],
                "relative_tick_volume": feature["relative_tick_volume"],
                "relative_tick_volume_bin": feature["relative_tick_volume_bin"],
                "prior_day_position": feature["prior_day_position"],
                "prior_week_position": feature["prior_week_position"],
                "prior_month_position": feature["prior_month_position"],
            },
        }
        events.append(event)

    last_signal_by_direction: dict[str, int] = {}
    cooldown_ns = int(config["cooldown_minutes"]) * 60 * 1_000_000_000
    for event in events:
        direction = event["breakout_direction"]
        last = last_signal_by_direction.get(direction)
        event["cooldown_suppressed"] = last is not None and event["signal_time_ns"] - last < cooldown_ns
        if not event["cooldown_suppressed"]:
            last_signal_by_direction[direction] = event["signal_time_ns"]

    counts = {
        "all_qualifying_level_events_before_dedup": len(candidates),
        "deduplicated_breakout_bars": len(events),
        "level_events_removed_by_dedup": len(candidates) - len(events),
        "level_events_by_type_before_dedup": {
            key: sum(row["category"] == key for row in candidates) for key in LEVEL_PRIORITY
        },
        "deduplicated_events_by_primary_type": {
            key: sum(event["primary_level_type"] == key for event in events) for key in LEVEL_PRIORITY
        },
        "deduplicated_events_with_type_flag": {
            key: sum(key in event["level_types_broken"] for event in events) for key in LEVEL_PRIORITY
        },
        "cooldown_suppressed_events": sum(event["cooldown_suppressed"] for event in events),
        "control_levels_excluded_near_significant": excluded_control,
    }
    return events, {
        "counts": counts,
        "m1": m1,
        "m5": m5,
        "m15": m15,
        "m15_starts_ns": m15_starts,
        "m15_ends_ns": m15_ends,
    }


class _M1Search:
    def __init__(self, highs: np.ndarray, lows: np.ndarray):
        self.length = len(highs)
        self.size = 1 << (self.length - 1).bit_length()
        self.maximum = np.full(self.size * 2, -np.inf)
        self.minimum = np.full(self.size * 2, np.inf)
        self.maximum[self.size:self.size + self.length] = highs
        self.minimum[self.size:self.size + self.length] = lows
        for node in range(self.size - 1, 0, -1):
            self.maximum[node] = max(self.maximum[node * 2], self.maximum[node * 2 + 1])
            self.minimum[node] = min(self.minimum[node * 2], self.minimum[node * 2 + 1])

    def first_ge(self, start: int, end: int, price: float) -> int | None:
        return self._first(self.maximum, 1, 0, self.size, start, end, price, True)

    def first_le(self, start: int, end: int, price: float) -> int | None:
        return self._first(self.minimum, 1, 0, self.size, start, end, price, False)

    def _first(self, tree: np.ndarray, node: int, left: int, right: int,
               start: int, end: int, price: float, greater_equal: bool) -> int | None:
        if right <= start or left >= end:
            return None
        if greater_equal and tree[node] < price:
            return None
        if not greater_equal and tree[node] > price:
            return None
        if right - left == 1:
            return left if left < self.length else None
        middle = (left + right) // 2
        found = self._first(tree, node * 2, left, middle, start, end, price, greater_equal)
        if found is not None:
            return found
        return self._first(tree, node * 2 + 1, middle, right, start, end, price, greater_equal)

    def minmax(self, start: int, end: int) -> tuple[float, float]:
        left, right = start + self.size, end + self.size
        low, high = np.inf, -np.inf
        while left < right:
            if left & 1:
                low = min(low, self.minimum[left])
                high = max(high, self.maximum[left])
                left += 1
            if right & 1:
                right -= 1
                low = min(low, self.minimum[right])
                high = max(high, self.maximum[right])
            left //= 2
            right //= 2
        return float(low), float(high)


def _simulate_position(
    direction: int,
    entry: float,
    entry_index: int,
    target_pips: int,
    times_ns: np.ndarray,
    opens: np.ndarray,
    closes: np.ndarray,
    search: _M1Search,
    config: dict,
) -> dict:
    risk_usd = int(config["stop_pips"]) * float(config["pip_size_usd"])
    target_usd = target_pips * float(config["pip_size_usd"])
    stop = entry - direction * risk_usd
    target = entry + direction * target_usd
    max_minutes = int(config["max_hold_bars"]) * 15
    expiry_ns = int(times_ns[entry_index]) + max_minutes * 60 * 1_000_000_000
    end = min(int(np.searchsorted(times_ns, expiry_ns, side="left")), len(times_ns))
    if end <= entry_index:
        return {"filled": False}

    intrabar_entry = not np.isclose(entry, opens[entry_index], rtol=0.0, atol=1e-10)
    if direction > 0:
        stop_index = search.first_le(entry_index, end, stop)
        target_any_index = search.first_ge(entry_index, end, target)
        target_index = search.first_ge(entry_index + int(intrabar_entry), end, target)
    else:
        stop_index = search.first_ge(entry_index, end, stop)
        target_any_index = search.first_le(entry_index, end, target)
        target_index = search.first_le(entry_index + int(intrabar_entry), end, target)

    ambiguous = stop_index is not None and stop_index == target_any_index
    if stop_index is not None and (target_index is None or stop_index <= target_index):
        exit_index = stop_index
        exit_reason = "stop"
        adverse_gap = (direction > 0 and opens[exit_index] < stop) or (direction < 0 and opens[exit_index] > stop)
        exit_price = float(opens[exit_index]) if adverse_gap else float(stop)
    elif target_index is not None:
        exit_index = target_index
        exit_reason = "target"
        favorable_gap = (direction > 0 and opens[exit_index] > target) or (direction < 0 and opens[exit_index] < target)
        exit_price = float(opens[exit_index]) if favorable_gap else float(target)
    else:
        exit_index = end - 1
        exit_reason = "end_of_data" if end == len(times_ns) and entry_index + max_minutes > len(times_ns) else "time"
        exit_price = float(closes[exit_index])

    excursion_start = entry_index + int(intrabar_entry)
    if exit_index < excursion_start:
        low = high = float(entry)
    else:
        low, high = search.minmax(excursion_start, exit_index + 1)
    if exit_reason == "stop":
        low, high = min(low, stop), max(high, stop)
    adverse = max(0.0, entry - low if direction > 0 else high - entry)
    favorable = max(0.0, high - entry if direction > 0 else entry - low)
    return {
        "filled": True,
        "direction": int(direction),
        "entry_price": float(entry),
        "entry_index": int(entry_index),
        "intrabar_entry": bool(intrabar_entry),
        "entry_time": pd.Timestamp(times_ns[entry_index], tz="UTC").isoformat(),
        "entry_time_ns": int(times_ns[entry_index]),
        "stop_price": float(stop),
        "target_price": float(target),
        "target_pips": int(target_pips),
        "exit_price": exit_price,
        "exit_index": int(exit_index),
        "exit_time": pd.Timestamp(times_ns[exit_index], tz="UTC").isoformat(),
        "exit_time_ns": int(times_ns[exit_index]),
        "exit_reason": exit_reason,
        "r": float(direction * (exit_price - entry) / risk_usd),
        "mae_r": float(adverse / risk_usd),
        "mfe_r": float(favorable / risk_usd),
        "ambiguous_stop_first": bool(ambiguous),
    }


def _close_entry(event: dict, direction: int, m15: pd.DataFrame,
                 m1_times: np.ndarray) -> tuple[float, int] | None:
    signal_index = int(event["bar_index"])
    start = int(np.searchsorted(m1_times, event["signal_time_ns"], side="left"))
    if start >= len(m1_times):
        return None
    return float(m15["close"].iloc[signal_index]), start


def _stop_entry(event: dict, direction: int, m15: pd.DataFrame,
                m1: pd.DataFrame, m1_times: np.ndarray,
                config: dict) -> tuple[float, int] | None:
    signal_index = int(event["bar_index"])
    start = int(np.searchsorted(m1_times, event["signal_time_ns"], side="left"))
    expiry_ns = event["signal_time_ns"] + int(config["continuation_expiry_bars"]) * 15 * 60 * 1_000_000_000
    end = int(np.searchsorted(m1_times, expiry_ns, side="left"))
    end = min(max(end, start), len(m1_times))
    if end <= start:
        return None
    point = float(config["point_usd"])
    opens = m1["open"].to_numpy(dtype=float)
    highs = m1["high"].to_numpy(dtype=float)
    lows = m1["low"].to_numpy(dtype=float)
    extreme = float(m15["high"].iloc[signal_index] if direction > 0 else m15["low"].iloc[signal_index])
    for index in range(start, end):
        trigger = extreme + direction * point
        if direction > 0:
            if opens[index] >= trigger:
                return float(opens[index]), index
            if highs[index] >= trigger:
                return float(trigger), index
            extreme = max(extreme, highs[index])
        else:
            if opens[index] <= trigger:
                return float(opens[index]), index
            if lows[index] <= trigger:
                return float(trigger), index
            extreme = min(extreme, lows[index])
    return None


def _pullback_entry(event: dict, direction: int, level_price: float,
                    m1: pd.DataFrame, m1_times: np.ndarray,
                    search: _M1Search, config: dict) -> tuple[float, int] | None:
    start = int(np.searchsorted(m1_times, event["signal_time_ns"], side="left"))
    expiry_ns = event["signal_time_ns"] + int(config["continuation_expiry_bars"]) * 15 * 60 * 1_000_000_000
    end = min(int(np.searchsorted(m1_times, expiry_ns, side="left")), len(m1_times))
    index = search.first_le(start, end, level_price) if direction > 0 else search.first_ge(start, end, level_price)
    if index is None:
        return None
    open_price = float(m1["open"].iloc[index])
    fill = min(level_price, open_price) if direction > 0 else max(level_price, open_price)
    return float(fill), int(index)


def _primary_entry(event: dict, mode: dict, m1: pd.DataFrame, m15: pd.DataFrame,
                   m1_times: np.ndarray, m1_search: _M1Search,
                   config: dict) -> tuple[int, float, int, str] | None:
    breakout = 1 if event["breakout_direction"] == "up" else -1
    flags = event["flags"]
    if mode["kind"] == "close":
        direction = breakout if mode["direction"] == "with" else -breakout
        found = _close_entry(event, direction, m15, m1_times)
        return (direction, found[0], found[1], "signal_close") if found else None
    if mode["kind"] == "switch":
        window = int(mode["sweep_window"])
        confirmation = flags[f"sweep_close_back_inside_{window}"]
        if confirmation:
            direction = -breakout
            confirmation_index = int(flags[f"sweep_{window}_confirmation_index"])
            start = int(np.searchsorted(m1_times, int(m15["end"].iloc[confirmation_index].value), side="left"))
            if start >= len(m1_times):
                return None
            return direction, float(m15["close"].iloc[confirmation_index]), start, f"sweep_close_{window}"
        found = _stop_entry(event, breakout, m15, m1, m1_times, config)
        return (breakout, found[0], found[1], "post_breakout_stop_entry") if found else None
    h1 = flags["h1_trend"]
    if h1 not in {"up", "down"} or h1 != event["breakout_direction"]:
        return None
    direction = 1 if h1 == "up" else -1
    if mode["entry"] == "breakout":
        found = _close_entry(event, direction, m15, m1_times)
        return (direction, found[0], found[1], "trend_breakout_close") if found else None
    found = _pullback_entry(
        event, direction, float(event["primary_level_price"]), m1, m1_times,
        m1_search, config,
    )
    return (direction, found[0], found[1], "trend_pullback_limit") if found else None


def _recovery_chain(
    primary: dict,
    primary_direction: int,
    variant: str,
    recovery_target_pips: int,
    max_depth: int,
    times_ns: np.ndarray,
    opens: np.ndarray,
    closes: np.ndarray,
    search: _M1Search,
    config: dict,
) -> tuple[list[dict], list[dict]]:
    legs: list[dict] = []
    orders: list[dict] = []
    if not primary.get("filled") or primary.get("exit_reason") != "stop" or max_depth <= 0:
        return legs, orders
    prior_stop = float(primary["exit_price"])
    prior_stop_index = int(primary["exit_index"])
    one_pip = float(config["pip_size_usd"])
    offset = int(config["recovery_distance_pips"]) * one_pip
    expiry_minutes = int(config["recovery_expiry_hours"]) * 60
    m1_open = opens
    m1_high = search.maximum[search.size:search.size + search.length]
    m1_low = search.minimum[search.size:search.size + search.length]
    original_direction = primary_direction

    for depth in range(1, max_depth + 1):
        recovery_direction = original_direction if variant == "A" else -original_direction
        limit_price = prior_stop - original_direction * offset if variant == "A" else prior_stop + original_direction * offset
        submit_index = prior_stop_index + 1
        submit_ns = int(times_ns[prior_stop_index] + 60 * 1_000_000_000)
        expiry_ns = submit_ns + expiry_minutes * 60 * 1_000_000_000
        expire_index = min(int(np.searchsorted(times_ns, expiry_ns, side="left")), len(times_ns))
        fill_index = (
            search.first_le(submit_index, expire_index, limit_price)
            if recovery_direction > 0
            else search.first_ge(submit_index, expire_index, limit_price)
        )
        end_ns = int(times_ns[fill_index]) if fill_index is not None else min(expiry_ns, int(times_ns[-1]))
        orders.append({
            "depth": depth,
            "variant": variant,
            "direction": recovery_direction,
            "limit_price": float(limit_price),
            "submitted_at_ns": submit_ns,
            "closed_at_ns": end_ns,
            "filled": fill_index is not None,
        })
        if fill_index is None:
            break
        fill = min(limit_price, m1_open[fill_index]) if recovery_direction > 0 else max(limit_price, m1_open[fill_index])
        trade = _simulate_position(
            recovery_direction, float(fill), int(fill_index), recovery_target_pips,
            times_ns, opens, closes, search, config,
        )
        trade.update({
            "leg_type": "recovery",
            "leg_number": depth,
            "recovery_variant": variant,
            "recovery_order_price": float(limit_price),
        })
        legs.append(trade)
        if trade["exit_reason"] != "stop":
            break
        prior_stop = float(trade["exit_price"])
        prior_stop_index = int(trade["exit_index"])
    return legs, orders


def _pyramid_legs(
    primary: dict,
    direction: int,
    target_pips: int,
    m1: pd.DataFrame,
    times_ns: np.ndarray,
    search: _M1Search,
    config: dict,
) -> list[dict]:
    if not primary.get("filled"):
        return []
    start = int(primary["entry_index"]) + int(bool(primary.get("intrabar_entry")))
    end = int(primary["exit_index"])
    if end <= start:
        return []
    start_offset = int(config["pyramid_start_pips"]) * float(config["pip_size_usd"])
    interval = int(config["pyramid_interval_pips"]) * float(config["pip_size_usd"])
    opens = m1["open"].to_numpy(dtype=float)
    legs = []
    level = float(primary["entry_price"]) + direction * start_offset
    while True:
        index = (
            search.first_ge(start, end, level)
            if direction > 0
            else search.first_le(start, end, level)
        )
        if index is None:
            break
        fill = max(level, opens[index]) if direction > 0 else min(level, opens[index])
        leg = _simulate_position(
            direction, float(fill), int(index), target_pips,
            times_ns, opens, m1["close"].to_numpy(dtype=float), search, config,
        )
        leg.update({
            "leg_type": "pyramid_add",
            "leg_number": len(legs) + 1,
            "trigger_price": float(level),
        })
        legs.append(leg)
        level += direction * interval
    return legs


def _drawdown_duration(legs: list[dict]) -> float:
    if not legs:
        return 0.0
    exits = sorted(legs, key=lambda leg: (leg["exit_time_ns"], leg["entry_time_ns"]))
    equity = 0.0
    peak = 0.0
    peak_time = min(int(leg["entry_time_ns"]) for leg in legs)
    drawdown_start = None
    duration_ns = 0
    for leg in exits:
        equity += float(leg["r"])
        timestamp = int(leg["exit_time_ns"])
        if equity < peak and drawdown_start is None:
            drawdown_start = peak_time
        elif equity >= peak:
            if drawdown_start is not None:
                duration_ns += max(0, timestamp - drawdown_start)
                drawdown_start = None
            peak = equity
            peak_time = timestamp
    if drawdown_start is not None:
        duration_ns += max(0, int(exits[-1]["exit_time_ns"]) - drawdown_start)
    return duration_ns / 60_000_000_000


def _chain_result(primary: dict | None, add_ons: list[dict],
                  recovery_legs: list[dict], recovery_orders: list[dict],
                  event: dict, mode: dict, target_pips: int,
                  pyramid_enabled: bool, variant: str, recovery_target: int,
                  depth: int) -> dict:
    if not primary or not primary.get("filled"):
        return {
            "event_id": event["event_id"], "signal_time": event["signal_time"],
            "primary_filled": False, "primary_reason": "not_entered",
            "chain_r": 0.0, "trade_count": 0, "legs": [],
            "max_adverse_excursion_r": 0.0, "time_in_drawdown_minutes": 0.0,
            "ambiguous_stop_first_bars": 0, "recovery_orders": [],
        }
    used_recovery = recovery_legs[:depth]
    legs = [primary] + (add_ons if pyramid_enabled else []) + used_recovery
    chain_exit_ns = max(int(leg["exit_time_ns"]) for leg in legs)
    return {
        "event_id": event["event_id"],
        "signal_time": event["signal_time"],
        "chain_exit_time_ns": chain_exit_ns,
        "chain_exit_time": pd.Timestamp(chain_exit_ns, tz="UTC").isoformat(),
        "primary_filled": True,
        "primary_reason": primary["exit_reason"],
        "primary_entry_type": primary.get("entry_type"),
        "chain_r": float(sum(float(leg["r"]) for leg in legs)),
        "trade_count": len(legs),
        "legs": legs,
        "max_adverse_excursion_r": max(float(leg["mae_r"]) for leg in legs),
        "time_in_drawdown_minutes": _drawdown_duration(legs),
        "ambiguous_stop_first_bars": sum(bool(leg["ambiguous_stop_first"]) for leg in legs),
        "recovery_orders": [order for order in recovery_orders if int(order["depth"]) <= depth],
        "recovery_variant": variant,
        "recovery_target_pips": recovery_target,
        "recovery_depth": depth,
        "pyramiding": pyramid_enabled,
        "mode": mode["key"],
        "target_pips": target_pips,
    }


def _max_concurrent_orders(orders: list[dict]) -> int:
    edges = []
    for order in orders:
        if int(order["closed_at_ns"]) <= int(order["submitted_at_ns"]):
            continue
        edges.append((int(order["submitted_at_ns"]), 1))
        edges.append((int(order["closed_at_ns"]), -1))
    # Close a fill/expiry before counting a new order submitted at the same time.
    edges.sort(key=lambda edge: (edge[0], edge[1]))
    active = maximum = 0
    for _, delta in edges:
        active += delta
        maximum = max(maximum, active)
    return maximum


def _drawdown_stats(returns: np.ndarray) -> tuple[float, int]:
    if not len(returns):
        return 0.0, 0
    equity = np.cumsum(returns)
    peaks = np.maximum.accumulate(np.r_[0.0, equity])[1:]
    drawdowns = peaks - equity
    longest = current = 0
    for value in returns:
        current = current + 1 if value < 0 else 0
        longest = max(longest, current)
    return float(np.max(drawdowns)), longest


def _financial_performance(
    chains: list[dict],
    events: list[dict],
    indices: np.ndarray,
    development_mask: np.ndarray,
    out_of_sample_mask: np.ndarray,
    settings: dict,
    cost_scenarios: list[dict],
    cost_assumptions: dict | None = None,
) -> dict:
    """Translate chain R into dollar outcomes while keeping legs separately visible."""
    filled = [
        (int(index), chains[int(index)])
        for index in indices
        if chains[int(index)]["primary_filled"]
    ]

    def chain_exit_time_ns(index: int, chain: dict) -> int:
        exit_time = chain.get("chain_exit_time_ns")
        if exit_time is not None:
            return int(exit_time)
        leg_exit_times = [
            int(leg["exit_time_ns"])
            for leg in chain["legs"]
            if leg.get("exit_time_ns") is not None
        ]
        return max(leg_exit_times, default=int(events[index]["signal_time_ns"]))

    filled.sort(key=lambda pair: chain_exit_time_ns(pair[0], pair[1]))

    risk_levels = (10.0, 25.0, 50.0, 100.0)
    capital_levels = (500.0, 1000.0, 2000.0, 5000.0)
    stop_distance = float(settings["stop_pips"]) * float(settings["pip_size_usd"])
    broker_spec = (cost_assumptions or {}).get("broker_spec_snapshot")
    contract_size = (broker_spec or {}).get("trade_contract_size")
    output = {
        "accounting_unit": "one R is the selected dollar risk per 500-pip stop, per filled leg",
        "contract_sizing": {
            "risk_usd_per_leg": list(risk_levels),
            "stop_distance_usd_per_unit": stop_distance,
            "equivalent_gold_units": {
                str(int(risk)): risk / stop_distance for risk in risk_levels
            },
            "equivalent_broker_lots": {
                str(int(risk)): (
                    risk / stop_distance / float(contract_size)
                    if contract_size is not None and float(contract_size) > 0 else None
                )
                for risk in risk_levels
            },
            "broker_spec_snapshot": broker_spec,
            "margin_requirement": None,
            "note": "Broker lots use a current MT5 contract-size snapshot only when available; this is not proof of historical contract terms or executable volume. Margin is not calculated.",
        },
        "capital_levels_usd": list(capital_levels),
        "cost_scenarios": {},
    }

    for cost in cost_scenarios:
        spread_price = cost.get("spread_price")
        slippage_pips_per_fill = float(cost.get("slippage_pips_per_fill", 0.0))
        cost_r_per_leg = (
            (float(spread_price) + 2.0 * slippage_pips_per_fill * float(settings["pip_size_usd"]))
            / stop_distance
            if spread_price is not None else 0.0
        )
        scenario_result = {
            "label": cost["label"],
            "gross_only": cost["key"] == "gross",
            "spread_price_per_round_trip": spread_price,
            "slippage_pips_per_fill": slippage_pips_per_fill,
            "commission_included": False,
            "swap_included": False,
            "commission_note": "Broker commission was unavailable and is excluded.",
            "swap_note": "Historical financing rates were unavailable and are excluded.",
            "risk_levels": {},
        }

        for risk_usd in risk_levels:
            gross_chain_r = np.asarray(
                [float(chain["chain_r"]) for _, chain in filled], dtype=float
            )
            leg_counts = np.asarray(
                [int(chain["trade_count"]) for _, chain in filled], dtype=float
            )
            net_chain_r = gross_chain_r - cost_r_per_leg * leg_counts
            exit_times = [
                chain_exit_time_ns(index, chain)
                for index, chain in filled
            ]
            gross_usd = gross_chain_r * risk_usd
            net_usd = net_chain_r * risk_usd
            max_dd_r, losing_streak = _drawdown_stats(net_chain_r)
            gross_profit = float(gross_usd[gross_usd > 0].sum())
            gross_losses = float(-gross_usd[gross_usd < 0].sum())
            net_profit = float(net_usd.sum())
            net_wins = int((net_usd > 0).sum())
            net_losses = int((net_usd < 0).sum())
            net_breakeven = int((net_usd == 0).sum())
            net_gains = float(net_usd[net_usd > 0].sum())
            net_loss_amount = float(-net_usd[net_usd < 0].sum())
            profit_factor = net_gains / net_loss_amount if net_loss_amount else None
            total_legs = int(leg_counts.sum())

            monthly: dict[str, float] = defaultdict(float)
            for value, exit_ns in zip(net_usd, exit_times):
                month = pd.Timestamp(exit_ns, tz="UTC").strftime("%Y-%m")
                monthly[month] += float(value)
            selected_times = [
                pd.Timestamp(events[int(index)]["signal_time"])
                for index in indices
            ]
            if selected_times:
                month_start = min(selected_times).tz_convert(None).to_period("M")
                month_end = max(selected_times).tz_convert(None).to_period("M")
                for month in pd.period_range(
                    month_start,
                    month_end,
                    freq="M",
                ):
                    monthly.setdefault(str(month), 0.0)
            quarterly: dict[str, float] = defaultdict(float)
            for value, exit_ns in zip(net_usd, exit_times):
                quarter = pd.Timestamp(exit_ns, tz="UTC").tz_convert(None).to_period("Q")
                quarterly[str(quarter)] += float(value)
            if selected_times:
                quarter_start = min(selected_times).tz_convert(None).to_period("Q")
                quarter_end = max(selected_times).tz_convert(None).to_period("Q")
                for quarter in pd.period_range(quarter_start, quarter_end, freq="Q"):
                    quarterly.setdefault(str(quarter), 0.0)
            monthly_rows = []
            equity = 0.0
            equity_peak = 0.0
            for month, month_pnl in sorted(monthly.items()):
                equity += month_pnl
                equity_peak = max(equity_peak, equity)
                monthly_rows.append({
                    "month": month,
                    "net_profit_usd": month_pnl,
                    "cumulative_equity_usd": equity,
                    "drawdown_usd": equity_peak - equity,
                })
            quarterly_rows = []
            quarter_equity = 0.0
            quarter_peak = 0.0
            for quarter, quarter_pnl in sorted(quarterly.items()):
                quarter_equity += quarter_pnl
                quarter_peak = max(quarter_peak, quarter_equity)
                quarterly_rows.append({
                    "quarter": quarter,
                    "net_profit_usd": quarter_pnl,
                    "cumulative_equity_usd": quarter_equity,
                    "drawdown_usd": quarter_peak - quarter_equity,
                })

            def split_summary(mask: np.ndarray) -> dict:
                positions = [
                    offset for offset, (index, _) in enumerate(filled)
                    if mask[index]
                ]
                values = net_chain_r[positions]
                split_gains = float(values[values > 0].sum())
                split_losses = float(-values[values < 0].sum())
                split_max_dd_r, split_losing_streak = _drawdown_stats(values)
                return {
                    "trades": len(positions),
                    "net_profit_usd": float(values.sum() * risk_usd),
                    "expectancy_r": float(values.mean()) if len(values) else None,
                    "expectancy_usd": float(values.mean() * risk_usd) if len(values) else None,
                    "win_rate": float((values > 0).mean()) if len(values) else None,
                    "profit_factor": split_gains / split_losses if split_losses else None,
                    "max_drawdown_r": split_max_dd_r,
                    "max_drawdown_usd": split_max_dd_r * risk_usd,
                    "maximum_losing_streak": split_losing_streak,
                }

            capital_analysis = []
            for starting_capital in capital_levels:
                balance = starting_capital
                fixed_executed = 0
                fixed_equity = [balance]
                for result_r in net_chain_r:
                    if balance < risk_usd:
                        break
                    balance += float(result_r) * risk_usd
                    fixed_executed += 1
                    fixed_equity.append(balance)
                fixed_dd = _equity_drawdown(fixed_equity)

                fractional_results = []
                for fraction in (0.01, 0.02):
                    fraction_balance = starting_capital
                    fraction_equity = [fraction_balance]
                    fraction_executed = 0
                    for result_r in net_chain_r:
                        if fraction_balance <= 0:
                            break
                        fraction_balance *= max(0.0, 1.0 + float(result_r) * fraction)
                        fraction_executed += 1
                        fraction_equity.append(fraction_balance)
                    fractional_results.append({
                        "risk_fraction_per_leg": fraction,
                        "trades_executed": fraction_executed,
                        "trades_not_executed": len(net_chain_r) - fraction_executed,
                        "ending_equity_usd": fraction_balance,
                        "net_profit_usd": fraction_balance - starting_capital,
                        "return_pct": (fraction_balance / starting_capital - 1.0) * 100.0,
                        "max_drawdown_usd": _equity_drawdown(fraction_equity),
                    })
                capital_analysis.append({
                    "starting_capital_usd": starting_capital,
                    "fixed_dollar": {
                        "risk_per_leg_usd": risk_usd,
                        "trades_executed": fixed_executed,
                        "trades_not_executed": len(net_chain_r) - fixed_executed,
                        "ending_equity_usd": balance,
                        "net_profit_usd": balance - starting_capital,
                        "return_pct": (balance / starting_capital - 1.0) * 100.0,
                        "max_drawdown_usd": fixed_dd,
                        "historical_risk_buffer_capital_usd": (
                            max((abs(float(value) * risk_usd) for value in net_chain_r if value < 0), default=0.0)
                            + max_dd_r * risk_usd + risk_usd
                        ),
                    },
                    "fixed_fractional": fractional_results,
                })

            leg_results = np.asarray([
                float(leg["r"]) - cost_r_per_leg
                for _, chain in filled for leg in chain["legs"]
            ], dtype=float)
            leg_usd = leg_results * risk_usd
            scenario_result["risk_levels"][str(int(risk_usd))] = {
                "trades": len(filled),
                "winning_trades": net_wins,
                "losing_trades": net_losses,
                "breakeven_trades": net_breakeven,
                "win_rate": net_wins / len(filled) if filled else None,
                "gross_profit_usd": gross_profit,
                "gross_losses_usd": gross_losses,
                "net_profit_usd": net_profit,
                "modeled_costs_usd": float(total_legs * cost_r_per_leg * risk_usd),
                "average_profit_per_trade_usd": net_profit / len(filled) if filled else None,
                "expectancy_r": float(net_chain_r.mean()) if len(net_chain_r) else None,
                "expectancy_usd": float(net_chain_r.mean() * risk_usd) if len(net_chain_r) else None,
                "profit_factor": profit_factor,
                "max_drawdown_r": max_dd_r,
                "max_drawdown_usd": max_dd_r * risk_usd,
                "maximum_losing_streak": losing_streak,
                "largest_winning_trade_usd": float(net_usd.max()) if len(net_usd) else None,
                "largest_losing_trade_usd": float(net_usd.min()) if len(net_usd) else None,
                "average_holding_minutes": (
                    float(np.mean([
                        (chain_exit_time_ns(index, chain) - min(int(leg["entry_time_ns"]) for leg in chain["legs"]))
                        / 60_000_000_000
                        for index, chain in filled
                    ])) if filled else None
                ),
                "average_monthly_net_profit_usd": (
                    float(np.mean(list(monthly.values()))) if monthly else None
                ),
                "monthly_performance": monthly_rows,
                "quarterly_performance": quarterly_rows,
                "development": split_summary(development_mask),
                "out_of_sample": split_summary(out_of_sample_mask),
                "capital_analysis": capital_analysis,
                "individual_legs": {
                    "trade_legs": len(leg_results),
                    "winning_legs": int((leg_usd > 0).sum()),
                    "losing_legs": int((leg_usd < 0).sum()),
                    "breakeven_legs": int((leg_usd == 0).sum()),
                    "net_profit_usd": float(leg_usd.sum()),
                },
            }
        scenario_result["cost_per_leg_r"] = cost_r_per_leg
        output["cost_scenarios"][cost["key"]] = scenario_result
    return output


def _equity_drawdown(equity: list[float]) -> float:
    if not equity:
        return 0.0
    values = np.asarray(equity, dtype=float)
    peaks = np.maximum.accumulate(values)
    return float(np.max(peaks - values))


def _group_metrics(
    events: list[dict],
    chains: list[dict],
    indices: np.ndarray,
    event_week_indices: np.ndarray,
    week_count: int,
    quarter_labels: np.ndarray,
    development_mask: np.ndarray,
    out_of_sample_mask: np.ndarray,
) -> tuple[dict, np.ndarray, np.ndarray]:
    selected = [chains[int(index)] for index in indices]
    filled = [(int(index), chains[int(index)]) for index in indices
              if chains[int(index)]["primary_filled"]]
    values = np.asarray([float(chain["chain_r"]) for _, chain in filled], dtype=float)
    if len(values):
        order = np.argsort([
            int(chain.get("chain_exit_time_ns", events[index]["signal_time_ns"]))
            for index, chain in filled
        ])
        values = values[order]
        sorted_filled = [filled[index][1] for index in order]
        max_drawdown, losing_streak = _drawdown_stats(values)
        gross_win = float(values[values > 0].sum())
        gross_loss = float(-values[values < 0].sum())
        pf = gross_win / gross_loss if gross_loss > 0 else None
        losses = np.maximum(0.0, -values)
        avg_r = float(values.mean())
        median_r = float(np.median(values))
        win_rate = float((values > 0).mean())
        worst = float(values.min())
        loss_p95 = float(np.quantile(losses, 0.95))
        loss_p99 = float(np.quantile(losses, 0.99))
        total_trade_legs = int(sum(int(chain["trade_count"]) for chain in sorted_filled))
        mae_values = [float(chain["max_adverse_excursion_r"]) for chain in sorted_filled]
        drawdown_minutes = [float(chain["time_in_drawdown_minutes"]) for chain in sorted_filled]
        holding_minutes = [
            (int(chain["chain_exit_time_ns"]) - min(int(leg["entry_time_ns"]) for leg in chain["legs"]))
            / 60_000_000_000
            for chain in sorted_filled
        ]
        ambiguous = int(sum(int(chain["ambiguous_stop_first_bars"]) for chain in sorted_filled))
    else:
        max_drawdown = 0.0
        losing_streak = 0
        pf = None
        avg_r = median_r = win_rate = worst = loss_p95 = loss_p99 = None
        total_trade_legs = ambiguous = 0
        mae_values = drawdown_minutes = holding_minutes = []

    all_signal_returns = np.asarray([float(chain["chain_r"]) for chain in selected], dtype=float)
    event_n = len(indices)
    attempted = sum(bool(chains[int(index)].get("primary_attempted")) for index in indices)
    weighted_sum = np.zeros(week_count, dtype=float)
    weighted_count = np.zeros(week_count, dtype=float)
    if len(filled):
        filled_indices = np.asarray([index for index, _ in filled], dtype=int)
        weekly = event_week_indices[filled_indices]
        weighted_sum = np.bincount(
            weekly, weights=np.asarray([float(chain["chain_r"]) for _, chain in filled]),
            minlength=week_count,
        ).astype(float)
        weighted_count = np.bincount(weekly, minlength=week_count).astype(float)

    def split_summary(mask: np.ndarray) -> dict:
        rows = [chains[int(index)] for index in indices if mask[int(index)] and chains[int(index)]["primary_filled"]]
        rs = np.asarray([row["chain_r"] for row in rows], dtype=float)
        return {
            "event_count": int(sum(bool(mask[int(index)]) for index in indices)),
            "trade_chains": len(rs),
            "expectancy_r": float(rs.mean()) if len(rs) else None,
            "median_r": float(np.median(rs)) if len(rs) else None,
            "win_rate": float((rs > 0).mean()) if len(rs) else None,
        }

    quarters = []
    for quarter in sorted(set(quarter_labels[indices])):
        quarter_mask = quarter_labels == quarter
        rows = [chains[int(index)] for index in indices
                if quarter_mask[int(index)] and chains[int(index)]["primary_filled"]]
        rs = np.asarray([row["chain_r"] for row in rows], dtype=float)
        def quarter_split(mask: np.ndarray) -> dict:
            split_rows = [
                chains[int(index)] for index in indices
                if quarter_mask[int(index)] and mask[int(index)]
                and chains[int(index)]["primary_filled"]
            ]
            split_returns = np.asarray([row["chain_r"] for row in split_rows], dtype=float)
            expectancy = float(split_returns.mean()) if len(split_returns) else None
            return {
                "event_count": int(sum(
                    quarter_mask[int(index)] and mask[int(index)] for index in indices
                )),
                "trade_chains": len(split_returns),
                "expectancy_r": expectancy,
                "profitable": bool(expectancy is not None and expectancy > 0),
            }

        quarters.append({
            "quarter": str(quarter),
            "event_count": int(sum(quarter_mask[int(index)] for index in indices)),
            "trade_chains": len(rs),
            "expectancy_r": float(rs.mean()) if len(rs) else None,
            "win_rate": float((rs > 0).mean()) if len(rs) else None,
            "profitable": bool(rs.mean() > 0) if len(rs) else False,
            "development": quarter_split(development_mask),
            "out_of_sample": quarter_split(out_of_sample_mask),
        })

    total_r = float(all_signal_returns.sum()) if len(all_signal_returns) else 0.0
    metrics = {
        "event_opportunities": event_n,
        "primary_attempts": int(attempted),
        "filled_primary_trades": len(values),
        "fill_rate": float(len(values) / attempted) if attempted else None,
        "trade_count_in_chains": total_trade_legs,
        "winning_trades": int((values > 0).sum()),
        "losing_trades": int((values < 0).sum()),
        "break_even_trades": int((values == 0).sum()),
        "net_profit_r": float(values.sum()) if len(values) else 0.0,
        "gross_profit_r": gross_win if len(values) else 0.0,
        "gross_loss_r": gross_loss if len(values) else 0.0,
        "largest_winning_trade_r": float(values.max()) if len(values) else None,
        "win_rate": win_rate,
        "expectancy_r": avg_r,
        "median_r": median_r,
        "expectancy_per_event_r": total_r / event_n if event_n else None,
        "profit_factor": pf,
        "max_drawdown_r": max_drawdown,
        "longest_losing_streak": losing_streak,
        "worst_chain_loss_r": worst,
        "chain_loss_p95_r": loss_p95,
        "chain_loss_p99_r": loss_p99,
        "maximum_chain_mae_r": max(mae_values) if mae_values else None,
        "mean_chain_mae_r": float(np.mean(mae_values)) if mae_values else None,
        "mean_time_in_drawdown_minutes": float(np.mean(drawdown_minutes)) if drawdown_minutes else None,
        "average_holding_minutes": float(np.mean(holding_minutes)) if holding_minutes else None,
        "ambiguous_stop_first_bars": ambiguous,
        "weekly_block_bootstrap_95_ci_expectancy_r": None,
        "development": split_summary(development_mask),
        "out_of_sample": split_summary(out_of_sample_mask),
        "purged_events": int(sum(
            not development_mask[int(index)] and not out_of_sample_mask[int(index)]
            for index in indices
        )),
        "quarterly": quarters,
        "_weekly_sums": weighted_sum,
        "_weekly_counts": weighted_count,
    }
    return metrics, weighted_sum, weighted_count


def _bootstrap_weights(weeks: int, replicates: int, block_weeks: int, seed: int) -> np.ndarray:
    if weeks <= 0:
        return np.zeros((replicates, 0), dtype=float)
    rng = np.random.default_rng(seed)
    blocks = int(ceil(weeks / block_weeks))
    starts = rng.integers(0, weeks, size=(replicates, blocks))
    offsets = np.arange(block_weeks, dtype=int)
    sampled = ((starts[:, :, None] + offsets[None, None, :]) % weeks).reshape(replicates, -1)[:, :weeks]
    weights = np.zeros((replicates, weeks), dtype=float)
    rows = np.repeat(np.arange(replicates), weeks)
    np.add.at(weights, (rows, sampled.reshape(-1)), 1.0)
    return weights


def _apply_bootstrap(group_payloads: list[tuple[dict, np.ndarray, np.ndarray]],
                     weights: np.ndarray, chunk_size: int = 256) -> None:
    replicates = weights.shape[0]
    for start in range(0, len(group_payloads), chunk_size):
        chunk = group_payloads[start:start + chunk_size]
        sums = np.vstack([row[1] for row in chunk])
        counts = np.vstack([row[2] for row in chunk])
        sampled_sums = sums @ weights.T
        sampled_counts = counts @ weights.T
        means = np.divide(
            sampled_sums, sampled_counts,
            out=np.full_like(sampled_sums, np.nan),
            where=sampled_counts > 0,
        )
        for index, (metrics, _, _) in enumerate(chunk):
            valid = means[index][np.isfinite(means[index])]
            if len(valid) >= max(30, replicates // 10):
                metrics["weekly_block_bootstrap_95_ci_expectancy_r"] = [
                    float(np.quantile(valid, 0.025)),
                    float(np.quantile(valid, 0.975)),
                ]


def _comparison_bootstrap(
    comparisons: list[dict],
    weekly_groups: dict[str, tuple[np.ndarray, np.ndarray]],
    weights: np.ndarray,
) -> None:
    replicates = weights.shape[0]
    payload = []
    for comparison in comparisons:
        category = weekly_groups.get(comparison["category_group_id"])
        control = weekly_groups.get(comparison["control_group_id"])
        if category is None or control is None:
            comparison.update({"difference_ci_r": None, "bootstrap_p": None})
            continue
        payload.append((comparison, category, control))
    for start in range(0, len(payload), 128):
        chunk = payload[start:start + 128]
        cat_sums = np.vstack([row[1][0] for row in chunk])
        cat_counts = np.vstack([row[1][1] for row in chunk])
        ctl_sums = np.vstack([row[2][0] for row in chunk])
        ctl_counts = np.vstack([row[2][1] for row in chunk])
        cat_means = np.divide(
            cat_sums @ weights.T, cat_counts @ weights.T,
            out=np.full((len(chunk), replicates), np.nan),
            where=(cat_counts @ weights.T) > 0,
        )
        ctl_means = np.divide(
            ctl_sums @ weights.T, ctl_counts @ weights.T,
            out=np.full((len(chunk), replicates), np.nan),
            where=(ctl_counts @ weights.T) > 0,
        )
        for index, (comparison, _, _) in enumerate(chunk):
            difference = cat_means[index] - ctl_means[index]
            difference = difference[np.isfinite(difference)]
            if len(difference) < max(30, replicates // 10):
                comparison.update({"difference_ci_r": None, "bootstrap_p": None})
                continue
            negative = float((difference <= 0).mean())
            positive = float((difference >= 0).mean())
            comparison["difference_ci_r"] = [
                float(np.quantile(difference, 0.025)),
                float(np.quantile(difference, 0.975)),
            ]
            comparison["bootstrap_p"] = min(1.0, 2 * min(negative, positive))


def _holm_adjust(comparisons: list[dict]) -> None:
    valid = sorted(
        (row["bootstrap_p"], index)
        for index, row in enumerate(comparisons)
        if row.get("bootstrap_p") is not None
    )
    running = 0.0
    for rank, (p_value, index) in enumerate(valid):
        running = max(running, min(1.0, float(p_value) * (len(valid) - rank)))
        comparisons[index]["holm_adjusted_p"] = running
    for row in comparisons:
        row.setdefault("holm_adjusted_p", None)


def _quarter_label(timestamp: pd.Timestamp) -> str:
    return f"{timestamp.year}-Q{((timestamp.month - 1) // 3) + 1}"


def _default_config(config: dict | None) -> dict:
    defaults = {
        "family": "gold_liquidity_trading_v3",
        "name": "XAUUSD Liquidity Breakouts v3 — M15 gross fixed-risk and recovery",
        "history_bars": 400000,
        "level_categories": list(ALL_LEVEL_CATEGORIES),
        "pip_size_usd": PIP_USD,
        "point_usd": 0.01,
        "max_breakout_pips": 500,
        "stop_pips": 500,
        "target_pips": list(TARGETS_PIPS),
        "sweep_windows": [3, 5],
        "continuation_expiry_bars": 4,
        "max_hold_bars": 96,
        "recovery_distance_pips": 1000,
        "recovery_expiry_hours": 24,
        "recovery_targets_pips": list(RECOVERY_TARGETS_PIPS),
        "recovery_depths": [0, 1, 2, 3],
        "recovery_variants": ["A", "B"],
        "cooldown_minutes": 60,
        "equal_tolerance_pips": 5,
        "control_exclusion_pips": 5,
        "pyramid_enabled": False,
        "pyramid_start_pips": 500,
        "pyramid_interval_pips": 100,
        "bootstrap_replicates": 1000,
        "bootstrap_block_weeks": 4,
        "seed": 20261205,
        "development_fraction": 0.70,
        "purge_hours": 48,
        "preregistration_locked_at": None,
    }
    if config:
        defaults.update(config)
    return defaults


def _quarter_atr_cutpoints(m15: pd.DataFrame) -> list[dict]:
    atr = pd.Series(
        np.maximum.reduce([
            (m15["high"] - m15["low"]).to_numpy(dtype=float),
            np.abs(m15["high"].to_numpy(dtype=float) - m15["close"].shift().to_numpy(dtype=float)),
            np.abs(m15["low"].to_numpy(dtype=float) - m15["close"].shift().to_numpy(dtype=float)),
        ])
    ).rolling(14, min_periods=14).mean().to_numpy(dtype=float)
    quarters = np.asarray([
        int(ts.year) * 4 + ((int(ts.month) - 1) // 3)
        for ts in pd.to_datetime(m15["timestamp"], utc=True)
    ], dtype=int)
    output = []
    for quarter in np.unique(quarters):
        prior = atr[(quarters < quarter) & np.isfinite(atr)]
        stamp = pd.Timestamp(m15.loc[np.flatnonzero(quarters == quarter)[0], "timestamp"])
        if len(prior) < 30:
            output.append({
                "quarter": _quarter_label(stamp),
                "training_bars": int(len(prior)),
                "low_tercile_usd": None,
                "high_tercile_usd": None,
                "regime_available": False,
            })
        else:
            low, high = np.quantile(prior, [1 / 3, 2 / 3])
            output.append({
                "quarter": _quarter_label(stamp),
                "training_bars": int(len(prior)),
                "low_tercile_usd": float(low),
                "high_tercile_usd": float(high),
                "regime_available": True,
            })
    return output


def _chart_equity_curves(
    overall_rows: list[dict],
    scenario_returns: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
    events: list[dict],
    development_mask: np.ndarray,
) -> list[dict]:
    candidates = [
        row for row in overall_rows
        if row["development"]["trade_chains"] >= 30
        and row["development"]["expectancy_r"] is not None
    ]
    candidates.sort(
        key=lambda row: (
            float(row["development"]["expectancy_r"]),
            int(row["development"]["trade_chains"]),
        ),
        reverse=True,
    )
    chosen = []
    for row in candidates:
        if row["scenario_id"] not in {item["scenario_id"] for item in chosen}:
            chosen.append({
                "scenario_id": row["scenario_id"],
                "label": (
                    f"{row['mode']} · TP {row['target_pips']} · "
                    f"recovery {row['recovery_variant']} depth {row['recovery_depth']} · "
                    f"pyramid {'on' if row['pyramiding'] else 'off'}"
                ),
            })
        if len(chosen) == 3:
            break
    for mode in ("always_reversal", "always_continuation"):
        scenario_id = _scenario_id(mode, 1000, False, "none", None, 0)
        if scenario_id in scenario_returns and scenario_id not in {item["scenario_id"] for item in chosen}:
            chosen.append({"scenario_id": scenario_id, "label": f"{mode} baseline · TP 2R"})

    curves = []
    for selected in chosen:
        returns, filled, exit_times = scenario_returns[selected["scenario_id"]]
        indices = np.flatnonzero(filled)
        if not len(indices):
            continue
        indices = indices[np.argsort(exit_times[indices])]
        cum = np.cumsum(returns[indices])
        curve = [
            {"time": pd.Timestamp(exit_times[int(index)], tz="UTC").isoformat(),
             "equity_r": float(value)}
            for index, value in zip(indices, cum)
        ]
        curves.append({
            "scenario_id": selected["scenario_id"],
            "label": selected["label"],
            "development_selected": selected["scenario_id"] in {
                row["scenario_id"] for row in candidates[:3]
            },
            "points": curve,
        })
    return curves


def _holdout_candidate(development_ranked: list[dict]) -> dict | None:
    """Evaluate the development winner on holdout without ranking on holdout results."""
    return development_ranked[0] if development_ranked else None


def _assemble_results(
    *,
    settings: dict,
    events: list[dict],
    context: dict,
    counts: dict,
    by_level: list[dict],
    by_flag: list[dict],
    overall: list[dict],
    risk_table: list[dict],
    comparisons: list[dict],
    scenario_returns: dict[str, tuple[np.ndarray, np.ndarray]],
    development_mask: np.ndarray,
    out_of_sample_mask: np.ndarray,
    bootstrap: dict,
) -> dict:
    event_times = pd.to_datetime([event["signal_time"] for event in events], utc=True)
    quarters = sorted({_quarter_label(ts) for ts in event_times})
    best_development = sorted(
        (row for row in overall if row["development"]["trade_chains"] >= 30
         and row["development"]["expectancy_r"] is not None),
        key=lambda row: float(row["development"]["expectancy_r"]),
        reverse=True,
    )
    holdout_candidate = _holdout_candidate(best_development)
    best_out_of_sample = [holdout_candidate] if holdout_candidate else []
    if best_out_of_sample:
        best_out_of_sample[0]["profitable_quarters"] = sum(
            quarter["out_of_sample"]["profitable"]
            and quarter["out_of_sample"]["trade_chains"] > 0
            for quarter in best_out_of_sample[0]["quarterly"]
        )

    selected_flags = [
        row for row in by_flag
        if row["mode"] == "switch_3"
        and row["target_pips"] == 1000
        and row["recovery_depth"] == 0
        and not row["pyramiding"]
    ]
    sporadic_flag_setups = [
        {
            "flag": row["group_value"],
            "trade_chains": row["filled_primary_trades"],
            "profitable_quarters": [
                quarter["quarter"] for quarter in row["quarterly"]
                if quarter["profitable"] and quarter["trade_chains"] > 0
            ],
            "quarter_count": sum(
                quarter["profitable"] and quarter["trade_chains"] > 0
                for quarter in row["quarterly"]
            ),
            "expectancy_r": row["expectancy_r"],
            "quarterly": row["quarterly"],
        }
        for row in selected_flags
        if 1 <= sum(
            quarter["profitable"] and quarter["trade_chains"] > 0
            for quarter in row["quarterly"]
        ) <= 2
        and row["filled_primary_trades"] >= 20
    ]

    reference_scenario = _scenario_id("switch_3", 1000, False, "none", None, 0)
    reference_levels = [
        row for row in by_level
        if row["scenario_id"] == reference_scenario
    ]
    depth_scenarios = [
        row for row in risk_table
        if row["mode"] == "switch_3"
        and row["target_pips"] == 1000
        and not row["pyramiding"]
        and row["recovery_variant"] in {"none", "A", "B"}
        and row["recovery_target_pips"] in {None, 500}
    ]
    scenario_pairs: dict[tuple, dict[bool, dict]] = defaultdict(dict)
    for row in overall:
        pair_key = (
            row["mode"], row["target_pips"], row["recovery_variant"],
            row["recovery_target_pips"], row["recovery_depth"],
        )
        scenario_pairs[pair_key][bool(row["pyramiding"])] = row
    pyramid_comparisons = []
    for key, pair in scenario_pairs.items():
        if False not in pair or True not in pair:
            continue
        off, on = pair[False], pair[True]
        pyramid_comparisons.append({
            "mode": key[0],
            "target_pips": key[1],
            "recovery_variant": key[2],
            "recovery_target_pips": key[3],
            "recovery_depth": key[4],
            "trade_chains_off": off["filled_primary_trades"],
            "trade_chains_on": on["filled_primary_trades"],
            "expectancy_off_r": off["expectancy_r"],
            "expectancy_on_r": on["expectancy_r"],
            "expectancy_difference_on_minus_off_r": (
                float(on["expectancy_r"] - off["expectancy_r"])
                if on["expectancy_r"] is not None and off["expectancy_r"] is not None
                else None
            ),
            "worst_chain_loss_off_r": off["worst_chain_loss_r"],
            "worst_chain_loss_on_r": on["worst_chain_loss_r"],
            "max_drawdown_off_r": off["max_drawdown_r"],
            "max_drawdown_on_r": on["max_drawdown_r"],
        })
    pyramid_reference = next(
        (row for row in pyramid_comparisons
         if row["mode"] == "switch_3" and row["target_pips"] == 1000
         and row["recovery_variant"] == "none" and row["recovery_depth"] == 0),
        None,
    )
    curves = _chart_equity_curves(overall, scenario_returns, events, development_mask)
    top = best_development[0] if best_development else None
    top_oos = best_out_of_sample[0] if best_out_of_sample else None
    positive_validated = bool(
        top_oos
        and top_oos["out_of_sample"]["expectancy_r"] is not None
        and top_oos["out_of_sample"]["expectancy_r"] > 0
        and top_oos["out_of_sample"]["trade_chains"] >= 30
        and top_oos["profitable_quarters"] >= 1
    )
    if positive_validated:
        verdict = "inconclusive"
        verdict_reason = (
            "The development-selected setup is positive in the chronological holdout, "
            "but one year of bid-only bars with costs ignored cannot establish tradability."
        )
    else:
        verdict = "not tradable"
        verdict_reason = (
            "No setup met the pre-registered minimum gross out-of-sample evidence rule; "
            "no result can be called tradable with spread, slippage, and commission omitted."
        )
    return {
        "meta": {
            "family": "gold_liquidity_trading_v3",
            "family_label": "XAUUSD Liquidity Breakouts v3 — M15 fixed-risk, recovery and trend",
            "engine_version": "gold-liquidity-trading-v3-1",
            "status": "done",
            "experiment_name": settings["name"],
            "preregistration_locked_at": settings["preregistration_locked_at"],
            "gross_only": True,
            "costs": {"spread": "ignored", "slippage": "ignored", "commission": "ignored"},
            "data": {
                "source": "completed XAUUSD M1 bid OHLC from persistent MT5 local cache",
                "m1_bars": int(len(context["m1"])),
                "m5_bars": int(len(context["m5"])),
                "m15_bars": int(len(context["m15"])),
                "first_ts": context["m1"]["timestamp"].iloc[0].isoformat(),
                "last_ts": context["m1"]["timestamp"].iloc[-1].isoformat(),
                "calendar_days": round(
                    (context["m1"]["timestamp"].iloc[-1] - context["m1"]["timestamp"].iloc[0]).total_seconds() / 86400,
                    2,
                ),
            },
        },
        "config": settings,
        "dataset": {"symbol": "XAUUSD", "timeframe": "M1 bid OHLC"},
        "preregistration": {
            "status": "locked before simulation",
            "locked_at": settings["preregistration_locked_at"],
            "pip_usd": float(settings["pip_size_usd"]),
            "breakout_max_pips": int(settings["max_breakout_pips"]),
            "stop_pips": int(settings["stop_pips"]),
            "primary_targets_pips": [int(value) for value in settings["target_pips"]],
            "max_hold_m15_bars": int(settings["max_hold_bars"]),
            "mode_1_sweep_windows_m15": [3, 5],
            "mode_1_continuation_stop_expiry_m15_bars": int(settings["continuation_expiry_bars"]),
            "recovery_variants": {
                "A": "Same direction as original trade; limit 1,000 pips beyond each stop.",
                "B": "Opposite direction; limit 1,000 pips back toward original entry from each stop.",
            },
            "recovery_targets_pips": [int(value) for value in settings["recovery_targets_pips"]],
            "recovery_depths": [0, 1, 2, 3],
            "recovery_order_expiry_hours": int(settings["recovery_expiry_hours"]),
            "trend_entry_variants": ["breakout close", "broken-level pullback limit (expires after 4 M15 bars)"],
            "cooldown_minutes_same_direction": int(settings["cooldown_minutes"]),
            "pyramiding": {
                "compared_on_and_off": bool(settings["pyramid_enabled"]),
                "first_add_after_pips": int(settings["pyramid_start_pips"]),
                "additional_add_every_pips": int(settings["pyramid_interval_pips"]),
                "equal_size_adds": True,
                "each_add_has_own_stop_target_and_24h_max_hold": True,
                "recovery_triggered_only_by_primary_stop": True,
            },
            "atr_cutpoints": _quarter_atr_cutpoints(context["m15"]),
            "validation": {
                "walk_forward": "calendar-quarter evaluation; ATR terciles for a quarter use only bars from earlier quarters; strategy thresholds remain fixed",
                "secondary": "chronological 70/30 split by completed M15 bar index with 48-hour purge on both sides of the boundary",
                "oos_tuning": "none",
            },
        },
        "counts": {
            **counts,
            "deduplicated_event_count": len(events),
            "signal_rows": len(events),
            "trade_scenario_count": len(overall),
            "trade_leg_rows": None,
            "calendar_quarters": quarters,
        },
        "summary": {
            "event_count_before_dedup": counts["all_qualifying_level_events_before_dedup"],
            "event_count_after_dedup": len(events),
            "cooldown_suppressed": counts["cooldown_suppressed_events"],
            "all_scenarios_count": len(overall),
            "out_of_sample_selection": "development-ranked winner; no ranking or tuning on holdout outcomes",
            "best_development_scenario": (
                {"scenario_id": top["scenario_id"], "expectancy_r": top["development"]["expectancy_r"],
                 "trade_chains": top["development"]["trade_chains"]}
                if top else None
            ),
            "best_out_of_sample_scenario": (
                {"scenario_id": top_oos["scenario_id"],
                 "expectancy_r": top_oos["out_of_sample"]["expectancy_r"],
                 "trade_chains": top_oos["out_of_sample"]["trade_chains"],
                 "profitable_quarters": top_oos["profitable_quarters"]}
                if top_oos else None
            ),
            "verdict": verdict,
            "verdict_reason": verdict_reason,
            "flag_setups_profitable_in_only_1_or_2_quarters": sporadic_flag_setups,
        },
        "by_level_type": by_level,
        "by_flag": by_flag,
        "overall_scenarios": overall,
        "expectancy_comparisons_vs_control": comparisons,
        "risk_table": risk_table,
        "walk_forward": {
            "quarters": quarters,
            "atr_cutpoints": _quarter_atr_cutpoints(context["m15"]),
        },
        "chronological_70_30": {
            "development_events": int(development_mask.sum()),
            "purged_events": int((~development_mask & ~out_of_sample_mask).sum()),
            "out_of_sample_events": int(out_of_sample_mask.sum()),
        },
        "comparative_tables": {
            "reference_expectancy_by_level_type": reference_levels,
            "recovery_depth_reference_mode": depth_scenarios,
            "pyramiding_comparison": pyramid_comparisons,
            "profitable_in_only_1_or_2_quarters": sporadic_flag_setups,
        },
        "pyramiding_reference": pyramid_reference,
        "charts": {
            "equity_curves": curves,
            "expectancy_by_level_type_reference": [
                {"level_type": row["group_value"], "label": LEVEL_LABELS[row["group_value"]],
                 "expectancy_r": row["expectancy_r"],
                 "ci": row["weekly_block_bootstrap_95_ci_expectancy_r"],
                 "development_expectancy_r": row["development"]["expectancy_r"],
                 "out_of_sample_expectancy_r": row["out_of_sample"]["expectancy_r"]}
                for row in reference_levels
            ],
            "recovery_depth_reference": [
                {"scenario_id": row["scenario_id"], "label": f"{row['recovery_variant']} depth {row['recovery_depth']}",
                 "expectancy_r": row["expectancy_r"],
                 "worst_chain_loss_r": row["worst_chain_loss_r"],
                 "max_drawdown_r": row["max_drawdown_r"]}
                for row in depth_scenarios
            ],
            "pyramiding_reference": pyramid_reference,
            "trend_entry_comparison": [
                {
                    "mode": row["mode"],
                    "pyramiding": row["pyramiding"],
                    "expectancy_r": row["expectancy_r"],
                    "ci": row["weekly_block_bootstrap_95_ci_expectancy_r"],
                    "trade_chains": row["filled_primary_trades"],
                }
                for row in overall
                if row["target_pips"] == 1000
                and row["recovery_depth"] == 0
                and row["mode"] in {"trend_breakout", "trend_pullback"}
            ],
        },
        "statistics": {
            **bootstrap,
            "comparisons_holm_family_size": sum(row["bootstrap_p"] is not None for row in comparisons),
            "unit_r_usd": int(settings["stop_pips"]) * float(settings["pip_size_usd"]),
            "definitions": {
                "expectancy_r": "Arithmetic mean of chain total R among filled primary trade chains; per-event R separately includes unfilled opportunities as zero.",
                "profit_factor": "Sum of positive chain R divided by the absolute sum of negative chain R.",
                "max_drawdown_r": "Largest peak-to-trough decline in chronological cumulative chain R.",
                "weekly_bootstrap_ci": "A 95% interval from resampling contiguous four-calendar-week blocks.",
                "holm_adjustment": "A step-down correction that limits false positives across the full family of control comparisons.",
            },
        },
        "definitions": {
            "signal_time": "Completed M15 breakout bar end; orders become eligible on the next M1 bar.",
            "entry_barrier_order": "If stop and target both touch in one M1 bar, stop is recorded first; for intrabar entries, a same-bar target is not credited because OHLC cannot establish it occurred after the fill.",
            "bid_only": "All OHLC and fills use cached M1 bid bars; no ask-side replay.",
            "level_grouping": (
                "One primary category per deduplicated bar uses month > week > day > "
                "Asia > London > New York > equal > swing > control; composite scopes "
                "include each accepted event once."
            ),
            "flags": "Sweep-close flags are tested at 3 and 5 bars; structure-shift is a post-breakout M5 close through the last pre-event 2/2 confirmed counter-swing; wick ratio is directional rejection wick divided by M15 range.",
            "atr_regime": "Low/mid/high terciles of M15 ATR(14), with each quarter's cut points estimated only from earlier calendar quarters.",
            "session_windows": {
                category: {
                    "timezone": window["timezone"],
                    "start_local": window["start"].strftime("%H:%M"),
                    "end_local": window["end"].strftime("%H:%M"),
                    "dst": "IANA timezone rules",
                }
                for category, window in SESSION_WINDOWS.items()
            },
            "session_level_quality": (
                "Levels require M1 coverage from within five minutes of both session "
                "boundaries and at least 80% of expected one-minute bars."
            ),
            "session_feature": (
                "The session flag uses the same local windows and joins simultaneously "
                "active windows with '+'."
            ),
            "pyramiding": "Equal-size add-on legs begin at +500 pips favorable excursion, then each +100 pips while the primary remains open; each add has its own 500-pip stop, scenario target and 24-hour maximum hold, and does not trigger recovery.",
            "recovery": "Recovery depth counts filled recovery trades; unfilled limit orders expire after 24 hours and are included in simultaneous-order counts while pending.",
            "cooldown": "After an accepted signal, further deduplicated signals in the same direction inside 60 minutes are retained but not traded.",
        },
        "limitations": [
            "The primary R backtest is gross. Dollar scenarios model recorded spread and assumed slippage only; unavailable commission and financing are excluded, so modeled net results are not complete net profitability.",
            "Data is bid-only M1 OHLC, not tick replay; intrabar ordering is unresolved, so stop-first is applied when stop and target both touch in one M1 bar.",
            "The trade entry at M15 close uses the next available M1 bar; a four-bar stop-entry/pullback expiry is fixed by preregistration.",
            "For intrabar fills, a stop remains active on the fill bar but a same-bar favorable target is not credited; this avoids assuming target order before an intrabar fill.",
            "Pyramiding add-ons are equal-size independent 1R legs; each has its own stop, target, and 24-hour hold, and can outlive the primary leg.",
            "Recovery orders can create severe tail loss and overlapping orders; historical maxima do not bound future exposure.",
            "Signal groups overlap by their retained level-type flags; primary level tables use the specified priority for mutually exclusive counts.",
            "Structure-shift is a post-breakout descriptive flag; grouping on it is not proof of a signal available at the original breakout time.",
            "The final 30% is chronological holdout with a 48-hour purge; walk-forward quarter results still reuse the one historical dataset and are not independent future validation.",
        ],
        "verdict": {"outcome": verdict, "rationale": verdict_reason},
    }


def _fmt(value, digits: int = 3) -> str:
    if value is None:
        return "—"
    return f"{float(value):.{digits}f}"


def _fmt_ci(interval) -> str:
    if not interval or len(interval) != 2:
        return "—"
    return f"[{_fmt(interval[0])}, {_fmt(interval[1])}]"


def build_report(results: dict) -> str:
    summary = results["summary"]
    best_dev = summary["best_development_scenario"]
    best_oos = summary["best_out_of_sample_scenario"]
    risk = results["risk_table"]
    selected_flags = [
        row for row in results["by_flag"]
        if row["mode"] == "switch_3"
        and row["target_pips"] == 1000
        and row["recovery_depth"] == 0
        and not row["pyramiding"]
    ]
    depth_scenarios = results["comparative_tables"]["recovery_depth_reference_mode"]
    worst = min((row["worst_chain_loss_r"] for row in risk if row["worst_chain_loss_r"] is not None), default=None)
    qcount = len(results["walk_forward"]["quarters"])
    lines = [
        "# XAUUSD Liquidity-Level Breakout Strategy Study v3",
        "",
        "> **Historical simulation only. USD cost scenarios model recorded spread and assumed slippage; commission and swap are unavailable and excluded.**",
        "",
        "## Statistical terms (plain-language definitions)",
        "",
        "- **R** is one unit of risk, fixed here at the $50 value of the 500-pip stop.",
        "- **Expectancy** is the average total R earned or lost per filled trade chain; per-event expectancy separately counts an unfilled opportunity as zero.",
        "- **Median** is the middle chain result after sorting the observed chain outcomes.",
        "- **Win rate** is the share of filled chains whose total R is above zero; it does not measure net profitability.",
        "- **Profit factor** is total positive chain R divided by the absolute total negative chain R.",
        "- **Confidence interval (CI)** is a range of estimates reflecting sampling uncertainty, not a guarantee that future results lie inside it.",
        "- **Weekly block-bootstrap CI** estimates expectancy uncertainty by resampling consecutive four-calendar-week blocks to preserve some time clustering.",
        "- **p-value** measures how unusual an observed comparison would be under a no-difference assumption; it does not measure economic importance.",
        "- **Holm-adjusted p-value** is a step-down multiple-testing correction across all level-versus-control expectancy comparisons.",
        "- **Maximum drawdown** is the largest peak-to-trough decline in cumulative chain R, ordered by when each chain's final leg exits; open positions are not marked to market.",
        "- **95th/99th percentile chain loss** is the loss threshold at or below which 95%/99% of observed chain-loss magnitudes fall.",
        "- **Maximum adverse excursion (MAE)** is the largest temporary move against a trade, expressed in R.",
        "- **Out-of-sample (OOS)** means a later chronological segment held out from development; it is not a new independent market sample.",
        "- **Walk-forward** means evaluating later calendar quarters using only prior-quarter information for time-varying ATR cut points.",
        "",
        "## Plain-English summary",
        "",
        f"- Verdict: **{results['verdict']['outcome']}** — {results['verdict']['rationale']}",
        f"- {results['counts']['all_qualifying_level_events_before_dedup']:,} qualifying level breaks were reduced to {results['counts']['deduplicated_event_count']:,} deduplicated M15 signal bars.",
        f"- {results['counts']['cooldown_suppressed_events']:,} signal bars were retained but suppressed by the 60-minute same-direction cooldown.",
        f"- Best development-selected setup: `{best_dev['scenario_id'] if best_dev else 'none'}`; development expectancy {_fmt(best_dev['expectancy_r'] if best_dev else None)} R.",
        f"- Development-selected setup evaluated on the chronological holdout: `{best_oos['scenario_id'] if best_oos else 'none'}`; holdout expectancy {_fmt(best_oos['expectancy_r'] if best_oos else None)} R, positive in {best_oos['profitable_quarters'] if best_oos else 0} OOS quarter(s).",
        f"- Calendar-quarter walk-forward covers {qcount} observed quarters; every quarter's ATR terciles use prior-quarter data only.",
        f"- Worst chain observed across scenarios: {_fmt(worst)} R; recovery and pyramid variants can materially increase tail exposure.",
        "- Core R statistics use gross bid-bar outcomes. Modeled USD results deduct only the specified spread/slippage assumptions and are not complete net results or verified live performance.",
        "",
        "## Preregistration (locked before simulation)",
        "",
        f"- Locked at: {results['preregistration']['locked_at'] or 'timestamp recorded in run config'}; pip = ${results['preregistration']['pip_usd']:.2f}; 500-pip stop = ${results['preregistration']['stop_pips'] * results['preregistration']['pip_usd']:.2f}.",
        "- Every qualifying M15 breakout is tagged; no event is pre-filtered by trend or confirmation flag.",
        "- One event per breakout bar; month > week > day > equal highs/lows > confirmed swing > M15 control. Direction conflict uses the priority level's direction.",
        "- Modes: always-reversal, always-continuation, 3/5-bar reversal/continuation switch, H1-trend breakout-close and H1-trend broken-level pullback.",
        "- Targets 500/1,000/1,500 pips; primary stop 500 pips; 96-M15-bar maximum hold; continuation and pullback orders expire after 4 bars.",
        "- Recovery A/B, 1R/2R recovery targets, depth 0/1/2/3. Recovery triggers only from the primary stop-out.",
        f"- Pyramiding on/off: first equal-size add at +{results['preregistration']['pyramiding']['first_add_after_pips']} pips, then every +{results['preregistration']['pyramiding']['additional_add_every_pips']} pips while the primary is open.",
        "- The top development-expectancy setup is evaluated once on the final 30%; scenarios are not ranked or selected using holdout outcomes. No additional exploratory variants were run.",
        "",
        "## Dataset and method",
        "",
        f"- {results['meta']['data']['m1_bars']:,} M1 bid bars, {results['meta']['data']['m5_bars']:,} M5 bars, {results['meta']['data']['m15_bars']:,} M15 bars; {results['meta']['data']['calendar_days']:.1f} calendar days from {results['meta']['data']['first_ts']} to {results['meta']['data']['last_ts']}.",
        "- M5 and M15 candles aggregate available M1 bars; only bars with at least 4/5 M1 rows (M5) or 12/15 (M15) and a completed end time are retained.",
        "- Previous day/week/month highs/lows, 5/5 confirmed M15 swings, equal 5-pip swing clusters and previous completed M15 high/low controls are causal; each level contributes only its first qualifying breakout.",
        "- H1 trend uses completed H1 close vs EMA(20) with a 0.1% dead-band. M15 trend uses the sign of the completed 50-EMA slope. H1/M15 disagreement or flat states are mixed.",
        "- Trend pullback orders use the broken level and expire after 4 M15 bars. Reversal entries use the first confirming M15 close inside the level; continuation stop entries track the post-breakout extreme and expire after 4 bars.",
        "- Pyramiding add-ons are independent equal-size legs, each with a 500-pip stop, the scenario target and a 24-hour maximum hold; add-ons do not start recovery orders.",
        "",
        "## Expectancy by level type, mode and recovery",
        "",
        "The complete machine-readable table covers all targets, modes, recovery depths/variants and pyramiding settings. The following table shows all modes at the 2R target with pyramiding off, comparing no recovery with A/B recovery at depths 1–3 using the main 1R recovery target:",
        "",
        "| Level type | Mode | Recovery | Chains | Expectancy R | 95% weekly-block CI | Worst chain R |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for mode in MODE_SPECS:
        for level_type in LEVEL_PRIORITY:
            for variant, depth in (("none", 0), ("A", 1), ("A", 2), ("A", 3), ("B", 1), ("B", 2), ("B", 3)):
                rec_target = None if variant == "none" else 500
                scenario_id = _scenario_id(mode["key"], 1000, False, variant, rec_target, depth)
                row = next((candidate for candidate in results["by_level_type"]
                            if candidate["scenario_id"] == scenario_id
                            and candidate["group_value"] == level_type), None)
                if row is None:
                    continue
                lines.append(
                    f"| {LEVEL_LABELS[level_type]} | {mode['key']} | {variant} d{depth} | "
                    f"{row['filled_primary_trades']} | {_fmt(row['expectancy_r'])} | "
                    f"{_fmt_ci(row['weekly_block_bootstrap_95_ci_expectancy_r'])} | "
                    f"{_fmt(row['worst_chain_loss_r'])} |"
                )
    lines.extend([
        "",
        "Expectancy differences against M15 control, weekly-block confidence intervals and Holm-adjusted p-values are in `expectancy_comparisons_vs_control` in results.json. Full comparisons include all tested target and pyramid settings.",
        "",
        "## Flag analysis and quarter stability",
        "",
        "The reference below is switch-3, 2R target, no recovery and no pyramiding. The structured `by_flag` table contains every flag across every mode/target/recovery/pyramid scenario.",
        "",
        "| Flag/value | Filled chains | Expectancy R | 95% weekly-block CI | Profitable quarters |",
        "|---|---:|---:|---:|---:|",
    ])
    for row in selected_flags:
        profitable = [q["quarter"] for q in row["quarterly"] if q["profitable"] and q["trade_chains"] > 0]
        lines.append(
            f"| {row['group_value']} | {row['filled_primary_trades']} | {_fmt(row['expectancy_r'])} | "
            f"{_fmt_ci(row['weekly_block_bootstrap_95_ci_expectancy_r'])} | {', '.join(profitable) or 'none'} |"
        )
    lines.extend([
        "",
        "Flag setups profitable in only one or two quarters with at least 20 chains (quarterly chain expectancy shown):",
        "",
    ])
    if summary["flag_setups_profitable_in_only_1_or_2_quarters"]:
        lines.extend([
            "| Flag/value | Filled chains | Expectancy R | Profitable quarters | Quarter-by-quarter expectancy (R; chains) |",
            "|---|---:|---:|---|---|",
        ])
        for row in summary["flag_setups_profitable_in_only_1_or_2_quarters"][:20]:
            quarter_details = "; ".join(
                f"{quarter['quarter']}: {_fmt(quarter['expectancy_r'])} ({quarter['trade_chains']})"
                for quarter in row["quarterly"]
            )
            lines.append(
                f"| {row['flag']} | {row['trade_chains']} | {_fmt(row['expectancy_r'])} | "
                f"{', '.join(row['profitable_quarters'])} | {quarter_details} |"
            )
    else:
        lines.append("- None met the reporting threshold in the reference setup.")

    lines.extend([
        "",
        "## Risk by recovery depth",
        "",
        "| Scenario | Chains | Expectancy R | Worst chain R | 95th pct loss R | 99th pct loss R | Max DD R | Max concurrent recovery orders |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for row in sorted(depth_scenarios, key=lambda value: (
        value["recovery_variant"], value["recovery_depth"], value["recovery_target_pips"] or 0,
    )):
        lines.append(
            f"| {row['mode']} / TP {row['target_pips']} / {row['recovery_variant']} "
            f"d{row['recovery_depth']} / RT {row['recovery_target_pips'] or '—'} | "
            f"{row['trade_chains']} | {_fmt(row['expectancy_r'])} | {_fmt(row['worst_chain_loss_r'])} | "
            f"{_fmt(row['chain_loss_p95_r'])} | {_fmt(row['chain_loss_p99_r'])} | "
            f"{_fmt(row['max_drawdown_r'])} | {row['maximum_concurrent_recovery_orders']} |"
        )
    lines.extend([
        "",
        "## Pyramiding on/off comparison",
        "",
        "Every add is an equal-size independent 1R leg, first triggered at +500 pips and then every +100 pips while the primary remains open. This comparison shows the no-recovery 2R scenario by mode; the complete paired grid is in `comparative_tables.pyramiding_comparison`.",
        "",
        "| Mode | Chains off/on | Expectancy off/on (R) | Change (R) | Worst chain loss off/on (R) | Max drawdown off/on (R) |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for row in results["comparative_tables"]["pyramiding_comparison"]:
        if row["target_pips"] != 1000 or row["recovery_variant"] != "none" or row["recovery_depth"] != 0:
            continue
        lines.append(
            f"| {row['mode']} | {row['trade_chains_off']} / {row['trade_chains_on']} | "
            f"{_fmt(row['expectancy_off_r'])} / {_fmt(row['expectancy_on_r'])} | "
            f"{_fmt(row['expectancy_difference_on_minus_off_r'])} | "
            f"{_fmt(row['worst_chain_loss_off_r'])} / {_fmt(row['worst_chain_loss_on_r'])} | "
            f"{_fmt(row['max_drawdown_off_r'])} / {_fmt(row['max_drawdown_on_r'])} |"
        )
    lines.extend([
        "",
        "## Walk-forward and chronological 70/30 validation",
        "",
        "The quarterly tables in `by_level_type` and `by_flag` report each calendar quarter separately. ATR tercile boundaries are fitted only on bars from earlier quarters; all stop, target, recovery, cooldown and entry thresholds remain fixed. The 70/30 split is chronological and removes events within 48 hours of its boundary.",
        "",
        "| Quarter | Event count |",
        "|---|---:|",
    ])
    control_reference = next(
        (row for row in results["by_level_type"]
         if row["mode"] == "switch_3" and row["target_pips"] == 1000
         and row["recovery_depth"] == 0 and not row["pyramiding"]
         and row["group_value"] == "ordinary_control"),
        None,
    )
    for quarter in results["walk_forward"]["quarters"]:
        quarter_count = 0
        if control_reference:
            quarter_count = next(
                (item["event_count"] for item in control_reference["quarterly"]
                 if item["quarter"] == quarter),
                0,
            )
        lines.append(
            f"| {quarter} | {quarter_count} |"
        )
    lines.extend([
        "",
        "## Equity curves",
        "",
        "Persisted curve points for the best three development-selected configurations and both always-reversal/always-continuation baselines are in `charts.json` under `equity_curves`; the Experiments Lab renders those points directly.",
    ])
    financial_rows = [
        row for row in results["by_level_type"]
        if row["mode"] == "trend_pullback"
        and row["target_pips"] == 1000
        and not row["pyramiding"]
        and row["recovery_variant"] == "none"
        and row["recovery_depth"] == 0
        and row.get("dollar_performance")
    ]
    if financial_rows:
        lines.extend([
            "",
            "## Dollar performance — trend pullback, 1,000-pip target, no pyramiding/recovery",
            "",
            "Dollar values are historical simulations, not live results. Risk is fixed per filled leg; modeled cost scenarios subtract recorded spread and assumed slippage. Commission and swap are excluded and broker margin is unverified.",
            "",
            "| Level category | Risk/leg | Chains | Gross P&L | Median-spread modeled P&L | P90-spread modeled P&L | Median-case max DD |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ])
        for row in financial_rows:
            performance = row["dollar_performance"]["cost_scenarios"]
            median_key = "recorded_median_spread_assumed_1pip_slippage"
            p90_key = "recorded_p90_spread_assumed_2pip_slippage"
            for risk_usd in (10, 25, 50, 100):
                gross = performance["gross"]["risk_levels"][str(risk_usd)]
                median = performance.get(median_key, {}).get("risk_levels", {}).get(str(risk_usd))
                p90 = performance.get(p90_key, {}).get("risk_levels", {}).get(str(risk_usd))
                median_pnl = "—" if median is None else f"${median['net_profit_usd']:.2f}"
                p90_pnl = "—" if p90 is None else f"${p90['net_profit_usd']:.2f}"
                median_drawdown = "—" if median is None else f"${median['max_drawdown_usd']:.2f}"
                lines.append(
                    f"| {LEVEL_LABELS[row['group_value']]} | ${risk_usd} | {gross['trades']} "
                    f"| ${gross['net_profit_usd']:.2f} | {median_pnl} | {p90_pnl} | {median_drawdown} |"
                )
        lines.extend([
            "",
            "The gross column is not net profitability. Cost-adjusted columns remain incomplete because broker commission, financing, contract size, and margin terms are not verified. Capital and fixed-fractional projections are stored with each category's dollar performance in `results.json`.",
        ])
    lines.extend([
        "",
        "## Recovery and compounding interpretation",
        "",
        "- Recovery chains are scored as one outcome: primary, filled pyramid add-ons, and the configured number of filled recovery legs each contribute their own R.",
        "- Unfilled recovery limits expire after 24 hours; their open intervals count toward simultaneous recovery-order exposure.",
        "- Pyramiding adds one equal-size 1R leg at +500 pips and then every +100 pips while the primary trade remains open. Each add-on has an independent 500-pip stop, scenario target and 24-hour maximum hold, and may outlive the primary.",
        "- Each `events.jsonl.gz` record is one filled trade leg with its event flags and `chain_id`; `signals.jsonl.gz` contains every deduplicated breakout event, including cooldown-suppressed signals.",
        "",
        "## Limitations",
        "",
    ])
    lines.extend(f"- {limitation}" for limitation in results["limitations"])
    lines.extend([
        "",
        "## Verdict",
        "",
        f"**{results['verdict']['outcome'].upper()}** — {results['verdict']['rationale']}",
        "",
    ])
    return "\n".join(lines)


def _scenario_id(mode: str, target: int, pyramid: bool,
                 recovery_variant: str, recovery_target: int | None,
                 depth: int) -> str:
    return (
        f"{mode}|tp{target}|pyramid{int(pyramid)}|"
        f"recovery{recovery_variant}|rt{recovery_target or 0}|depth{depth}"
    )


def _trade_record(event: dict, chain: dict, leg: dict,
                  scenario: dict, scenario_id: str) -> dict:
    chain_id = f"{event['event_id']}|{scenario_id}"
    return {
        "trade_id": f"{chain_id}|{leg['leg_type']}|{leg['leg_number']}",
        "chain_id": chain_id,
        "event_id": event["event_id"],
        "scenario_id": scenario_id,
        "signal_time": event["signal_time"],
        "primary_level_type": event["primary_level_type"],
        "level_types_broken": event["level_types_broken"],
        "level_names_broken": event["level_names_broken"],
        "breakout_direction": event["breakout_direction"],
        "flags": event["flags"],
        "cooldown_suppressed": event["cooldown_suppressed"],
        "scenario": scenario,
        "leg": leg,
        "chain_r": chain["chain_r"],
        "chain_trade_count": chain["trade_count"],
        "chain_max_adverse_excursion_r": chain["max_adverse_excursion_r"],
        "chain_time_in_drawdown_minutes": chain["time_in_drawdown_minutes"],
        "recovery_orders": chain["recovery_orders"],
    }


def _group_key(scenario_id: str, dimension: str, value: str) -> str:
    return f"{scenario_id}|{dimension}:{value}"


def _append_group(
    group_rows: list[dict],
    bootstrap_payloads: list[tuple[dict, np.ndarray, np.ndarray]],
    weekly_groups: dict[str, tuple[np.ndarray, np.ndarray]],
    *,
    events: list[dict],
    chains: list[dict],
    indices: np.ndarray,
    event_week_indices: np.ndarray,
    week_count: int,
    quarter_labels: np.ndarray,
    development_mask: np.ndarray,
    out_of_sample_mask: np.ndarray,
    scenario: dict,
    scenario_id: str,
    dimension: str,
    value: str,
) -> dict:
    metrics, weekly_sum, weekly_count = _group_metrics(
        events, chains, indices, event_week_indices, week_count,
        quarter_labels, development_mask, out_of_sample_mask,
    )
    group_id = _group_key(scenario_id, dimension, value)
    row = {
        "group_id": group_id,
        "group_type": dimension,
        "group_value": value,
        "scenario_id": scenario_id,
        **scenario,
        **metrics,
    }
    row.pop("_weekly_sums", None)
    row.pop("_weekly_counts", None)
    group_rows.append(row)
    bootstrap_payloads.append((row, weekly_sum, weekly_count))
    weekly_groups[group_id] = (weekly_sum, weekly_count)
    return row


def run_study(
    frame: pd.DataFrame,
    config: dict | None = None,
    *,
    signal_writer: Callable[[dict], None] | None = None,
    trade_writer: Callable[[dict], None] | None = None,
    cost_assumptions: dict | None = None,
) -> dict:
    """Run all pre-registered v3 strategies; callbacks stream JSONL records."""
    settings = _default_config(config)
    m1, m5, m15 = _prepare_bars(frame)
    if len(m1) < 10000:
        raise ValueError(f"V3 requires at least 10,000 M1 bars; received {len(m1)}")
    events, context = _build_events(m1, m5, m15, settings)
    if not events:
        raise ValueError("No qualifying deduplicated M15 liquidity breakouts were found")
    if signal_writer:
        for event in events:
            signal_writer(event)
    cost_scenarios = [{
        "key": "gross",
        "label": "Gross — no trading costs",
        "spread_price": None,
        "slippage_pips_per_fill": 0.0,
    }]
    if cost_assumptions:
        median_spread = cost_assumptions.get("median_spread_price")
        p90_spread = cost_assumptions.get("p90_spread_price")
        if median_spread is not None:
            cost_scenarios.append({
                "key": "recorded_median_spread_assumed_1pip_slippage",
                "label": "Recorded median spread + assumed 1 pip slippage per fill",
                "spread_price": float(median_spread),
                "slippage_pips_per_fill": 1.0,
            })
        if p90_spread is not None:
            cost_scenarios.append({
                "key": "recorded_p90_spread_assumed_2pip_slippage",
                "label": "Recorded 90th-percentile spread + assumed 2 pips slippage per fill",
                "spread_price": float(p90_spread),
                "slippage_pips_per_fill": 2.0,
            })

    m1_times = pd.to_datetime(m1["timestamp"], utc=True).astype("int64").to_numpy()
    m1_open = m1["open"].to_numpy(dtype=float)
    m1_high = m1["high"].to_numpy(dtype=float)
    m1_low = m1["low"].to_numpy(dtype=float)
    m1_close = m1["close"].to_numpy(dtype=float)
    m1_search = _M1Search(m1_high, m1_low)
    n_events = len(events)

    timestamps = pd.to_datetime([event["signal_time"] for event in events], utc=True)
    week_starts = timestamps.normalize() - pd.to_timedelta(timestamps.weekday, unit="D")
    all_m15_ts = pd.to_datetime(m15["timestamp"], utc=True)
    all_week_starts = pd.DatetimeIndex(
        all_m15_ts.dt.normalize() - pd.to_timedelta(all_m15_ts.dt.weekday, unit="D")
    ).unique().sort_values()
    event_week_indices = np.searchsorted(all_week_starts.asi8, week_starts.asi8).astype(int)
    quarter_labels = np.asarray([_quarter_label(ts) for ts in timestamps], dtype=object)

    split_bar = min(max(int(len(m15) * float(settings["development_fraction"])), 1), len(m15) - 1)
    cutoff_ns = int(context["m15_ends_ns"][split_bar])
    purge_ns = int(settings["purge_hours"]) * 60 * 60 * 1_000_000_000
    event_times = np.asarray([event["signal_time_ns"] for event in events], dtype=np.int64)
    development_mask = event_times < cutoff_ns - purge_ns
    out_of_sample_mask = event_times >= cutoff_ns + purge_ns

    primary_cache: dict[tuple[str, int], tuple[list[dict | None], list[list[dict]], list[bool]]] = {}
    for mode in MODE_SPECS:
        for target in settings["target_pips"]:
            primary_rows: list[dict | None] = []
            pyramid_rows: list[list[dict]] = []
            attempted_rows: list[bool] = []
            for event in events:
                trend_eligible = (
                    mode["kind"] != "trend"
                    or event["flags"]["h1_trend"] == event["breakout_direction"]
                )
                attempted = not event["cooldown_suppressed"] and trend_eligible
                attempted_rows.append(attempted)
                primary = None
                if attempted:
                    entry = _primary_entry(event, mode, m1, m15, m1_times, m1_search, settings)
                    if entry is not None:
                        direction, price, entry_index, entry_type = entry
                        primary = _simulate_position(
                            direction, price, entry_index, int(target), m1_times,
                            m1_open, m1_close, m1_search, settings,
                        )
                        primary.update({"leg_type": "primary", "leg_number": 0, "entry_type": entry_type})
                primary_rows.append(primary)
                pyramid_rows.append(
                    _pyramid_legs(
                        primary, int(primary["direction"]), int(target), m1,
                        m1_times, m1_search, settings,
                    ) if primary else []
                )
            primary_cache[(mode["key"], int(target))] = (
                primary_rows, pyramid_rows, attempted_rows,
            )

    # Keep one vector of event-level results per tested scenario for equity
    # curves and development-only ranking; trade detail is streamed to JSONL.
    by_level: list[dict] = []
    by_flag: list[dict] = []
    overall_rows: list[dict] = []
    bootstrap_payloads: list[tuple[dict, np.ndarray, np.ndarray]] = []
    weekly_groups: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    scenario_returns: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    recovery_configurations: list[tuple[str, int | None, list[int]]] = [
        ("none", None, [0]),
    ]
    for variant in settings["recovery_variants"]:
        for recovery_target in settings["recovery_targets_pips"]:
            recovery_configurations.append((
                str(variant), int(recovery_target),
                [int(depth) for depth in settings["recovery_depths"] if int(depth) > 0],
            ))

    for mode in MODE_SPECS:
        for target in settings["target_pips"]:
            primary_rows, pyramid_rows, attempted_rows = primary_cache[(mode["key"], int(target))]
            recovery_cache: dict[tuple[str, int], list[tuple[list[dict], list[dict]]]] = {}
            for variant, recovery_target, depths in recovery_configurations:
                if variant == "none" or recovery_target is None:
                    continue
                per_event = []
                for primary in primary_rows:
                    if primary and primary["exit_reason"] == "stop":
                        per_event.append(_recovery_chain(
                            primary, int(primary["direction"]), variant,
                            recovery_target, max(depths) if depths else 0,
                            m1_times, m1_open, m1_close, m1_search, settings,
                        ))
                    else:
                        per_event.append(([], []))
                recovery_cache[(variant, recovery_target)] = per_event

            for pyramid_enabled in ([False, True] if settings["pyramid_enabled"] else [False]):
                for variant, recovery_target, depths in recovery_configurations:
                    selected_depths = depths
                    if variant == "none":
                        selected_depths = [0]
                    for depth in selected_depths:
                        scenario = {
                            "mode": mode["key"],
                            "target_pips": int(target),
                            "target_r": float(target / settings["stop_pips"]),
                            "pyramiding": bool(pyramid_enabled),
                            "pyramid_start_pips": int(settings["pyramid_start_pips"]),
                            "pyramid_interval_pips": int(settings["pyramid_interval_pips"]),
                            "recovery_variant": variant,
                            "recovery_target_pips": recovery_target,
                            "recovery_depth": int(depth),
                        }
                        scenario_id = _scenario_id(
                            mode["key"], int(target), pyramid_enabled, variant,
                            recovery_target, int(depth),
                        )
                        chains: list[dict] = []
                        order_rows: list[dict] = []
                        for index, event in enumerate(events):
                            primary = primary_rows[index]
                            addons = pyramid_rows[index] if pyramid_enabled else []
                            recovery_legs: list[dict] = []
                            recovery_orders: list[dict] = []
                            if variant != "none" and recovery_target is not None:
                                recovery_legs, recovery_orders = recovery_cache[
                                    (variant, recovery_target)
                                ][index]
                            chain = _chain_result(
                                primary, addons, recovery_legs, recovery_orders,
                                event, mode, int(target), pyramid_enabled,
                                variant, int(recovery_target or 0), int(depth),
                            )
                            chain["primary_attempted"] = attempted_rows[index]
                            chain["entry_type"] = primary.get("entry_type") if primary else None
                            chains.append(chain)
                            order_rows.extend(chain["recovery_orders"])
                            if trade_writer and primary:
                                for leg in chain["legs"]:
                                    trade_writer(_trade_record(
                                        event, chain, leg, scenario, scenario_id,
                                    ))

                        orders_max = _max_concurrent_orders(order_rows)
                        scenario["maximum_concurrent_recovery_orders"] = orders_max
                        scenario_returns[scenario_id] = (
                            np.asarray([float(chain["chain_r"]) for chain in chains], dtype=float),
                            np.asarray([bool(chain["primary_filled"]) for chain in chains], dtype=bool),
                            np.asarray([
                                int(chain.get("chain_exit_time_ns", event["signal_time_ns"]))
                                for event, chain in zip(events, chains)
                            ], dtype=np.int64),
                        )

                        all_indices = np.arange(n_events, dtype=int)
                        overall = _append_group(
                            overall_rows, bootstrap_payloads, weekly_groups,
                            events=events, chains=chains, indices=all_indices,
                            event_week_indices=event_week_indices,
                            week_count=len(all_week_starts),
                            quarter_labels=quarter_labels,
                            development_mask=development_mask,
                            out_of_sample_mask=out_of_sample_mask,
                            scenario=scenario, scenario_id=scenario_id,
                            dimension="all", value="all",
                        )
                        if (
                            not pyramid_enabled
                            and variant == "none"
                            and int(depth) == 0
                        ):
                            overall["dollar_performance"] = _financial_performance(
                                chains, events, all_indices, development_mask,
                                out_of_sample_mask, settings, cost_scenarios,
                                cost_assumptions,
                            )

                        level_type_values = np.asarray(
                            [event["primary_level_type"] for event in events], dtype=object,
                        )
                        for level_type in LEVEL_PRIORITY:
                            indices = np.flatnonzero(level_type_values == level_type)
                            row = _append_group(
                                by_level, bootstrap_payloads, weekly_groups,
                                events=events, chains=chains, indices=indices,
                                event_week_indices=event_week_indices,
                                week_count=len(all_week_starts),
                                quarter_labels=quarter_labels,
                                development_mask=development_mask,
                                out_of_sample_mask=out_of_sample_mask,
                                scenario=scenario, scenario_id=scenario_id,
                                dimension="level_type", value=level_type,
                            )
                            if (
                                not pyramid_enabled
                                and variant == "none"
                                and int(depth) == 0
                            ):
                                row["dollar_performance"] = _financial_performance(
                                    chains, events, indices, development_mask,
                                    out_of_sample_mask, settings, cost_scenarios,
                                    cost_assumptions,
                                )
                            if level_type == "ordinary_control":
                                scenario["control_group_id"] = row["group_id"]

                        selected_categories = set(settings["level_categories"])
                        for scope, categories in COMPOSITE_LEVEL_SCOPES.items():
                            if not categories.issubset(selected_categories):
                                continue
                            indices = np.flatnonzero(np.isin(
                                level_type_values, tuple(categories),
                            ))
                            row = _append_group(
                                by_level, bootstrap_payloads, weekly_groups,
                                events=events, chains=chains, indices=indices,
                                event_week_indices=event_week_indices,
                                week_count=len(all_week_starts),
                                quarter_labels=quarter_labels,
                                development_mask=development_mask,
                                out_of_sample_mask=out_of_sample_mask,
                                scenario=scenario, scenario_id=scenario_id,
                                dimension="level_type", value=scope,
                            )
                            if (
                                not pyramid_enabled
                                and variant == "none"
                                and int(depth) == 0
                            ):
                                row["dollar_performance"] = _financial_performance(
                                    chains, events, indices, development_mask,
                                    out_of_sample_mask, settings, cost_scenarios,
                                    cost_assumptions,
                                )

                        for flag_name in FLAG_NAMES:
                            flag_values = sorted({
                                str(event["flags"].get(flag_name, "unavailable")).lower()
                                for event in events
                            })
                            for flag_value in flag_values:
                                indices = np.asarray([
                                    index for index, event in enumerate(events)
                                    if str(event["flags"].get(flag_name, "unavailable")).lower() == flag_value
                                ], dtype=int)
                                _append_group(
                                    by_flag, bootstrap_payloads, weekly_groups,
                                    events=events, chains=chains, indices=indices,
                                    event_week_indices=event_week_indices,
                                    week_count=len(all_week_starts),
                                    quarter_labels=quarter_labels,
                                    development_mask=development_mask,
                                    out_of_sample_mask=out_of_sample_mask,
                                    scenario=scenario, scenario_id=scenario_id,
                                    dimension="flag", value=f"{flag_name}={flag_value}",
                                )

    replicates = int(settings["bootstrap_replicates"])
    block_weeks = int(settings["bootstrap_block_weeks"])
    weights = _bootstrap_weights(
        len(all_week_starts), replicates, block_weeks, int(settings["seed"]),
    )
    _apply_bootstrap(bootstrap_payloads, weights)
    comparisons: list[dict] = []
    by_level_lookup = {row["group_id"]: row for row in by_level}
    for scenario_id in sorted({row["scenario_id"] for row in by_level}):
        control_id = _group_key(scenario_id, "level_type", "ordinary_control")
        control = by_level_lookup.get(control_id)
        if control is None:
            continue
        for level_type in LEVEL_PRIORITY:
            if level_type == "ordinary_control":
                continue
            row = by_level_lookup.get(_group_key(scenario_id, "level_type", level_type))
            if row is None:
                continue
            difference = (
                float(row["expectancy_r"] - control["expectancy_r"])
                if row["expectancy_r"] is not None and control["expectancy_r"] is not None
                else None
            )
            comparison = {
                "scenario_id": scenario_id,
                "mode": row["mode"],
                "target_pips": row["target_pips"],
                "pyramiding": row["pyramiding"],
                "recovery_variant": row["recovery_variant"],
                "recovery_target_pips": row["recovery_target_pips"],
                "recovery_depth": row["recovery_depth"],
                "category": level_type,
                "category_label": LEVEL_LABELS[level_type],
                "category_group_id": row["group_id"],
                "control_group_id": control_id,
                "expectancy_difference_vs_control_r": difference,
                "difference_ci_r": None,
                "bootstrap_p": None,
                "holm_adjusted_p": None,
            }
            comparisons.append(comparison)
            row["expectancy_difference_vs_control_r"] = difference
    _comparison_bootstrap(comparisons, weekly_groups, weights)
    _holm_adjust(comparisons)
    for row in by_level:
        row["holm_adjusted_p_vs_control"] = None
    for comparison in comparisons:
        row = by_level_lookup[comparison["category_group_id"]]
        row["expectancy_difference_ci_95_r_vs_control"] = comparison["difference_ci_r"]
        row["bootstrap_p_vs_control"] = comparison["bootstrap_p"]
        row["holm_adjusted_p_vs_control"] = comparison["holm_adjusted_p"]

    risk_table = []
    for row in overall_rows:
        risk_table.append({
            "scenario_id": row["scenario_id"],
            "mode": row["mode"],
            "target_pips": row["target_pips"],
            "pyramiding": row["pyramiding"],
            "recovery_variant": row["recovery_variant"],
            "recovery_target_pips": row["recovery_target_pips"],
            "recovery_depth": row["recovery_depth"],
            "expectancy_r": row["expectancy_r"],
            "trade_chains": row["filled_primary_trades"],
            "worst_chain_loss_r": row["worst_chain_loss_r"],
            "chain_loss_p95_r": row["chain_loss_p95_r"],
            "chain_loss_p99_r": row["chain_loss_p99_r"],
            "max_drawdown_r": row["max_drawdown_r"],
            "maximum_concurrent_recovery_orders": row["maximum_concurrent_recovery_orders"],
            "ambiguous_stop_first_bars": row["ambiguous_stop_first_bars"],
        })

    results = _assemble_results(
        settings=settings, events=events, context=context,
        counts=context["counts"], by_level=by_level, by_flag=by_flag,
        overall=overall_rows, risk_table=risk_table, comparisons=comparisons,
        scenario_returns=scenario_returns, development_mask=development_mask,
        out_of_sample_mask=out_of_sample_mask,
        bootstrap={"replicates": replicates, "block_weeks": block_weeks},
    )
    results["financial_assumptions"] = {
        "risk_levels_usd_per_filled_leg": [10, 25, 50, 100],
        "starting_capital_usd": [500, 1000, 2000, 5000],
        "risk_fraction_scenarios": [0.01, 0.02],
        "cost_data": cost_assumptions or {
            "availability": "No spread observations supplied; gross results only."
        },
        "excluded_costs": [
            "Commission: broker schedule unavailable.",
            "Swap/overnight financing: historical broker rates unavailable.",
        ],
        "margin": "Not calculated: historical broker contract size, leverage and margin rules are unverified.",
    }
    results["meta"]["modeled_costs_available"] = bool(cost_assumptions)
    if cost_assumptions:
        results["meta"]["costs"] = {
            "spread": cost_assumptions["spread_source"],
            "slippage": cost_assumptions["slippage"],
            "commission": "unavailable and excluded",
            "swap": "unavailable and excluded",
        }
    return results




