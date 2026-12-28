"""Shared OHLCV integrity checks for research and live ingestion."""
import math


def validate_candles(candles, interval=None):
    if not candles:
        raise ValueError("No candles supplied")
    gaps = 0
    previous = None
    for c in candles:
        if not all(math.isfinite(v) for v in
                   (c.timestamp, c.open, c.high, c.low, c.close, c.volume)):
            raise ValueError("Non-finite candle value")
        if min(c.open, c.high, c.low, c.close) <= 0 or c.volume < 0:
            raise ValueError("Prices must be positive and volume nonnegative")
        if not c.low <= min(c.open, c.close) <= max(c.open, c.close) <= c.high:
            raise ValueError("Invalid OHLC range")
        if previous is not None:
            if c.timestamp <= previous:
                raise ValueError("Candle timestamps must be unique and strictly increasing")
            if interval and c.timestamp - previous != interval:
                gaps += 1
        previous = c.timestamp
    return {"candles": len(candles), "gaps": gaps}


def candle_gap_report(candles, interval):
    """Describe chronological gaps in an already validated candle sequence.

    Session-based instruments can legitimately have gaps; this report is
    descriptive and does not reject or insert missing bars.
    """
    if interval is None or interval <= 0:
        raise ValueError("interval must be a positive number of seconds")
    rows = list(candles)
    if not rows:
        return {"candles": 0, "gaps": 0, "missing_bars": 0, "gap_ranges": []}
    gap_ranges = []
    previous = rows[0].timestamp
    for candle in rows[1:]:
        current = candle.timestamp
        delta = current - previous
        if delta <= 0:
            raise ValueError("Candle timestamps must be unique and strictly increasing")
        if delta != interval:
            gap_ranges.append({
                "after": previous,
                "before": current,
                "delta_seconds": delta,
                "missing_bars": max(0, delta // interval - 1),
                "aligned": delta % interval == 0,
            })
        previous = current
    return {
        "candles": len(rows),
        "gaps": len(gap_ranges),
        "missing_bars": sum(gap["missing_bars"] for gap in gap_ranges),
        "gap_ranges": gap_ranges,
    }
