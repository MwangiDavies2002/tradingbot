"""Timestamp alignment for Experiment 005.

Works on 1-minute bid candles (Dukascopy ticks aggregated to M1) whose
timestamps are the candle OPENING time, naive UTC.

Look-ahead rule (the fix for the pre-existing hourly-candle bug): a candle is
a valid PRE-event reference only if its CLOSE time (ts + 1 minute) is at or
before the release timestamp. The candle that opens at the release minute is
post-event. Horizon returns use the close of the first candle whose close
time is at or after release + window.

Market closures / missing candles: if no candle exists within
`window + 60` minutes after the scheduled release, the horizon is marked
missing with an explicit reason (never silently forward-filled past the
horizon).
"""

from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple

from .config import HORIZONS_MIN

MAX_LATE_MIN = 60  # tolerated delay for thin/missing data


def to_utc(naive_dt: datetime) -> datetime:
    return naive_dt


def pre_event_reference(candles_ts, candles_close, release: datetime) -> Tuple[Optional[float], Optional[datetime], str]:
    """Return (ref_price, ref_candle_open_ts, reason).

    candles_ts / candles_close: sorted lists of M1 opening timestamps and closes.
    A candle qualifies if its close time (open + 1 min) <= release.
    """
    # binary search for last candle with ts + 1min <= release
    lo, hi = 0, len(candles_ts) - 1
    best = -1
    while lo <= hi:
        mid = (lo + hi) // 2
        if candles_ts[mid] + timedelta(minutes=1) <= release:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    if best < 0:
        return None, None, "no_pre_event_candle"
    return candles_close[best], candles_ts[best], "ok"


def horizon_price(candles_ts, candles_close, release: datetime, window_min: int) -> Tuple[Optional[float], Optional[datetime], str]:
    """Close of the first candle whose close time >= release + window."""
    target = release + timedelta(minutes=window_min)
    lo, hi = 0, len(candles_ts) - 1
    best = None
    while lo <= hi:
        mid = (lo + hi) // 2
        if candles_ts[mid] + timedelta(minutes=1) >= target:
            best = mid
            hi = mid - 1
        else:
            lo = mid + 1
    if best is None or candles_ts[best] > target + timedelta(minutes=MAX_LATE_MIN):
        return None, None, f"no_candle_within_{window_min}m_plus_{MAX_LATE_MIN}m"
    return candles_close[best], candles_ts[best], "ok"


def compute_reaction(candles: Dict[str, list], release: datetime) -> Dict[str, Optional[float]]:
    """Full reaction dict for one event: ref price, horizon returns, ref ts."""
    ts = candles["ts"]
    close = candles["close"]
    out: Dict[str, Optional[float]] = {}
    ref, ref_ts, reason = pre_event_reference(ts, close, release)
    out["ref_price"] = ref
    out["ref_ts"] = ref_ts.isoformat() if ref_ts else None
    out["ref_status"] = reason
    if ref is None:
        for w in HORIZONS_MIN:
            out[f"return_{w}m"] = None
        return out
    for w in HORIZONS_MIN:
        px, _, r = horizon_price(ts, close, release, w)
        out[f"return_{w}m"] = (px / ref - 1) if px is not None else None
        if px is None:
            out[f"status_{w}m"] = r
    return out
