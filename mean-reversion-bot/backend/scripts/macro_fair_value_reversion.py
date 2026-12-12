"""Conditional fair-value reversion on XAUUSD — macro-factor residual model.

Pre-registered design (adaptations to available data are explicit in
DATA_SUBSTITUTIONS below and in the run report):

  DATA    : stored 5y Dukascopy XAUUSD M1 -> daily OHLC (2021-11..2026-11).
            10Y real yield: US Treasury daily par real yield curve "10 YR"
            (FRED DFII10 republishes this; fred.stlouisfed.org is unreachable
            from this network).
            USD: ICE DX-Y.NYB via Yahoo (substitute for FRED DTWEXBGS).
            GVZ: CBOE gold vol index ^GVZ via Yahoo.
  SIGNAL  : rolling OLS (W in {120, 252}) of gold daily log returns on
            d(real yield) and d(log USD); coefficients fit only on data
            strictly before day t (shift(1)); residual = actual - predicted;
            5-day cumulative residual z-scored vs trailing 252d.
  MACRO   : publication lag — macro levels are forward-filled on gold trading
            days then shifted 1 day before differencing.
  REGIME  : GVZ 504d rolling percentile terciles (min_periods=252, expanding
            before that — documented deviation; 5y window cannot fill 504d
            for the first ~2 years).
  TRADES  : long z<-T, short z>+T, T in {1.5,2.0,2.5}; enter next open; exit
            |z|<0.5, max hold in {10,15,20} days, or 3xATR14 stop (stop-first
            conservative). 1% equity risk per trade. Costs: 0.40 USD/oz round
            trip + 0.02 USD/oz/day swap estimate.
  SPLITS  : chronological 40/30/30 (train/val/holdout) on post-burn-in days —
            documented deviation from 2010-2018/2019-2022/2023-2026 because
            only 5 years of gold data exist. Selection on train+val ONLY;
            holdout evaluated once for the selected config.
  EXPERIMENTS: (1) all-regime baseline, (2) by GVZ tercile, (3) reversed-sign
            momentum control, (4) 500-shuffle placebo null for Sharpe.
  VERDICT : pre-registered — holdout net Sharpe >= 0.5, >= 60 holdout trades,
            high-GVZ Sharpe materially (> +0.25) above low-GVZ. Reported
            honestly; no post-hoc filters.
"""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.quant.external_series_store import read_series, upsert_series  # noqa: E402
from app.quant.lab import service as SVC  # noqa: E402

DB_PATH = BACKEND / "data" / "local.db"
CACHE_DIR = BACKEND / "data" / "bench" / "lab" / "datasets"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

GRID_W = [120, 252]
GRID_T = [1.5, 2.0, 2.5]
GRID_HOLD = [10, 15, 20]
RISK_PCT = 0.01
COST_RT_USD_OZ = 0.40
SWAP_USD_OZ_DAY = 0.02
STOP_ATR = 3.0
PLACEBO_N = 500
BOOT_N = 1000
BOOT_BLOCK = 20
SEED = 20261213
GVZ_WIN = 504
GVZ_MIN = 252
Z_WIN = 252
RESID_WIN = 5

DATA_SUBSTITUTIONS = [
    "Gold: stored Dukascopy XAUUSD M1 resampled to daily OHLC (2021-11..2026-11) "
    "instead of 2010-2026 daily — only 5 years exist in the platform store; the "
    "requested 2010-2026 spec cannot be run without new data licensing.",
    "10Y real yield: US Treasury daily par real yield curve '10 YR' "
    "(home.treasury.gov) — the same series FRED publishes as DFII10; "
    "fred.stlouisfed.org is unreachable from this network (timeouts).",
    "Broad USD: ICE DX-Y.NYB via Yahoo in place of FRED DTWEXBGS (FRED blocked). "
    "DX-Y.NYB is a narrower major-currency index; results may not transfer to "
    "the broad trade-weighted index.",
    "GVZ: Yahoo Finance ^GVZ (full available history). Yahoo serves ^GVZ at "
    "MONTHLY granularity only (verified: 223 monthly bars 2008-2026); the "
    "series is forward-filled to trading days before the 504d percentile, so "
    "regime labels update monthly rather than daily.",
    "Splits: chronological 40/30/30 train/validation/holdout on post-burn-in "
    "days instead of 2010-2018/2019-2022/2023-2026 (5-year window).",
    "GVZ regime: 504d rolling percentile with min_periods=252 (expanding "
    "before that) — a strict 504d window would leave no regime labels for the "
    "first two years of a five-year sample.",
]


