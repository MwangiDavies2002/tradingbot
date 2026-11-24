"""Deterministic synthetic M1 candle generator for lab benchmarks.

Produces GER40-like OHLCV M1 candles: weekday-only sessions, intraday
volatility clustering, occasional impulse drives + small-range consolidation
blocks (so the Supply & Demand engine actually finds zones), and tick volume
correlated with volatility. Fully deterministic for a given (n, seed).
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone


def make_m1_candles(n: int, seed: int = 7, start="2024-01-02T00:00", tz=timezone.utc) -> list:
    """Return [(epoch_s, o, h, l, c, v), ...] for n one-minute weekday bars."""
    rng = random.Random(seed)
    t0 = datetime.fromisoformat(start).replace(tzinfo=tz)
    recs = []
    price = 18000.0
    day_frac = 0.0
    day_atr = 8.0
    impulse_left = 0
    base_left = 0
    t = t0
    while len(recs) < n:
        if t.weekday() >= 5:               # skip weekends
            t += timedelta(minutes=1)
            continue
        if t.minute == 0 and t.hour == 0:
            day_atr = 6.0 + rng.random() * 8.0
            day_frac = 0.0
        day_frac += 1.0 / 1440.0
        # volatility profile: quiet asia, ramp europe, active US
        sess = 1.0 + 0.6 * _bump(day_frac, 0.30, 0.12) + 0.9 * _bump(day_frac, 0.58, 0.14)
        step = rng.gauss(0.0, 1.0) * day_atr * sess * 0.25
        rng_drift = impulse_left > 0 and rng.random() < 0.55
        if impulse_left > 0:
            step += (1 if day_frac < 0.5 else -1) * day_atr * (1.5 + 1.2 * rng.random())
            impulse_left -= 1
            if impulse_left == 0:
                base_left = rng.randint(4, 45)
        elif base_left > 0:
            step *= 0.15
            sess *= 0.5
            base_left -= 1
            if base_left == 0 and rng.random() < 0.85:
                impulse_left = rng.randint(2, 6)
        price = max(1000.0, price + step)
        spread = day_atr * sess * (0.18 + 0.10 * rng.random())
        o = price - step * 0.5
        c = price
        h = max(o, c) + spread * rng.random()
        l = min(o, c) - spread * rng.random()
        v = 40.0 + 160.0 * sess * rng.random() + abs(step) * 3.0
        recs.append((int(t.timestamp()), round(o, 3), round(h, 3), round(l, 3),
                     round(c, 3), round(v, 1)))
        t += timedelta(minutes=1)
    return recs


def _bump(x, center, width):
    return max(0.0, 1.0 - abs(x - center) / width)


if __name__ == "__main__":
    import json
    import sys

    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10000
    out = sys.argv[2] if len(sys.argv) > 2 else f"bench_m1_{n}.json"
    recs = make_m1_candles(n)
    with open(out, "w") as fh:
        json.dump(recs, fh)
    print(f"n={len(recs)} span_days={(recs[-1][0]-recs[0][0])/86400:.1f} -> {out}")
