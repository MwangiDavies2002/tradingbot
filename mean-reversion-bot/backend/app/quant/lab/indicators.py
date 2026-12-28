"""indicators.py
────────────────────────────────────────────────────────────────────────────────
Causal indicator library for the research lab.

Contract (enforced by unit tests):
  * every indicator is CAUSAL: the value at bar i may depend only on bars
    <= i (completed bars). Entry decisions are evaluated at bar completion;
    order simulation enters at the NEXT bar's open, so the decision view of
    the world never includes the future.
  * missing inputs produce NaN, never zeros fabricating data.
  * every indicator declares its inputs (e.g. volume) so datasets that
    cannot support it are flagged instead of silently degraded.

All functions take the lab's canonical M1-ish frame:
  ts (datetime64[ns, UTC]), open/high/low/close/volume (float),
  date (session-tz date label), mod (minutes-of-day in the session tz)
and return a float/bool pd.Series aligned to the frame index.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# ── helpers ───────────────────────────────────────────────────────────────────


def _hlc3(df: pd.DataFrame) -> pd.Series:
    return (df["high"] + df["low"] + df["close"]) / 3.0


def volume_is_usable(df: pd.DataFrame) -> tuple[bool, str]:
    """True when the dataset carries a non-degenerate volume field."""
    v = df["volume"].to_numpy(float)
    if not np.isfinite(v).any():
        return False, "volume column missing or non-numeric"
    if float(np.nanmax(v)) <= 0.0:
        return False, "volume is all zero (bid/ask export without volume)"
    if float(np.nanstd(v)) == 0.0:
        return False, "volume is constant (suspicious; vendor placeholder?)"
    return True, ("volume present — note: vendor/MT5 tick volume is NOT signed "
                  "exchange volume; VWAP and profile results are proxies")


# ── trend & momentum ──────────────────────────────────────────────────────────


def sma(df, n=20):
    return df["close"].rolling(int(n), min_periods=int(n)).mean()


def ema(df, span=20):
    return df["close"].ewm(span=int(span), adjust=False).mean()


def momentum(df, n=14):
    """close_t − close_{t−n} — uses only completed bars."""
    return df["close"].diff(int(n))


def roc(df, n=14):
    """Percentage return over the last n completed bars."""
    return df["close"].pct_change(int(n))


def drive_return(df, window=60):
    """Return over the trailing `window` bars inclusive of the current
    completed bar: drive_return_t = close_t / close_{t−window} − 1.
    The drive window ENDS at the decision bar (all bars completed)."""
    w = int(window)
    return df["close"].pct_change(w)


def drive_baseline(df, window=60, baseline_days=20):
    """Trailing median |drive_return| sampled one window-apart at a time over
    the trailing `baseline_days` days of windows, shifted one window back.
    Causal: the baseline at bar t never includes the window ending at t."""
    w = int(window)
    absdr = df["close"].pct_change(w).abs()
    sampled = absdr.iloc[::w]                       # one sample per window
    med = sampled.rolling(int(baseline_days),
                          min_periods=max(5, int(baseline_days) // 2)).median().shift(1)
    return med.reindex(df.index, method="ffill")


def drive_ratio(df, window=60, baseline_days=20):
    """|drive_return| / drive_baseline — the '×k of historical baseline'
    axis. NaN where the baseline is not yet estimable."""
    dr = drive_return(df, window).abs()
    base = drive_baseline(df, window, baseline_days)
    ratio = dr / base.replace(0.0, np.nan)
    return ratio.where(base.notna() & (base > 0))


def window_low(df, window=60):
    """Rolling minimum of LOW over the trailing (completed) window bars —
    e.g. the low of the drive being confirmed."""
    return df["low"].rolling(int(window), min_periods=int(window)).min()


def window_high(df, window=60):
    return df["high"].rolling(int(window), min_periods=int(window)).max()


def window_open(df, window=60):
    """Close at the START of the trailing window (top/bottom of the drive's
    range for range-back-inside confirmation)."""
    return df["close"].shift(int(window) - 1)


def window_mid(df, window=60):
    """Midpoint of the trailing window's range: (window_low + window_open)/2.
    The ≥50% retrace confirmation level for range-confirm modes."""
    return (window_low(df, window) + window_open(df, window)) / 2.0


def adx(df, n=14):
    """Wilder ADX. Causal (smoothed with alpha=1/n from bar 0)."""
    h, l, c = df["high"], df["low"], df["close"]
    up = h.diff()
    dn = -l.diff()
    plus_dm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index)
    prev_c = c.shift(1)
    tr = pd.concat([h - l, (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)
    alpha = 1.0 / int(n)
    atr_ = tr.ewm(alpha=alpha, adjust=False).mean()
    pdi = 100 * plus_dm.ewm(alpha=alpha, adjust=False).mean() / atr_.replace(0, np.nan)
    mdi = 100 * minus_dm.ewm(alpha=alpha, adjust=False).mean() / atr_.replace(0, np.nan)
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=alpha, adjust=False).mean()


# ── mean reversion ────────────────────────────────────────────────────────────


def bollinger_mid(df, n=20, k=2.0):
    return sma(df, n)


def bollinger_upper(df, n=20, k=2.0):
    m = sma(df, n)
    sd = df["close"].rolling(int(n), min_periods=int(n)).std(ddof=0)
    return m + float(k) * sd


def bollinger_lower(df, n=20, k=2.0):
    m = sma(df, n)
    sd = df["close"].rolling(int(n), min_periods=int(n)).std(ddof=0)
    return m - float(k) * sd


def zscore(df, n=20):
    m = sma(df, n)
    sd = df["close"].rolling(int(n), min_periods=int(n)).std(ddof=0)
    return (df["close"] - m) / sd.replace(0, np.nan)


def dist_from_ma(df, n=20):
    """(close − SMA) / SMA — fractional distance from the moving average."""
    m = sma(df, n)
    return (df["close"] - m) / m.replace(0, np.nan)


def rsi(df, n=14):
    """Wilder RSI (14 by default). Causal from bar 0 using Wilder smoothing.
    Uses only completed bars; NaN where the window is not yet filled."""
    closes = df["close"].to_numpy(float)
    n_int = int(n)
    
    if len(closes) < n_int + 1:
        return pd.Series(np.full(len(closes), np.nan), index=df.index)
    
    # Compute price changes
    diffs = np.full(len(closes), np.nan)
    for i in range(1, len(closes)):
        diffs[i] = closes[i] - closes[i-1]
    
    # Compute gains and losses
    gains = np.clip(diffs, 0, None)
    losses = np.abs(np.clip(diffs, -np.inf, 0))
    
    # Wilder smoothing
    avg_gain = np.full(len(closes), np.nan)
    avg_loss = np.full(len(closes), np.nan)
    
    # Seed with simple average over first n bars
    avg_gain[n_int] = np.mean(gains[1:n_int+1])
    avg_loss[n_int] = np.mean(losses[1:n_int+1])
    
    # Compute Wilder smoothing for subsequent bars
    alpha = 1.0 / n_int
    for i in range(n_int + 1, len(closes)):
        avg_gain[i] = (avg_gain[i-1] * (n_int - 1) + gains[i]) / n_int
        avg_loss[i] = (avg_loss[i-1] * (n_int - 1) + losses[i]) / n_int
    
    # Compute RSI
    rs = np.where(avg_loss != 0, avg_gain / avg_loss, np.nan)
    rsi_values = np.where(rs >= 0, 100 - (100 / (1 + rs)), np.nan)
    
    return pd.Series(rsi_values, index=df.index)


def atr(df, n=14):
    prev_c = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"],
                    (df["high"] - prev_c).abs(),
                    (df["low"] - prev_c).abs()], axis=1).max(axis=1)
    return tr.rolling(int(n), min_periods=int(n)).mean()


def atr_norm_dev(df, n=20, atr_n=14):
    """ATR-normalised deviation from the moving average."""
    a = atr(df, atr_n)
    m = sma(df, n)
    return (df["close"] - m) / a.replace(0, np.nan)


def kalman(df, q=1e-5, r=1e-2):
    """Causal 1D constant-velocity Kalman filter on close (level estimate).
    Seeded from the first bar; each update uses exactly one new observation."""
    y = df["close"].to_numpy(float)
    n = len(y)
    xh = np.empty(n)                     # level estimate
    x, v, p_l, p_v = y[0], 0.0, 1.0, 1.0
    for i in range(n):
        # predict
        x = x + v
        p_l += p_v + q
        p_v += q
        # update (single causal observation)
        yv = y[i]
        if np.isfinite(yv):
            resid = yv - x
            s = p_l + r
            kl = p_l / s
            kv = p_v / s
            x += kl * resid
            v += kv * resid
            p_l -= kl * p_l
            p_v -= kv * p_l
        xh[i] = x
    return pd.Series(xh, index=df.index)


# ── volatility ────────────────────────────────────────────────────────────────


def realized_vol(df, window=60):
    """Rolling std of per-bar log returns over the trailing window."""
    lr = np.log(df["close"]).diff()
    return lr.rolling(int(window), min_periods=int(window)).std(ddof=0)


def vol_ratio(df, short=15, long=240):
    """Recent realized vol / trailing baseline vol. <1 = contraction
    (exhaustion after an impulse), >1 = expansion."""
    s = realized_vol(df, short)
    lo = realized_vol(df, long)
    return s / lo.replace(0, np.nan)


# ── volume & price location ───────────────────────────────────────────────────

def _session_cum(s: pd.Series, dates: pd.Series) -> pd.Series:
    return s.groupby(dates).cumsum()


def session_vwap(df, volume_mode="auto"):
    """Cumulative session VWAP (session = one `date`). Causal from the first
    bar of each session. If the volume field is unusable, falls back to the
    cumulative session mean of hlc3 and the caller is expected to surface
    `volume_is_usable()`'s caveat."""
    tp = _hlc3(df)
    usable, _ = volume_is_usable(df)
    if volume_mode == "force_typical" or not usable:
        return tp.groupby(df["date"]).cummean()
    pv = (tp * df["volume"])
    cum_v = _session_cum(df["volume"], df["date"])
    return pv.groupby(df["date"]).cumsum() / cum_v.replace(0, np.nan)