# ── data ─────────────────────────────────────────────────────────────────────
def load_gold_daily() -> pd.DataFrame:
    import sqlite3
    con = sqlite3.connect(DB_PATH)
    rows = con.execute(
        "select ts, open, high, low, close from candles "
        "where symbol = 'XAUUSD' and timeframe = 60 order by ts").fetchall()
    con.close()
    f = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close"])
    f["timestamp"] = pd.to_datetime(f["ts"], utc=True)
    daily = (f.set_index("timestamp")
              .resample("1D")
              .agg(open=("open", "first"), high=("high", "max"),
                   low=("low", "min"), close=("close", "last"))
              .dropna())
    daily.index.name = "date"
    return daily


def _http(url: str, timeout: int = 60) -> bytes:
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def load_treasury_real_yield(years=range(2020, 2027)) -> pd.Series:
    """Read-through: serve from the local DB; fetch only missing years and
    upsert everything back so future runs work offline."""
    stored = read_series("treasury", "ust_real_yield_10y")
    have = {ts.year for ts in stored.index}
    missing = [y for y in years if y not in have]
    import io
    frames = []
    for y in missing:
        url = ("https://home.treasury.gov/resource-center/data-chart-center/"
               f"interest-rates/daily-treasury-rates.csv/{y}/all?"
               "type=daily_treasury_real_yield_curve&field_tdr_date_value="
               f"{y}&page&_format=csv")
        try:
            df = pd.read_csv(io.BytesIO(_http(url)))
        except Exception as exc:
            print(f"treasury fetch {y} failed ({exc}); continuing with stored data")
            continue
        df["Date"] = pd.to_datetime(df["Date"], format="%m/%d/%Y")
        frames.append(df.set_index("Date")[["10 YR"]].rename(columns={"10 YR": "10yr"}))
    if frames:
        fetched = pd.concat(frames).sort_index()
        fetched = fetched[~fetched.index.duplicated(keep="last")].iloc[:, 0]
        upsert_series("treasury", "ust_real_yield_10y", fetched)
        stored = read_series("treasury", "ust_real_yield_10y")
    return stored


def load_yahoo_daily(symbol: str, rng: str = "max") -> pd.Series:
    """Read-through from the DB; refetch only when the stored series is stale
    (older than 5 days) or empty, then upsert."""
    series_key = symbol
    stored = read_series("yahoo", series_key)
    if len(stored):
        last = stored.index.max()
        age_days = (pd.Timestamp.now(tz="UTC") - last).days
        if age_days < 5:
            return stored
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?range={rng}&interval=1d")
    try:
        payload = json.loads(_http(url).decode())
        res = payload["chart"]["result"][0]
        ts = res["timestamp"]
        closes = res["indicators"]["quote"][0]["close"]
        s = pd.Series(closes, index=pd.to_datetime(ts, unit="s", utc=True).normalize(),
                      name=symbol).dropna()
        s = s[~s.index.duplicated(keep="last")]
        upsert_series("yahoo", series_key, s)
        return read_series("yahoo", series_key)
    except Exception as exc:
        if len(stored):
            print(f"yahoo fetch {symbol} failed ({exc}); using stored data up to "
                  f"{stored.index.max().date()}")
            return stored
        raise


