"""Cross-asset confirmation for Experiment 005.

Two strictly separated information sets:

PRE-RELEASE (allowed for entries and filters - existed before the release):
  - Silver (XAGUSD): % move over the 60 minutes immediately before release,
    from Dukascopy tick-derived M1 candles.
  - US 2y / US 10y yield / dollar index: daily FRED series; "confirmation"
    means the series moved in the hypothesis direction on the last trading
    day BEFORE the release (close-to-close). Daily granularity is a
    documented limitation: it cannot measure intra-hour confirmation.

POST-RELEASE (only allowed for the delayed "confirm_15m" entry variant):
  - Silver % move within the first 15 minutes after release.
  - Direction agreement of the first 15 minutes of XAUUSD itself is NOT a
    confirmation (it is the same information as the entry signal).

A confirmation series is "unavailable" if no pre-event observation exists
within its allowed lookback; unavailable confirmations never veto a trade
for the single-instrument variants (the combined variant requires all
AVAILABLE confirmations to agree, and abstains if none are available).
"""

from datetime import datetime, timedelta
from typing import Dict, Optional

PRE_SILVER_WINDOW_MIN = 60
PRE_DAILY_LOOKBACK_DAYS = 4
POST_CONFIRM_WINDOW_MIN = 15


def pre_silver_signal(silver_m1: Dict[str, list], release: datetime) -> Optional[float]:
    """% change of silver over the 60 minutes before release, else None."""
    ts, close = silver_m1["ts"], silver_m1["close"]
    start = release - timedelta(minutes=PRE_SILVER_WINDOW_MIN)
    pre = [c for t, c in zip(ts, close) if start <= t and t + timedelta(minutes=1) <= release]
    if len(pre) < 2 or not pre[0]:
        return None
    base = pre[0]
    if not base:
        return None
    return (pre[-1] / base) - 1


def pre_daily_signal(daily: Dict[str, list], release: datetime) -> Optional[float]:
    """Last trading-day close-to-close change strictly before release.

    daily: {"dates": [date, ... ascending], "values": [...]}
    Uses only observations with date < release.date() (FRED publishes EOD).
    """
    dates, values = daily["dates"], daily["values"]
    idx = [i for i, d in enumerate(dates) if d < release.date() and values[i] is not None]
    if len(idx) < 2:
        return None
    i_today = idx[-1]
    i_prev = idx[-2]
    if (dates[i_today] - dates[i_prev]).days > PRE_DAILY_LOOKBACK_DAYS:
        return None
    if not values[i_prev]:
        return None
    return (values[i_today] / values[i_prev]) - 1


def agrees(signal: Optional[float], direction: str, min_move: float = 0.0) -> Optional[bool]:
    """True if signal moved in the hypothesis direction, False if against,
    None if the signal is unavailable."""
    if signal is None:
        return None
    if direction == "long":
        return signal > min_move
    if direction == "short":
        return signal < -min_move
    return None


def post_silver_signal(silver_m1: Dict[str, list], release: datetime) -> Optional[float]:
    """Silver % move in the first 15 minutes AFTER release (post-release info)."""
    ts, close = silver_m1["ts"], silver_m1["close"]
    end = release + timedelta(minutes=POST_CONFIRM_WINDOW_MIN)
    window = [c for t, c in zip(ts, close) if release <= t and t + timedelta(minutes=1) <= end]
    if not window or window[0] is None:
        return None
    base = window[0]
    if not base:
        return None
    return (window[-1] / base) - 1