def anchored_vwap(df, anchor_min=0, volume_mode="auto"):
    """Session VWAP anchored at the first bar with mod >= anchor_min.
    Bars before the anchor are NaN (no anchored value exists yet)."""
    tp = _hlc3(df)
    anchor_mask = df["mod"] >= int(anchor_min)
    grp = df["date"].where(anchor_mask)
    usable, _ = volume_is_usable(df)
    if volume_mode == "force_typical" or not usable:
        anchored_mean = tp.where(anchor_mask).groupby(grp).cummean()
    else:
        pv = (tp * df["volume"]).where(anchor_mask)
        cum_v = df["volume"].where(anchor_mask).groupby(grp).cumsum()
        anchored_mean = pv.groupby(grp).cumsum() / cum_v.replace(0, np.nan)
    return anchored_mean.where(anchor_mask)


def volume_profile_poc(df):
    """Session Volume-at-Price POC — computed over the FULL completed session.
    Only well-defined at session end: NOT valid for intrabar decisions and
    therefore not usable inside intrabar entry conditions (enforced by the
    family validation, which rejects eod-only series in entry conditions)."""
    raise NotImplementedError("POC/VAH/VAL are eod-only series; see value_area_series()")


def value_area_series(df, bin_width=None):
    """Daily-final POC / VAH / VAL over the completed session (eod-only).
    Returns (poc, vah, val) as dict of series: value is NaN for all intrabar
    positions and filled only on the last bar of each session."""
    usable, _ = volume_is_usable(df)
    vol = df["volume"] if usable else pd.Series(1.0, index=df.index)  # unweighted fallback
    poc = pd.Series(np.nan, index=df.index)
    vah = poc.copy()
    val = poc.copy()
    if len(df) == 0:
        return {"poc": poc, "vah": vah, "val": val}
    per_day = df.groupby(df["date"]).apply(
        lambda g: _day_value_area(g, vol.loc[g.index], bin_width))
    # last completed session only: attribute to the NEXT session's bars? No —
    # eod-only: attribute to the session itself at its final bar.
    last_idx = df.groupby(df["date"]).tail(1).index
    for i, (date, result) in enumerate(per_day.items()):
        if result is None:
            continue
        poc.loc[last_idx[i]] = result[0]
        vah.loc[last_idx[i]] = result[1]
        val.loc[last_idx[i]] = result[2]
    return {"poc": poc, "vah": vah, "val": val}