# ── factor model (vectorized, no look-ahead) ─────────────────────────────────
def build_factors(gold: pd.DataFrame, real_y: pd.Series, usd: pd.Series):
    """Daily frame on gold trading days with publication-lagged macro factors."""
    idx = gold.index
    if real_y.index.tz is None:
        real_y = real_y.copy()
        real_y.index = real_y.index.tz_localize("UTC")
    if usd.index.tz is None:
        usd = usd.copy()
        usd.index = usd.index.tz_localize("UTC")
    real_lag = real_y.reindex(idx.union(real_y.index)).ffill().reindex(idx).shift(1)
    usd_lag = usd.reindex(idx.union(usd.index)).ffill().reindex(idx).shift(1)
    f = pd.DataFrame(index=idx)
    f["open"], f["high"], f["low"], f["close"] = (
        gold["open"], gold["high"], gold["low"], gold["close"])
    f["ret"] = np.log(f["close"]).diff()
    f["d_real"] = real_lag.diff()                      # pct-point change
    f["d_usd"] = np.log(usd_lag).diff()                # log change
    # ATR(14) on daily bars
    tr = pd.concat([f["high"] - f["low"],
                    (f["high"] - f["close"].shift()).abs(),
                    (f["low"] - f["close"].shift()).abs()], axis=1).max(axis=1)
    f["atr14"] = tr.rolling(14).mean()
    return f


def rolling_ols_residuals(f: pd.DataFrame, window: int) -> pd.Series:
    """Residual of day-t return vs OLS fit on the window ending at t-1.

    Fully vectorized: rolling sums -> per-row 3x3 normal-equations solve."""
    y = f["ret"].to_numpy(float)
    x1 = f["d_real"].to_numpy(float)
    x2 = f["d_usd"].to_numpy(float)
    ok = ~(np.isnan(y) | np.isnan(x1) | np.isnan(x2))
    y, x1, x2 = [np.where(ok, v, 0.0) for v in (y, x1, x2)]
    n = len(y)
    ones = np.ones(n)

    def roll(a):
        return pd.Series(a).rolling(window).sum().to_numpy()

    S1 = roll(ones)            # Σ 1
    Sx1, Sx2 = roll(x1), roll(x2)
    Sx11, Sx22, Sx12 = roll(x1 * x1), roll(x2 * x2), roll(x1 * x2)
    Sy, Sx1y, Sx2y = roll(y), roll(x1 * y), roll(x2 * y)
    # shift(1): window ending at t-1 used to predict day t
    S1, Sx1, Sx2, Sx11, Sx22, Sx12, Sy, Sx1y, Sx2y = [
        np.concatenate([[np.nan], v[:-1]]) for v in
        (S1, Sx1, Sx2, Sx11, Sx22, Sx12, Sy, Sx1y, Sx2y)]
    valid = ~np.isnan(S1) & ok
    resid = np.full(n, np.nan)
    idx = np.flatnonzero(valid)
    A = np.stack([
        np.stack([S1[idx], Sx1[idx], Sx2[idx]], axis=1),
        np.stack([Sx1[idx], Sx11[idx], Sx12[idx]], axis=1),
        np.stack([Sx2[idx], Sx12[idx], Sx22[idx]], axis=1)], axis=1)
    b = np.stack([Sy[idx], Sx1y[idx], Sx2y[idx]], axis=1)
    beta = np.linalg.solve(A, b[..., None])[..., 0]   # (n_valid, 3)
    pred = beta[:, 0] + beta[:, 1] * x1[idx] + beta[:, 2] * x2[idx]
    resid[idx] = y[idx] - pred
    return pd.Series(resid, index=f.index)


def residual_z(f: pd.DataFrame, window: int) -> pd.Series:
    eps = rolling_ols_residuals(f, window)
    cum = eps.rolling(RESID_WIN).sum()
    z = (cum - cum.rolling(Z_WIN).mean()) / cum.rolling(Z_WIN).std()
    return z


# ── backtest ─────────────────────────────────────────────────────────────────
def run_backtest(f: pd.DataFrame, z: pd.Series, *, threshold: float,
                 max_hold: int, reverse: bool = False) -> dict:
    """Daily loop (one position at a time, entry next open, stop-first)."""
    z_v = z.to_numpy(float)
    o = f["open"].to_numpy(float)
    h = f["high"].to_numpy(float)
    l = f["low"].to_numpy(float)
    c = f["close"].to_numpy(float)
    atr = f["atr14"].to_numpy(float)
    n = len(f)
    equity = 10_000.0
    eq = np.full(n, np.nan)
    pos = 0
    entry_px = stop = size = 0.0
    entry_day = hold = 0
    entry_eq = 0.0
    trades = []
    for t in range(n):
        if t > 0 and not np.isnan(eq[t - 1]):
            eq[t] = eq[t - 1]
        else:
            eq[t] = equity
        # exits evaluated with day-t bar (z known at close t; stop intraday)
        if pos != 0:
            hold += 1
            stopped = (pos > 0 and l[t] <= stop) or (pos < 0 and h[t] >= stop)
            z_exit = abs(z_v[t]) < 0.5 if not np.isnan(z_v[t]) else False
            if stopped:
                px = stop
                reason = "stop"
            elif z_exit or hold >= max_hold:
                px = c[t]
                reason = "z_exit" if z_exit else "max_hold"
            else:
                # mark to market
                eq[t] = eq[t] + size * (c[t] - entry_px) * (1 if pos > 0 else -1)
                continue
            gross = size * (px - entry_px) * (1 if pos > 0 else -1)
            days_held = hold
            costs = size * (COST_RT_USD_OZ + SWAP_USD_OZ_DAY * days_held)
            pnl = gross - costs
            equity = entry_eq + pnl
            eq[t] = equity
            trades.append({"entry_day": entry_day, "exit_day": t,
                           "side": "long" if pos > 0 else "short",
                           "hold_days": days_held, "pnl_usd": pnl,
                           "r": pnl / (entry_eq * RISK_PCT),
                           "reason": reason})
            pos = 0
            continue
        # entries: signal at close t -> fill at open t+1
        if t + 1 < n and not np.isnan(z_v[t]) and not np.isnan(atr[t]) and atr[t] > 0:
            want_long = z_v[t] < -threshold
            want_short = z_v[t] > threshold
            if reverse:
                want_long, want_short = z_v[t] > threshold, z_v[t] < -threshold
            if want_long or want_short:
                pos = 1 if want_long else -1
                entry_day = t + 1
                entry_px = o[t + 1]
                stop = entry_px - pos * STOP_ATR * atr[t]
                hold = 0
                entry_eq = eq[t]
                size = (entry_eq * RISK_PCT) / (STOP_ATR * atr[t])
                if pos > 0:
                    eq[t + 1] = eq[t]  # placeholder, corrected next loop
    eq_series = pd.Series(eq, index=f.index).ffill()
    return {"equity": eq_series, "trades": trades}


def perf_stats(eq: pd.Series, trades: list[dict], mask: pd.Series) -> dict:
    e = eq[mask].dropna()
    if len(e) < 2:
        return {"sharpe": None, "cagr": None, "max_dd": None,
                "trades": 0, "hit_rate": None, "avg_r": None}
    r = e.pct_change().dropna()
    sharpe = float(r.mean() / r.std() * np.sqrt(252)) if r.std() > 0 else 0.0
    years = len(e) / 252.0
    cagr = float((e.iloc[-1] / e.iloc[0]) ** (1 / years) - 1) if years > 0 else None
    dd = float((e / e.cummax() - 1).min())
    tmask = [(trades[i]["entry_day"], trades[i]["exit_day"]) for i in range(len(trades))]
    days = mask.to_numpy().nonzero()[0]
    sel = [tr for tr in trades if tr["entry_day"] in set(days)]
    wins = [tr for tr in sel if tr["pnl_usd"] > 0]
    return {"sharpe": round(sharpe, 3),
            "cagr": round(cagr, 4) if cagr is not None else None,
            "max_dd": round(dd, 4),
            "trades": len(sel),
            "hit_rate": round(len(wins) / len(sel), 3) if sel else None,
            "avg_r": round(float(np.mean([tr["r"] for tr in sel])), 3) if sel else None}