def _day_value_area(g: pd.DataFrame, vol: pd.Series, bin_width=None):
    h = g["high"].max()
    lo = g["low"].min()
    tol = g["close"].std(ddof=0)
    if not np.isfinite(h - lo) or (h - lo) <= 0:
        return None
    from math import ceil
    width = bin_width if bin_width else max((h - lo) / 50.0, (tol if np.isfinite(tol) and tol > 0 else 1e-9) / 2.0)
    bins = {}
    for price, v in zip(((g["high"] + g["low"] + g["close"]) / 3.0).to_numpy(),
                        vol.loc[g.index].to_numpy()):
        b = int((price - lo) // width)
        bins[b] = bins.get(b, 0.0) + float(v)
    if not bins:
        return None
    total = sum(bins.values())
    poc_bin = max(bins, key=lambda b: bins[b])
    # expand from POC to cover 70% of volume
    lo_b = hi_b = poc_bin
    covered = bins[poc_bin]
    while covered < 0.70 * total and (lo_b - 1 in bins or hi_b + 1 in bins):
        lo_v = bins.get(lo_b - 1, -1.0)
        hi_v = bins.get(hi_b + 1, -1.0)
        if hi_v >= lo_v:
            hi_b += 1
            covered += hi_v
        else:
            lo_b -= 1
            covered += lo_v
    return (lo + (poc_bin + 0.5) * width, lo + (hi_b + 1) * width, lo + lo_b * width)


# ── market structure ──────────────────────────────────────────────────────────


def prev_session_high(df):
    """High of the previous completed session (NaN on the first session)."""
    per_day = df.groupby(df["date"])["high"].max()
    return df["date"].map(per_day.shift(1))


def prev_session_low(df):
    per_day = df.groupby(df["date"])["low"].min()
    return df["date"].map(per_day.shift(1))


def previous_day_high(df):
    """Alias of prev_session_high (daily construct on top of intraday bars)."""
    return prev_session_high(df)


def previous_day_low(df):
    return prev_session_low(df)


def swing_high(df, lookback=5, confirm=1):
    """Fractal swing high with `lookback` bars on each side; the value is
    only written to the confirming bar (shifted `confirm` bars later), so
    reading it at bar i never sees a future confirmation."""
    w = int(lookback) * 2 + 1
    is_swing = df["high"] == df["high"].rolling(w, center=True, min_periods=w).max()
    level = df["high"].where(is_swing)
    return level.shift(int(lookback) + int(confirm))


def swing_low(df, lookback=5, confirm=1):
    w = int(lookback) * 2 + 1
    is_swing = df["low"] == df["low"].rolling(w, center=True, min_periods=w).min()
    level = df["low"].where(is_swing)
    return level.shift(int(lookback) + int(confirm))


def swept_level_low(df, window=60, level="prev_session_low"):
    """Boolean: the trailing window's low traded strictly below `level`
    (a sweep of the level during the drive window)."""
    wl = window_low(df, window)
    lv = SERIES[level](df) if level in SERIES else pd.Series(np.nan, index=df.index)
    return (wl < lv) & lv.notna() & wl.notna()


# ── session & calendar ────────────────────────────────────────────────────────


def minute_of_day(df):
    return df["mod"].astype(float)


def utc_minute_of_day(df):
    """Minutes since UTC midnight — matches the USD accounting session tags
    (asian 0–420, london 420–780, new_york 780–1260, late 1260–1440 UTC)."""
    ts = pd.to_datetime(df["ts"], utc=True)
    return (ts.dt.hour * 60 + ts.dt.minute).astype(float)


def atr_rank(df, n=60, rank_window=43200):
    """Causal percentile rank (0..1) of ATR(n) within the trailing
    `rank_window` bars inclusive of the current bar. NaN until both windows
    are full. Used to exclude extreme-volatility entry bars."""
    a = atr(df, n)
    w = int(rank_window)
    return a.rolling(w, min_periods=w).apply(
        lambda x: (np.searchsorted(np.sort(x[:-1]), x[-1]) + 1) / len(x),
        raw=True)


def efficiency_ratio(df, window=240):
    """SIGNED Kaufman efficiency ratio over the trailing `window` completed
    bars: (close_t − close_{t−window}) / Σ|Δclose|. Positive = net up-move,
    negative = net down-move, magnitude = path efficiency. Strictly causal —
    uses bars ≤ t only."""
    w = int(window)
    s = df["close"]
    net = s - s.shift(w)
    path = s.diff().abs().rolling(w).sum()
    return (net / path.replace(0, np.nan)).astype(float)


def day_of_week(df):
    dow = pd.to_datetime(pd.Series(df["date"], index=df.index)).dt.dayofweek
    return dow.astype(float)


# ── LuxAlgo-style: Nadaraya-Watson envelope (causal, non-repainting) ──────────


def _nw_weights(lookback: int, relative_weight: float) -> np.ndarray:
    j = np.arange(lookback, dtype=float)  # distance back from the current bar
    w = (1.0 + (j ** 2) / (2.0 * relative_weight * lookback ** 2)) ** (-relative_weight)
    return w / w.sum()


def _nw_estimate(close: np.ndarray, lookback: int, relative_weight: float) -> np.ndarray:
    """Causal kernel regression estimate: for bar i, the rational-quadratic
    weighted mean of close[i-lookback+1 .. i]. Weights are fixed, so this is a
    single convolution — no lookahead, no repainting."""
    n = len(close)
    out = np.full(n, np.nan)
    if n < lookback:
        return out
    w = _nw_weights(lookback, relative_weight)
    out[lookback - 1:] = np.convolve(close, w[::-1], mode="valid")
    return out


def _nw_band(close: np.ndarray, est: np.ndarray, lookback: int,
             relative_weight: float, mult: float, side: str) -> np.ndarray:
    """Kernel-weighted MAE of same-side errors over the trailing window,
    applied to the estimate as est ± mult·MAE."""
    n = len(close)
    out = np.full(n, np.nan)
    finite = np.isfinite(est)
    if not finite.any():
        return out
    err = np.where(finite, close - est, 0.0)
    if side == "upper":
        dev = np.maximum(err, 0.0)
    else:
        dev = np.maximum(-err, 0.0)
    w = _nw_weights(lookback, relative_weight)
    num = np.convolve(dev, w[::-1], mode="valid")
    den = np.convolve((dev > 0).astype(float), w[::-1], mode="valid")
    mae = np.divide(num, den, out=np.zeros_like(num), where=den > 0)
    sign = 1.0 if side == "upper" else -1.0
    out[lookback - 1:] = est[lookback - 1:] + sign * mult * mae
    return out


def nw_envelope_mid(df, lookback=200, relative_weight=8.0):
    close = df["close"].to_numpy(dtype=float)
    return pd.Series(_nw_estimate(close, int(lookback), float(relative_weight)),
                     index=df.index)


def nw_envelope_upper(df, lookback=200, relative_weight=8.0, mult=2.0):
    close = df["close"].to_numpy(dtype=float)
    est = _nw_estimate(close, int(lookback), float(relative_weight))
    return pd.Series(_nw_band(close, est, int(lookback), float(relative_weight),
                              float(mult), "upper"), index=df.index)


def nw_envelope_lower(df, lookback=200, relative_weight=8.0, mult=2.0):
    close = df["close"].to_numpy(dtype=float)
    est = _nw_estimate(close, int(lookback), float(relative_weight))
    return pd.Series(_nw_band(close, est, int(lookback), float(relative_weight),
                              float(mult), "lower"), index=df.index)


# ── LuxAlgo-style: Trendline with Breaks (causal two-pivot projection) ────────


def _trendline_with_breaks(high: list, low: list, close: list,
                           pivot_window: int):
    """Confirmed-pivot trendlines with break events.

    A pivot high at bar c needs `pivot_window` bars on each side and is only
    KNOWN at bar c + pivot_window (strictly causal). The line joins the last
    two confirmed pivot highs when descending (resistance) / the last two
    pivot lows when ascending (support), projected forward bar by bar. A break
    is a close crossing the projected line; the line deactivates after its
    break until the next pivot confirms. Returns
    (up_line, up_break, dn_line, dn_break) as numpy arrays."""
    n = len(close)
    left = right = int(pivot_window)
    up_line = np.full(n, np.nan)
    up_break = np.zeros(n, dtype=bool)
    dn_line = np.full(n, np.nan)
    dn_break = np.zeros(n, dtype=bool)
    ph: list[tuple[int, float]] = []   # last two confirmed pivot highs
    pl: list[tuple[int, float]] = []   # last two confirmed pivot lows
    up_armed = dn_armed = False
    for i in range(n):
        # confirm the pivot whose right shoulder completes at bar i
        c = i - right
        if c >= left:
            seg_h = high[c - left:c + right + 1]
            mh = max(seg_h)
            if high[c] == mh and seg_h.count(mh) == 1:
                ph.append((c, high[c]))
                if len(ph) > 2:
                    ph.pop(0)
                up_armed = True
            seg_l = low[c - left:c + right + 1]
            ml = min(seg_l)
            if low[c] == ml and seg_l.count(ml) == 1:
                pl.append((c, low[c]))
                if len(pl) > 2:
                    pl.pop(0)
                dn_armed = True
        if up_armed and len(ph) == 2:
            (i1, h1), (i2, h2) = ph
            if h2 < h1 and i > i2:
                slope = (h2 - h1) / (i2 - i1)
                line = h2 + slope * (i - i2)
                up_line[i] = line
                if not np.isnan(up_line[i - 1]) and close[i] > line \
                        and close[i - 1] <= up_line[i - 1]:
                    up_break[i] = True
                    up_armed = False
            else:
                up_armed = False
        if dn_armed and len(pl) == 2:
            (i1, l1), (i2, l2) = pl
            if l2 > l1 and i > i2:
                slope = (l2 - l1) / (i2 - i1)
                line = l2 + slope * (i - i2)
                dn_line[i] = line
                if not np.isnan(dn_line[i - 1]) and close[i] < line \
                        and close[i - 1] >= dn_line[i - 1]:
                    dn_break[i] = True
                    dn_armed = False
            else:
                dn_armed = False
    return up_line, up_break, dn_line, dn_break


def trendline_upper_line(df, pivot_window=20):
    up_line, _, _, _ = _trendline_with_breaks(
        df["high"].tolist(), df["low"].tolist(), df["close"].tolist(),
        int(pivot_window))
    return pd.Series(up_line, index=df.index)


def trendline_upper_break(df, pivot_window=20):
    _, up_break, _, _ = _trendline_with_breaks(
        df["high"].tolist(), df["low"].tolist(), df["close"].tolist(),
        int(pivot_window))
    return pd.Series(up_break.astype(float), index=df.index)


def trendline_lower_line(df, pivot_window=20):
    _, _, dn_line, _ = _trendline_with_breaks(
        df["high"].tolist(), df["low"].tolist(), df["close"].tolist(),
        int(pivot_window))
    return pd.Series(dn_line, index=df.index)


def trendline_lower_break(df, pivot_window=20):
    _, _, _, dn_break = _trendline_with_breaks(
        df["high"].tolist(), df["low"].tolist(), df["close"].tolist(),
        int(pivot_window))
    return pd.Series(dn_break.astype(float), index=df.index)


# ── registry ──────────────────────────────────────────────────────────────────
# name -> (callable(df, **params) | callable(df) -> Series, params doc, needs)

SERIES: dict[str, callable] = {
    "sma": sma, "ema": ema, "momentum": momentum, "roc": roc,
    "drive_return": drive_return, "drive_baseline": drive_baseline,
    "drive_ratio": drive_ratio,
    "window_low": window_low, "window_high": window_high, "window_open": window_open,
    "window_mid": window_mid,
    "adx": adx,
    "bollinger_mid": bollinger_mid, "bollinger_upper": bollinger_upper,
    "bollinger_lower": bollinger_lower,
    "zscore": zscore, "dist_from_ma": dist_from_ma, "rsi": rsi,
    "atr": atr, "atr_norm_dev": atr_norm_dev, "kalman": kalman,
    "realized_vol": realized_vol, "vol_ratio": vol_ratio,
    "session_vwap": session_vwap, "anchored_vwap": anchored_vwap,
    "prev_session_high": prev_session_high, "prev_session_low": prev_session_low,
    "previous_day_high": previous_day_high, "previous_day_low": previous_day_low,
    "swing_high": swing_high, "swing_low": swing_low,
    "minute_of_day": minute_of_day, "day_of_week": day_of_week,
    "utc_minute_of_day": utc_minute_of_day, "atr_rank": atr_rank,
    "efficiency_ratio": efficiency_ratio,
    "nw_envelope_mid": nw_envelope_mid, "nw_envelope_upper": nw_envelope_upper,
    "nw_envelope_lower": nw_envelope_lower,
    "trendline_upper_line": trendline_upper_line,
    "trendline_upper_break": trendline_upper_break,
    "trendline_lower_line": trendline_lower_line,
    "trendline_lower_break": trendline_lower_break,
}

# series that may be referenced as a bare level in `swept_level_low`
LEVEL_SERIES = {"prev_session_high", "prev_session_low",
                "previous_day_high", "previous_day_low"}

EOD_ONLY_SERIES = {"poc", "vah", "val"}

PARAM_SPECS: dict[str, dict] = {
    "sma": {"n": {"type": "int", "default": 20, "min": 2}},
    "ema": {"span": {"type": "int", "default": 20, "min": 2}},
    "momentum": {"n": {"type": "int", "default": 14, "min": 1}},
    "roc": {"n": {"type": "int", "default": 14, "min": 1}},
    "drive_return": {"window": {"type": "int", "default": 60, "min": 2}},
    "drive_baseline": {
        "window": {"type": "int", "default": 60, "min": 2},
        "baseline_days": {"type": "int", "default": 20, "min": 5}},
    "drive_ratio": {
        "window": {"type": "int", "default": 60, "min": 2},
        "baseline_days": {"type": "int", "default": 20, "min": 5}},
    "window_low": {"window": {"type": "int", "default": 60, "min": 1}},
    "window_high": {"window": {"type": "int", "default": 60, "min": 1}},
    "window_open": {"window": {"type": "int", "default": 60, "min": 1}},
    "window_mid": {"window": {"type": "int", "default": 60, "min": 1}},
    "adx": {"n": {"type": "int", "default": 14, "min": 2}},
    "bollinger_mid": {"n": {"type": "int", "default": 20, "min": 2}, "k": {"type": "float", "default": 2.0, "min": 0.5}},
    "bollinger_upper": {"n": {"type": "int", "default": 20, "min": 2}, "k": {"type": "float", "default": 2.0, "min": 0.5}},
    "bollinger_lower": {"n": {"type": "int", "default": 20, "min": 2}, "k": {"type": "float", "default": 2.0, "min": 0.5}},
    "zscore": {"n": {"type": "int", "default": 20, "min": 2}},
    "dist_from_ma": {"n": {"type": "int", "default": 20, "min": 2}},
    "rsi": {"n": {"type": "int", "default": 14, "min": 2}},
    "atr": {"n": {"type": "int", "default": 14, "min": 1}},
    "atr_norm_dev": {"n": {"type": "int", "default": 20, "min": 2},
                     "atr_n": {"type": "int", "default": 14, "min": 1}},
    "kalman": {"q": {"type": "float", "default": 1e-5, "min": 1e-12},
               "r": {"type": "float", "default": 1e-2, "min": 1e-12}},
    "realized_vol": {"window": {"type": "int", "default": 60, "min": 2}},
    "vol_ratio": {"short": {"type": "int", "default": 15, "min": 2},
                  "long": {"type": "int", "default": 240, "min": 5}},
    "session_vwap": {},
    "anchored_vwap": {"anchor_min": {"type": "int", "default": 0, "min": 0}},
    "prev_session_high": {}, "prev_session_low": {},
    "previous_day_high": {}, "previous_day_low": {},
    "swing_high": {"lookback": {"type": "int", "default": 5, "min": 1},
                   "confirm": {"type": "int", "default": 1, "min": 1}},
    "swing_low": {"lookback": {"type": "int", "default": 5, "min": 1},
                  "confirm": {"type": "int", "default": 1, "min": 1}},
    "minute_of_day": {}, "day_of_week": {},
    "utc_minute_of_day": {},
    "atr_rank": {"n": {"type": "int", "default": 60, "min": 2},
                 "rank_window": {"type": "int", "default": 43200, "min": 10}},
    "efficiency_ratio": {"window": {"type": "int", "default": 240, "min": 2}},
    "nw_envelope_mid": {"lookback": {"type": "int", "default": 200, "min": 5},
                        "relative_weight": {"type": "float", "default": 8.0, "min": 0.5}},
    "nw_envelope_upper": {"lookback": {"type": "int", "default": 200, "min": 5},
                          "relative_weight": {"type": "float", "default": 8.0, "min": 0.5},
                          "mult": {"type": "float", "default": 2.0, "min": 0.1}},
    "nw_envelope_lower": {"lookback": {"type": "int", "default": 200, "min": 5},
                          "relative_weight": {"type": "float", "default": 8.0, "min": 0.5},
                          "mult": {"type": "float", "default": 2.0, "min": 0.1}},
    "trendline_upper_line": {"pivot_window": {"type": "int", "default": 20, "min": 2}},
    "trendline_upper_break": {"pivot_window": {"type": "int", "default": 20, "min": 2}},
    "trendline_lower_line": {"pivot_window": {"type": "int", "default": 20, "min": 2}},
    "trendline_lower_break": {"pivot_window": {"type": "int", "default": 20, "min": 2}},
}

INPUT_REQUIREMENTS: dict[str, str | None] = {
    "session_vwap": "volume (or an explicit typical-price fallback)",
    "anchored_vwap": "volume (or an explicit typical-price fallback)",
    "value_area": "volume",
}

DOCS: dict[str, str] = {
    "sma": "Simple moving average of close over n bars (causal rolling mean).",
    "ema": "Exponential moving average seeded from the first bar (adjust=False).",
    "momentum": "close_t − close_{t−n}: raw momentum over n completed bars.",
    "roc": "Percentage return over n completed bars.",
    "drive_return": "Return over the trailing window of completed bars ending at the decision bar (the drive).",
    "drive_baseline": "Trailing median |drive_return| over baseline_days of windows, shifted one window back — never includes the window being tested.",
    "drive_ratio": "|drive_return| / drive_baseline — the '×k of historical baseline' axis used for drive-magnitude thresholds.",
    "window_low": "Minimum low over the trailing window of completed bars (e.g. the drive's low).",
    "window_high": "Maximum high over the trailing window of completed bars.",
    "window_open": "Close at the start of the trailing window (the drive's range boundary).",
    "window_mid": "Midpoint of the trailing window's range — the 50%-retrace confirmation level.",
    "adx": "Wilder ADX (14 ORB-style) — trend strength; needs OHLC only.",
    "bollinger_mid": "Bollinger middle band (=SMA).",
    "bollinger_upper": "Upper Bollinger band (mean + k·σ).",
    "bollinger_lower": "Lower Bollinger band (mean − k·σ).",
    "zscore": "Rolling z-score of close vs its n-bar mean/σ (population σ).",
    "dist_from_ma": "(close − SMA) / SMA — fractional distance from the MA.",
    "rsi": "Wilder RSI over n bars. 0–100 scale; uses Wilder smoothing from bar 0.",
    "atr": "Average true range (Wilder window, SMA of TR).",
    "atr_norm_dev": "ATR-normalised deviation of close from its SMA.",
    "kalman": "Causal 1D constant-velocity Kalman filter on close (q = process, r = measurement noise).",
    "realized_vol": "Rolling std of per-bar log returns.",
    "vol_ratio": "Short-window realized vol / long-window realized vol. <1 = contraction (exhaustion), >1 = expansion.",
    "session_vwap": "Cumulative session VWAP from the first bar of each session; falls back to the cumulative hlc3 mean when the volume field is unusable (surfaced as a warning).",
    "anchored_vwap": "Session VWAP anchored at the first bar with minute-of-day ≥ anchor_min.",
    "prev_session_high": "High of the previous completed session.",
    "prev_session_low": "Low of the previous completed session.",
    "previous_day_high": "Alias of prev_session_high (daily construct).",
    "previous_day_low": "Alias of prev_session_low.",
    "swing_high": "Fractal swing high, level becomes readable `confirm` bars after the swing completes (lookahead-safe).",
    "swing_low": "Fractal swing low, lookahead-safe like swing_high.",
    "minute_of_day": "Minute-of-day of the bar in the session timezone (for time filters).",
    "utc_minute_of_day": "Minute-of-day of the bar in UTC — matches the USD accounting session tags (asian 00–07, london 07–13, new_york 13–21, late 21–24 UTC).",
    "atr_rank": "Causal percentile rank (0..1) of ATR(n) over the trailing rank_window bars inclusive of the current bar. High values = extreme-volatility entry bars.",
    "efficiency_ratio": "SIGNED Kaufman efficiency ratio over the trailing window bars: net close displacement divided by the path length. Positive = up-drift, negative = down-drift. Strictly causal.",
    "day_of_week": "Day of week (Mon=0) of the session date (for calendar filters).",
    "nw_envelope_mid": "Nadaraya-Watson kernel regression estimate of close (rational-quadratic kernel, causal trailing window — non-repainting).",
    "nw_envelope_upper": "Upper NW envelope band: estimate + mult × kernel-weighted MAE of positive errors over the trailing window.",
    "nw_envelope_lower": "Lower NW envelope band: estimate − mult × kernel-weighted MAE of negative errors over the trailing window.",
    "trendline_upper_line": "Descending resistance trendline projected from the last two confirmed pivot highs (pivot_window bars each side, causal). NaN while no active line.",
    "trendline_upper_break": "Boolean (1/0): close crossed above the projected descending trendline this bar; the line deactivates after its break.",
    "trendline_lower_line": "Ascending support trendline projected from the last two confirmed pivot lows (causal). NaN while no active line.",
    "trendline_lower_break": "Boolean (1/0): close crossed below the projected ascending support trendline this bar.",
}

# numbered instance aliases: the lab engine allows exactly one params-set per
# series name, so multi-instance families (e.g. two envelope multipliers in one
# run) reference these aliases — identical behavior and params to the base.
for _n in (1, 2, 3, 4):
    for _base in ("nw_envelope_mid", "nw_envelope_upper", "nw_envelope_lower",
                  "trendline_upper_line", "trendline_upper_break",
                  "trendline_lower_line", "trendline_lower_break"):
        _alias = f"{_base}_{_n}"
        SERIES[_alias] = SERIES[_base]
        PARAM_SPECS[_alias] = PARAM_SPECS[_base]
        DOCS[_alias] = DOCS[_base]


def compute_series(name: str, df: pd.DataFrame, params: dict | None = None) -> pd.Series:
    fn = SERIES[name]
    params = params or {}
    defaults = PARAM_SPECS.get(name, {})
    clean = {}
    for k, spec in defaults.items():
        v = params.get(k, spec["default"])
        if spec["type"] == "int":
            v = int(v)
        elif spec["type"] == "float":
            v = float(v)
        clean[k] = v
    extra = {k: v for k, v in params.items() if k not in defaults}
    if extra:
        raise ValueError(f"Unknown parameters for indicator '{name}': {sorted(extra)}")
    return fn(df, **clean)


def used_volume(series_usage: set[str]) -> bool:
    keys = ("vwap", "value_area", "poc", "vah", "val")
    return any(k in name for name in series_usage for k in keys)


RAW_SERIES: dict[str, str] = {
    "close": "Raw close price of the completed bar (always available).",
    "open": "Raw open price (entry fills use the NEXT bar's open).",
    "high": "Raw high of the completed bar.",
    "low": "Raw low of the completed bar.",
    "volume": "Raw volume field (vendor/MT5 tick volume — not signed exchange volume).",
}