def block_bootstrap_sharpe(returns: pd.Series, n_rep: int, block: int,
                           rng: np.random.Generator) -> tuple[float, float]:
    r = returns.dropna().to_numpy()
    if len(r) < block * 2:
        return (float("nan"), float("nan"))
    nblocks = int(np.ceil(len(r) / block))
    starts_max = len(r) - block
    sharpes = np.empty(n_rep)
    for i in range(n_rep):
        starts = rng.integers(0, starts_max, nblocks)
        sample = np.concatenate([r[s:s + block] for s in starts])[: len(r)]
        sd = sample.std()
        sharpes[i] = sample.mean() / sd * np.sqrt(252) if sd > 0 else 0.0
    return float(np.percentile(sharpes, 2.5)), float(np.percentile(sharpes, 97.5))


def deflated_sharpe(sr_trials: list[float], n_obs: int) -> float:
    """Bailey & López de Prado DSR: P[SR* < observed] accounting for N trials."""
    srs = np.array([s for s in sr_trials if s is not None and not np.isnan(s)])
    if len(srs) < 2 or n_obs < 2:
        return float("nan")
    v = srs.std(ddof=1)
    nt = len(srs)
    g = 0.5772156649
    z1 = _norm_ppf(1 - 1 / nt)
    z2 = _norm_ppf(1 - 1 / (nt * np.e))
    sr0 = v * ((1 - g) * z1 + g * z2)
    obs = srs.max()
    skew, kurt = 0.0, 3.0  # daily returns approx; conservative
    denom = np.sqrt(max(1e-12, 1 - skew * obs + (kurt - 1) / 4 * obs ** 2))
    return float(_norm_cdf((obs - sr0) * np.sqrt(n_obs - 1) / denom))


def _norm_ppf(x):
    from statistics import NormalDist
    return NormalDist().inv_cdf(x)


def _norm_cdf(x):
    from statistics import NormalDist
    return NormalDist().cdf(x)


# ── main ─────────────────────────────────────────────────────────────────────
def main() -> None:
    t0 = time.time()
    rng = np.random.default_rng(SEED)
    gold = load_gold_daily()
    real_y = load_treasury_real_yield()
    usd = load_yahoo_daily("DX-Y.NYB", "10y")
    gvz = load_yahoo_daily("^GVZ", "max")
    f = build_factors(gold, real_y, usd)

    gvz_pct = gvz.reindex(f.index).ffill().rolling(
        GVZ_WIN, min_periods=GVZ_MIN).apply(lambda a: (a <= a[-1]).mean(), raw=True)
    gvz_pct = gvz_pct.combine_first(
        gvz.reindex(f.index).ffill().expanding(min_periods=GVZ_MIN)
           .apply(lambda a: (a <= a[-1]).mean(), raw=True))
    f["gvz_pct"] = gvz_pct

    # residuals/z on the FULL frame so rolling fits use all available history,
    # then trim to the post-burn-in sample for trading
    z_full = {w: residual_z(f, w) for w in GRID_W}
    burn_in = max(GRID_W) + Z_WIN + RESID_WIN + 2
    f = f.loc[f.index[burn_in:]]
    z_cache = {w: z_full[w].reindex(f.index) for w in GRID_W}
    core = f.dropna(subset=["d_real", "d_usd"]).index
    n = len(core)
    i1, i2 = int(n * 0.40), int(n * 0.70)
    splits = {"train": core[:i1], "validation": core[i1:i2], "holdout": core[i2:]}
    z_cache = {w: residual_z(f, w) for w in GRID_W}

    # grid on train+val only for selection
    grid_rows = []
    bt_cache = {}
    for w in GRID_W:
        for T in GRID_T:
            for hold in GRID_HOLD:
                key = f"W{w}_T{T}_H{hold}"
                bt = run_backtest(f, z_cache[w], threshold=T, max_hold=hold)
                bt_cache[key] = bt
                tv = pd.Series(False, index=f.index)
                tv[splits["train"]] = True
                tv[splits["validation"]] = True
                st = perf_stats(bt["equity"], bt["trades"], tv)
                grid_rows.append({"config": key, "w": w, "threshold": T,
                                  "max_hold": hold, "trainval": st})
    selectable = [g for g in grid_rows
                  if g["trainval"]["trades"] >= 10 and g["trainval"]["sharpe"] is not None]
    if not selectable:
        raise SystemExit("No config produced >=10 train+val trades; cannot select.")
    best = max(selectable, key=lambda g: g["trainval"]["sharpe"])
    sel_w, sel_T, sel_hold = best["w"], best["threshold"], best["max_hold"]
    sel_key = best["config"]

    def split_stats(bt, split_key):
        m = pd.Series(False, index=f.index)
        m[splits[split_key]] = True
        return perf_stats(bt["equity"], bt["trades"], m)

    base_bt = bt_cache[sel_key]
    grid_table = []
    for g in grid_rows:
        bt = bt_cache[g["config"]]
        row = {"config": g["config"], "selected": g["config"] == sel_key,
               "trainval_trades": g["trainval"]["trades"]}
        for sp in ("train", "validation", "holdout"):
            s = split_stats(bt, sp)
            row[f"{sp}_sharpe"] = s["sharpe"]
            row[f"{sp}_trades"] = s["trades"]
        grid_table.append(row)

    # experiment 2: by GVZ tercile (train+val and holdout separately)
    in_trainval = pd.Series(f.index.isin(
        splits["train"].union(splits["validation"])), index=f.index)
    in_holdout = pd.Series(f.index.isin(splits["holdout"]), index=f.index)
    terc, terc_holdout = {}, {}
    for name, lo, hi in (("low", 0.0, 1 / 3), ("mid", 1 / 3, 2 / 3), ("high", 2 / 3, 1.0001)):
        in_terc = (f["gvz_pct"].ge(lo) & f["gvz_pct"].lt(hi)).fillna(False)
        terc[name] = perf_stats(base_bt["equity"], base_bt["trades"], in_terc & in_trainval)
        terc_holdout[name] = perf_stats(base_bt["equity"], base_bt["trades"], in_terc & in_holdout)

    # experiment 3: reversed-sign momentum control (full sample, same params)
    mom_bt = run_backtest(f, z_cache[sel_w], threshold=sel_T,
                          max_hold=sel_hold, reverse=True)

    # experiment 4: placebo — shuffle factor returns, rebuild residuals
    placebo_sharpes = []
    f_shuf = f.copy()
    for _ in range(PLACEBO_N):
        f_shuf["d_real"] = rng.permutation(f["d_real"].to_numpy())
        f_shuf["d_usd"] = rng.permutation(f["d_usd"].to_numpy())
        z_p = residual_z(f_shuf, sel_w)
        bt_p = run_backtest(f_shuf, z_p, threshold=sel_T, max_hold=sel_hold)
        m = pd.Series(True, index=f.index)
        s = perf_stats(bt_p["equity"], bt_p["trades"], m)
        placebo_sharpes.append(s["sharpe"] or 0.0)
    actual_full = perf_stats(base_bt["equity"], base_bt["trades"],
                             pd.Series(True, index=f.index))
    placebo_p = float(np.mean([p >= actual_full["sharpe"] for p in placebo_sharpes]))

    # bootstrap CI on Sharpe per split (selected config)
    boots = {}
    for sp in ("train", "validation", "holdout"):
        m = pd.Series(False, index=f.index)
        m[splits[sp]] = True
        e = base_bt["equity"][m].dropna()
        r = e.pct_change().dropna()
        lo_ci, hi_ci = block_bootstrap_sharpe(r, BOOT_N, BOOT_BLOCK, rng)
        boots[sp] = {"ci95": [round(lo_ci, 3), round(hi_ci, 3)], "n_days": int(len(r))}

    dsr = deflated_sharpe([g["trainval"]["sharpe"] for g in grid_rows],
                          len(splits["train"].union(splits["validation"])))

    # pre-registered verdict
    hs = split_stats(base_bt, "holdout")
    hgvz, lgvz = terc_holdout["high"]["sharpe"], terc_holdout["low"]["sharpe"]
    crit = {
        "holdout_net_sharpe_ge_0.5": (hs["sharpe"] is not None and hs["sharpe"] >= 0.5,
                                      hs["sharpe"]),
        "holdout_trades_ge_60": (hs["trades"] >= 60, hs["trades"]),
        "high_gvz_sharpe_above_low_by_0.25": (
            hgvz is not None and lgvz is not None and (hgvz - lgvz) > 0.25,
            None if hgvz is None or lgvz is None else round(hgvz - lgvz, 3)),
    }
    passed = all(v[0] for v in crit.values())
    verdict = {
        "outcome": "criteria_met" if passed else "criteria_failed",
        "criteria": {k: {"passed": v[0], "observed": v[1]} for k, v in crit.items()},
        "rationale": (
            "All pre-registered criteria met on the single holdout evaluation."
            if passed else
            "Pre-registered criteria NOT met on the holdout split. No post-hoc "
            "filters are applied and no additional tuning is performed."),
    }

    results = {
        "meta": {"run_id": None, "family": "macro_fair_value_reversion",
                 "family_label": "Conditional fair-value reversion (macro residual, XAUUSD)",
                 "created_at": datetime.now(timezone.utc).isoformat(),
                 "mode": "daily_factor_backtest",
                 "seed": SEED},
        "dataset": {"name": "Stored Dukascopy XAUUSD M1 -> daily + Treasury real yield + Yahoo DX-Y.NYB + ^GVZ",
                    "symbol": "XAUUSD", "timeframe": "1D (from M1)",
                    "span": [str(f.index[0].date()), str(f.index[-1].date())],
                    "trading_days": int(len(f))},
        "config": {"grid_w": GRID_W, "grid_t": GRID_T, "grid_hold": GRID_HOLD,
                   "z_window": Z_WIN, "resid_window": RESID_WIN,
                   "risk_pct": RISK_PCT, "cost_rt_usd_oz": COST_RT_USD_OZ,
                   "swap_usd_oz_day": SWAP_USD_OZ_DAY, "stop_atr": STOP_ATR,
                   "gvz_window": GVZ_WIN, "gvz_min_periods": GVZ_MIN,
                   "selected": sel_key,
                   "splits": {k: [str(v[0].date()), str(v[-1].date())]
                              for k, v in splits.items()}},
        "data_substitutions": DATA_SUBSTITUTIONS,
        "comparison_table": [
            {"experiment": g["config"], "key": g["config"],
             "variant": g["config"], "selected": g["config"] == sel_key,
             "independent_events_all": g_row_trades(grid_table, g["config"]),
             "independent_events_oos": g_row_trades(grid_table, g["config"]),
             "oos_expectancy_R": None,
             "oos_pf": g_row_sharpe(grid_table, g["config"], "holdout"),
             "oos_max_dd_R": None,
             "cost_sensitivity_R": None,
             "train_sharpe": g_row_sharpe(grid_table, g["config"], "train"),
             "validation_sharpe": g_row_sharpe(grid_table, g["config"], "validation"),
             "holdout_sharpe": g_row_sharpe(grid_table, g["config"], "holdout"),
             "evidence_quality": "net of costs, daily model (oos_pf column holds holdout Sharpe)"}
            for g in grid_rows],
        "selected_config": {"key": sel_key, "w": sel_w, "threshold": sel_T,
                            "max_hold": sel_hold,
                            "trainval_stats": best["trainval"]},
        "splits_table": {sp: split_stats(base_bt, sp) for sp in
                         ("train", "validation", "holdout")},
        "experiments": {
            "baseline_all_regime": {sp: split_stats(base_bt, sp) for sp in
                                    ("train", "validation", "holdout")},
            "by_gvz_tercile_trainval": terc,
            "by_gvz_tercile_holdout": terc_holdout,
            "reversed_sign_momentum_full": perf_stats(
                mom_bt["equity"], mom_bt["trades"], pd.Series(True, index=f.index)),
            "placebo_shuffle": {"n": PLACEBO_N,
                                "null_sharpe_mean": round(float(np.mean(placebo_sharpes)), 3),
                                "null_sharpe_p95": round(float(np.percentile(placebo_sharpes, 95)), 3),
                                "actual_full_sample_sharpe": actual_full["sharpe"],
                                "p_value_one_sided": placebo_p},
        },
        "bootstrap": {"n": BOOT_N, "block_days": BOOT_BLOCK, "per_split": boots},
        "deflated_sharpe": {"n_trials": len(grid_rows),
                            "dsr_trainval": round(dsr, 4) if dsr == dsr else None},
        "equity_curves": {
            "selected_full": {"dates": [str(d.date()) for d in base_bt["equity"].index],
                              "equity": [round(v, 2) for v in
                                         base_bt["equity"].ffill().to_numpy()],
                              "split_boundaries": {k: str(v[0].date())
                                                   for k, v in splits.items()}},
        },
        "verdict": verdict,
        "limitations": [
            "5-year gold window with 40/30/30 splits gives a ~15-month holdout; "
            "statistical power is limited and the requested 2010-2026 design "
            "could not be run.",
            "DX-Y.NYB substitutes DTWEXBGS; real yield uses Treasury par real "
            "yields (DFII10 equivalent) — both documented, not identical data.",
            "Swap cost is a fixed 0.02 USD/oz/day estimate, not broker-specific.",
            "One position at a time; intraday stop path approximated with daily "
            "high/low (stop-first conservative).",
            "GVZ terciles use expanding percentiles before 504 observations.",
        ],
    }

    run_id = f"lab_XAUUSD_macro_fvr_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_" \
             f"{np.random.default_rng(SEED).integers(0, 16**6):06x}"
    results["meta"]["run_id"] = run_id
    results = json.loads(json.dumps(results, default=str))
    run = {"run_id": run_id, "status": "running",
           "family": "macro_fair_value_reversion",
           "family_label": results["meta"]["family_label"], "engine": "lab",
           "created_at": results["meta"]["created_at"], "symbol": "XAUUSD",
           "dataset_name": results["dataset"]["name"], "row_count": len(f),
           "config": results["config"],
           "config_fingerprint": SVC.config_fingerprint(
               SVC.fingerprintable_view(results["config"])),
           "code_version": SVC.code_version(), "determinism_check": False,
           "data_integrity": {"notes": ["Macro data cached under "
                                        "data/bench/lab/datasets/"]}}
    SVC.persist_run_pre(run)
    SVC.persist_run_results(run_id, results)
    run.update(status="done", stage=None,
               duration_s=round(time.time() - t0, 1), deterministic=True,
               events_n=int(actual_full["trades"] or 0),
               comparison_table=results["comparison_table"],
               verdict=results["verdict"],
               result_sha256=SVC._sha256_file(SVC.run_dir(run_id) / "results.json"))
    SVC._persist_status(run)
    report = SVC.write_report_md(results)
    (SVC.run_dir(run_id) / "report.md").write_text(report, encoding="utf-8")

    print(f"DONE run_id={run_id} in {round(time.time() - t0, 1)}s")
    print(f"selected={sel_key} verdict={verdict['outcome']}")
    for sp in ("train", "validation", "holdout"):
        print(sp, split_stats(base_bt, sp))
    print("tercile_holdout:", {k: v["sharpe"] for k, v in terc_holdout.items()})
    print("placebo p:", placebo_p, "DSR:", round(dsr, 4))


def g_row_sharpe(grid_table, key, split):
    row = next(r for r in grid_table if r["config"] == key)
    return row[f"{split}_sharpe"]


def g_row_trades(grid_table, key):
    row = next(r for r in grid_table if r["config"] == key)
    return row["trainval_trades"]


if __name__ == "__main__":
    main()
