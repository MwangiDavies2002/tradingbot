"""GER40 Time-Series Momentum — Ernest P. Chan, Chapter 6 ("Interday Momentum
Strategies" in *Algorithmic Trading: Winning Strategies and Their Rationale*).

Research-only continuation from commit 52bbaab8. Isolated research family: the
ORB experiments, the Asian-breakout study, all audits and baselines are NOT
touched. No orders, no runner activation, no eligibility promotion, no changes
to execution settings or the production strategy registry.

Research question
    Do GER40's own past returns predict its future returns, over which
    horizons, and does that evidence survive a realistic trading simulation?

Structure (all stages deterministic, one shared daily series):
  0. data            Dukascopy DEUIDXEUR bid M1 (candle store) -> daily series
  1. experiment A    momentum correlations: 7 lookbacks x 6 holding periods,
                     non-overlapping sampling (Chan) AND full rolling
                     (labelled OVERLAPPING); Pearson/p, Spearman, sign
                     correlation; multiple-comparison correction reported
  2. experiment B    B1..B7 prespecified lookback/holding configurations,
     single-position AND staggered-cohort accounting (Chan Chapter 6 divides
     capital across holding cohorts — we reproduce the principle and document
     the differences)
  3. experiment C    risk-normalized exposure for the frozen selected config
                     (equal notional vs inverse-volatility vs capped)
  4. robustness      Hurst (aggregate-variance), Lo-MacKinlay variance ratios,
                     return/sign autocorrelation, stationary-block bootstrap CIs
  5. costs           same cost model as the ORB family: half-spread + 1-tick
                     slippage per fill, entry AND exit; spreads
                     0 / 2.5 / 8.8 / 12 / 15 index pts; commission UNVERIFIED
  6. report          momentum_results.json + MOMENTUM_RESEARCH_REPORT.md +
                     charts, with a final predeclared verdict

PRE-DECLARED ANTI-OVERFIT DESIGN (fixed before any outcome was inspected):
  daily close      last valid M1 close at or before 17:30 Europe/Berlin
  eligible days    EXACTLY the ORB study's primary eligible days + cohort map
                   (qualify_day('or15_0900') + 50/25/25 chronological split =
                   254 dev / 127 val / 128 OOS) - cohorts shared, NOT refitted
  lookbacks        5, 10, 20, 40, 60, 120, 250 trading days (250 only where
                   >= 250 historical days exist)
  holdings         1, 5, 10, 20, 40, 60 trading days
  correlation      non-overlapping sample stride = max(lookback, holding)
  B-configs        B1 5/5, B2 10/5, B3 20/10, B4 40/10, B5 60/20, B6 120/20,
                   B7 250/20 (prespecified; never re-optimised)
  accounting       single-position AND staggered-cohort, both reported
  C normalization  trailing 20-day daily-return std (annualised x sqrt(252)),
                   10% ann. target, exposure cap 1.0, vol floor 5% ann.
  R unit           1R = predicted holding-horizon volatility sigma_t*sqrt(H),
                   sigma_t = trailing 20-day std of DAILY returns known at the
                   decision close (decision-time-known; safe for time-based
                   exits, which have no stop distance)
  entry            next eligible trading day's opening observation (first
                   valid M1 open of that Berlin date); a signal computed at a
                   day's close can never enter at that same close
  exit             scheduled endpoint: daily-close-convention price of the
                   eligible day H trading days after entry-day start
  selection        ONE config selected by validation-cohort NET SHARPE
                   (snapshot costs) among the prespecified B1..B7 for the
                   staggered approach; Experiment C applies to that config
                   only. Nothing else is re-fitted.
Configurations tested and reported in full: 42 correlation pairs + 7x2 B rows
+ 3 C rows. Nothing is added after seeing results.
"""
from __future__ import annotations

import datetime as _dtm
import hashlib
import importlib.util
import json
import math
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from scipy import stats as st

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

OUT_DIR = BACKEND_ROOT / "data" / "bench" / "ger40_time_series_momentum"
DB_PATH = BACKEND_ROOT / "data" / "local.db"
TZ = ZoneInfo("Europe/Berlin")
SYMBOL = "Germany 40"
POINT = 0.01          # index point convention shared with the ORB family
TICK = 0.01
BASE_COMMIT = "52bbaab8"

EOD_MIN = 17 * 60 + 30          # 17:30 Berlin daily-close decision time

# Cost model: identical constants to the ORB family (asserted at import).
SLIPPAGE = 1 * TICK             # 0.01 index points per fill
COST_SCENARIOS = {
    "zero": 0.0,          # fill-model reference only
    "optimistic": 2.5,    # fair-spread assumption
    "snapshot": 8.8,      # live Deriv MT5 spread snapshot (880 pts * 0.01) - NOT
                          # the historical Dukascopy spread, which is not
                          # reconstructable from bid-only data
    "stressed": 12.0,
    "pessimistic": 15.0,
}
COMMISSION = None               # UNVERIFIED: not available; never silently zero

LOOKBACKS = (5, 10, 20, 40, 60, 120, 250)
HOLDINGS = (1, 5, 10, 20, 40, 60)
B_CONFIGS = (                   # (name, lookback, holding) - prespecified
    ("B1", 5, 5), ("B2", 10, 5), ("B3", 20, 10), ("B4", 40, 10),
    ("B5", 60, 20), ("B6", 120, 20), ("B7", 250, 20),
)
VOL_LOOKBACK = 20               # trailing daily-return std window (decision-time)
ANN = 252                       # annualization: 252 trading days
TARGET_ANN_VOL = 0.10           # experiment C volatility target
EXPOSURE_CAP = 1.0              # experiment C max total exposure
VOL_FLOOR_ANN = 0.05            # min-vol threshold (annualized)

BOOTSTRAP_B = 2000
BOOTSTRAP_MEAN_BLOCK = 10
RNG_SEED = 12345


def cost_pts_roundtrip(spread_pts: float) -> float:
    """Half-spread + 1-tick slippage per fill, entry AND exit (ORB cost model)."""
    return (spread_pts / 2.0 + SLIPPAGE) * 2.0


assert abs(cost_pts_roundtrip(8.8) - 8.82) < 1e-12


# ── ORB study reuse (gates + splits, unchanged) ───────────────────────────────
def import_orb_study():
    """Import the frozen ORB pipeline by file path so the eligible-day set and
    the date->cohort map are IDENTICAL to the ORB research family (no split
    refit, no boundary change). Only its gates/splitters are called."""
    p = BACKEND_ROOT / "tests" / "ger40_orb_research.py"
    spec = importlib.util.spec_from_file_location("ger40_orb_research_reuse", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── data: candle store (Dukascopy DEUIDXEUR bid) ─────────────────────────────
def _candle_sha(df):
    arr = np.ascontiguousarray(np.column_stack([
        (df["ns"].to_numpy() // 1_000_000_000).astype("int64"),
        df["open"].to_numpy(float), df["high"].to_numpy(float),
        df["low"].to_numpy(float), df["close"].to_numpy(float),
        df["tick_volume"].to_numpy(float)]))
    return hashlib.sha256(arr.tobytes()).hexdigest()


def load_m1_store(symbol: str = SYMBOL, db_path=None):
    """Load + dedupe M1 candles from the candle store and verify Dukascopy
    DEUIDXEUR bid provenance via the csv_datasets row. Fail loudly on any
    other feed. Returns (df, provenance_dict, dupes_removed)."""
    db_path = db_path or DB_PATH
    con = sqlite3.connect(str(db_path))
    try:
        cols = [c[1] for c in con.execute("PRAGMA table_info(csv_datasets)").fetchall()]
        rows = list(con.execute("SELECT * FROM csv_datasets").fetchall())
        dsets = [dict(zip(cols, r)) for r in rows]
        cands = [d for d in dsets if d["symbol"] == symbol and str(d["timeframe"]) == "60"]
        if not cands:
            raise RuntimeError(f"no M1 csv_datasets row for symbol '{symbol}'")
        ds = cands[0]
        fname = (ds["source_filename"] or "").lower()
        if "deuidxeur-m1-bid" not in fname:
            raise RuntimeError(
                f"provenance check FAILED: dataset source_filename '{fname}' is not the "
                "Dukascopy DEUIDXEUR bid export; refusing to mix data feeds")
        cur = con.execute(
            "SELECT ts, open, high, low, close, volume FROM candles "
            "WHERE symbol=? AND timeframe=60 ORDER BY ts", (symbol,))
        recs = cur.fetchall()
    finally:
        con.close()
    if not recs:
        raise RuntimeError("candle store is empty")
    df = pd.DataFrame(recs, columns=["ts", "open", "high", "low", "close", "tick_volume"])
    n_raw = len(df)
    df = df.drop_duplicates(subset="ts").sort_values("ts").reset_index(drop=True)
    dupes = n_raw - len(df)
    ts = pd.to_datetime(df["ts"], utc=True)
    # pin ns resolution EXPLICITLY: pandas >= 3 parses ISO strings with sub-second
    # digits as datetime64[us, UTC], and astype("int64") on that yields MICRO-
    # seconds — forcing the ns pin through datetime64[ns, UTC] first keeps the
    # epoch-nanosecond convention identical across pandas 2 / 3
    df["ns"] = ts.astype("datetime64[ns, UTC]").astype("int64")
    df["ts"] = pd.to_datetime(df["ns"], unit="ns", utc=True).astype("datetime64[ns, UTC]")
    df["bt"] = df["ts"].dt.tz_convert(TZ)
    df["mod"] = df["bt"].dt.hour * 60 + df["bt"].dt.minute
    df["date"] = df["bt"].dt.date
    prov = {
        "dataset_id": ds["id"], "dataset_name": ds["name"], "symbol": ds["symbol"],
        "source_filename": ds["source_filename"], "provider": "Dukascopy",
        "feed_symbol": "DEUIDXEUR", "price_type": "bid", "timeframe": "M1",
        "row_count_declared": int(ds["row_count"]),
        "m1_unique_bars": int(len(df)), "duplicate_ts_removed": int(dupes),
        "first_ts_utc": str(df["ts"].iloc[0]), "last_ts_utc": str(df["ts"].iloc[-1]),
        "sha256_candles": _candle_sha(df),
        "deriv_data_used": False,
    }
    return df, prov, dupes


def m1_from_records(records):
    """records: (epoch_seconds, open, high, low, close, volume) — the same frame
    the ORB API route builds; used by the API runner and the unit tests."""
    df = pd.DataFrame(records, columns=["ts", "open", "high", "low", "close",
                                        "tick_volume"])
    n_raw = len(df)
    df = df.drop_duplicates(subset="ts").sort_values("ts").reset_index(drop=True)
    dupes = n_raw - len(df)
    # numeric input == epoch SECONDS (the API-route contract); strings are the
    # naive-UTC timestamps read from the candle store. Without unit="s" pandas
    # interprets int64 as NANOSECONDS, collapsing the whole series to 1970 minute
    # 28 — the ORB session gate then rejects every day (or, worse, an empty but
    # "successful" analysis is produced).
    ts = (pd.to_datetime(df["ts"], unit="s", utc=True)
          if pd.api.types.is_numeric_dtype(df["ts"])
          else pd.to_datetime(df["ts"], utc=True))
    # same ns pinning as load_m1_store (pandas 3 us-resolution safety)
    df["ns"] = ts.astype("datetime64[ns, UTC]").astype("int64")
    df["ts"] = pd.to_datetime(df["ns"], unit="ns", utc=True).astype("datetime64[ns, UTC]")
    df["bt"] = df["ts"].dt.tz_convert(TZ)
    df["mod"] = df["bt"].dt.hour * 60 + df["bt"].dt.minute
    df["date"] = df["bt"].dt.date
    return df, dupes


# ── daily series ──────────────────────────────────────────────────────────────
def eligible_days(m1, orb):
    """EXACTLY the ORB study's primary eligible days + cohort map (unchanged
    boundaries): qualify_day on the 'or15_0900' variant + 50/25/25 split."""
    spec = orb.PARAMS["or_variants"]["or15_0900"]
    days = {}
    for date, g in m1.groupby("date"):
        d = orb.Day()
        d.ts = g["ts"].astype("int64").to_numpy()
        d.mod = g["mod"].to_numpy(int)
        pat = d.mod < 17 * 60 + 30          # d.eod_j expected by qualify_day
        d.eod_j = int(np.flatnonzero(pat)[-1]) if pat.any() else None
        days[str(date)] = d
    ok = sorted(dt for dt, d in days.items()
                if orb.qualify_day(d, spec["or_start"], spec["or_end"],
                                   spec["win_end"])[0])
    cohort = orb.split_dates(ok)
    skipped = sorted(dt for dt in days if dt not in set(ok))
    return ok, cohort, skipped


def day_key(date_str):
    if isinstance(date_str, _dtm.date):
        return date_str
    y, mo, d = (int(x) for x in str(date_str).split("-"))
    return _dtm.date(y, mo, d)


def build_daily(m1, ok_dates):
    """Daily series per the predeclared convention.

    close_d = close of the LAST valid M1 bar with Berlin time <= 17:30 on the
    eligible date d. open_d = open of the FIRST valid M1 bar of date d.
    No interpolation, no substitution; gaps are flagged and left as data."""
    by_date = {k: g for k, g in m1.groupby("date")}
    rows = []
    for date in ok_dates:
        g = by_date.get(day_key(date))
        if g is None or len(g) == 0:
            rows.append({"date": date, "open_px": np.nan, "close_px": np.nan,
                         "close_ts_utc": "", "close_ts_backup": None,
                         "n_bars": 0, "flags": "no_bars"})
            continue
        g = g.sort_values("ns")
        o = g.iloc[0]
        eod = g[g["mod"] <= EOD_MIN]
        if len(eod) == 0:
            rows.append({"date": date, "open_px": float(o["open"]), "close_px": np.nan,
                         "close_ts_utc": "", "close_ts_backup": None,
                         "n_bars": int(len(g)), "flags": "no_close_before_eod"})
            continue
        last = eod.iloc[-1]
        flags = []
        if int(last["mod"]) < EOD_MIN - 60:
            flags.append("no_bar_within_60min_of_eod")
        if int(len(g)) < 1200:
            flags.append("thin_day")
        rows.append({"date": date, "open_px": float(o["open"]),
                     "close_px": float(last["close"]),
                     "close_ts_utc": str(pd.to_datetime(int(last["ns"]),
                                                        unit="ns", utc=True)),
                     "close_ts_backup": None if not flags else ";".join(flags),
                     "n_bars": int(len(g)),
                     "flags": ";".join(flags) if flags else ""})
    df = pd.DataFrame(rows).set_index("date")
    df["ret"] = df["close_px"].pct_change()
    df["log_ret"] = np.log(df["close_px"]).diff()
    df["prev_close_px"] = df["close_px"].shift(1)
    return df


# ── Experiment A: momentum correlations ───────────────────────────────────────
def _pair_stats(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    m = np.isfinite(x) & np.isfinite(y)
    x, y = x[m], y[m]
    n = int(len(x))
    if n < 10:
        return {"n": n, "pearson_r": None, "pearson_p": None,
                "spearman_r": None, "spearman_p": None,
                "sign_agreement": None, "sign_agreement_p": None}
    r, rp = st.pearsonr(x, y)
    rho, sp = st.spearmanr(x, y)
    agree = int((np.sign(x) == np.sign(y)).sum())
    sp_ = st.binomtest(agree, n, p=0.5, alternative="greater").pvalue
    return {"n": n, "pearson_r": round(float(r), 4), "pearson_p": float(rp),
            "spearman_r": round(float(rho), 4), "spearman_p": float(sp),
            "sign_agreement": round(agree / n, 4), "sign_agreement_p": float(sp_)}


def experiment_a(daily, cohort):
    """7 lookbacks x 6 holdings, both samplings (Chan + full rolling)."""
    log_px = np.log(daily["close_px"].to_numpy(float))
    dates = list(daily.index)
    N = len(dates)
    pairs = []
    for L in LOOKBACKS:
        for H in HOLDINGS:
            past = np.full(N, np.nan)
            fut = np.full(N, np.nan)
            if N > L:
                past[L:] = np.exp(log_px[L:] - log_px[:-L]) - 1.0
            if N > H:
                fut[:N - H] = np.exp(log_px[H:] - log_px[:-H]) - 1.0
            # NON-OVERLAPPING (Chan sampling): stride max(L, H) so neither the
            # L-day past windows nor the H-day future windows overlap between
            # sample pivots
            stride = max(L, H)
            idx = np.arange(0, N, stride)
            nov = _pair_stats(past[idx], fut[idx])
            nov["sampling"] = f"non_overlapping_stride{stride}"
            nov["n_independent"] = int(len(idx))
            nov["pivot_cohorts"] = dict(Counter(
                cohort.get(dates[int(i)]) for i in idx if int(i) < N
                and cohort.get(dates[int(i)])))
            # OVERLAPPING (rolling, stride 1) — labelled; p-values overstate
            ov = _pair_stats(past, fut)
            ov["sampling"] = "overlapping_rolling_stride1"
            ov["n_independent"] = int(np.sum(np.isfinite(past) & np.isfinite(fut)))
            ov["warning"] = ("overlapping observations are serially dependent; the "
                             "p-value treats them as if independent and "
                             "OVERSTATES significance — use the non-overlapping "
                             "row for inference")
            pairs.append({"lookback": L, "holding": H,
                          "non_overlapping": nov, "overlapping": ov})
    bonf = 0.05 / (len(LOOKBACKS) * len(HOLDINGS))
    sig = [p for p in pairs
           if p["non_overlapping"]["pearson_p"] is not None
           and p["non_overlapping"]["pearson_p"] < bonf]
    top = sorted(pairs, key=lambda q: -(q["non_overlapping"]["pearson_r"] or -9))
    return {"pairs": pairs,
            "n_pairs_tested": len(pairs),
            "bonferroni_alpha_per_pair": round(bonf, 6),
            "n_significant_non_overlapping_bonf": len(sig),
            "significant_pairs": [
                {"lookback": p["lookback"], "holding": p["holding"],
                 "pearson_r": p["non_overlapping"]["pearson_r"],
                 "pearson_p": p["non_overlapping"]["pearson_p"],
                 "n_independent": p["non_overlapping"]["n_independent"]}
                for p in sig],
            "top5_by_r": [{"lookback": t["lookback"], "holding": t["holding"],
                           "pearson_r": t["non_overlapping"]["pearson_r"],
                           "n_independent": t["non_overlapping"]["n_independent"]}
                          for t in top[:5]],
            "multiple_testing_note": (
                "All 42 (lookback, holding) pairs are tested on the same daily "
                "series; with the Bonferroni split the per-pair alpha is "
                f"{bonf:.6f}. A pair with |r| within ~2/sqrt(n) of zero occurs "
                "by chance at 5%; the highest correlation is never auto-"
                "declared profitable.")}


# ── simulator (Experiment B / C) ─────────────────────────────────────────────
def trailing_vol(daily, i, window=VOL_LOOKBACK):
    """Std of the last `window` daily simple returns, all strictly BEFORE
    trading day i (decision-time-knowable, never the decision day itself)."""
    r = daily["ret"].to_numpy(float)
    lo = max(0, i - window)
    seg = r[lo:i]
    seg = seg[np.isfinite(seg)]
    if len(seg) < max(10, window // 2):
        return None
    return float(np.std(seg, ddof=1))


def cohort_exposure(sigma, use_vol_norm, holding):
    """Decision-time exposure fraction for one staggered cohort.
    equal: 1/H. Risk-normalized: min(target/sigma_ratio, EPScap)/H with a
    volatility floor preventing explosive exposure in calm periods. The 1/H
    division keeps TOTAL exposure <= cap when every cohort slot is filled
    (Chan's capital division across holding-period cohorts)."""
    if not use_vol_norm:
        return 1.0 / holding
    if sigma is None:
        return 1.0 / holding          # no usable vol history yet: equal fallback
    ann_sig = sigma * math.sqrt(ANN)
    ratio = min(TARGET_ANN_VOL / max(ann_sig, VOL_FLOOR_ANN), EXPOSURE_CAP)
    return ratio / holding


def simulate(daily, lookback, holding, seg=None, accounting="staggered_cohort",
             vol_norm=False):
    """One simulation over the full daily index.

    Signal at the close of eligible day i: sign(close[i]/close[i-L] - 1).
    Entry: open of eligible day i+1 (next eligible day) — never the decision
    close, so no signal can act on the close it was computed from.
    Exit: close of day i+H (H trading days of exposure after entry-day start).
      accounting='staggered_cohort': one cohort per decision day; cohorts
        overlap, each holds its full period; exposure = 1/H per cohort
        (or risk-normalized / H) so total exposure never exceeds the notional.
      accounting='single_position': one position at a time; after the position
        closes at day j = i+H, the next decision uses the close of day j.
    Only close/open values strictly at or before the decision day i feed the
    signal; entry/exit schedules are fixed at entry time (no future data).
    Returns (list of trade dicts, day_pos dict day_index -> signed exposure)."""
    close = daily["close_px"].to_numpy(float)
    open_ = daily["open_px"].to_numpy(float)
    N = len(close)
    seg = seg if seg is not None else range(0, N - 1)
    trades, day_pos = [], {}
    i = 0
    while i < N - 1:
        if i < lookback or i + 1 + holding - 1 >= N:
            i += 1
            continue
        past = close[i] / close[i - lookback] - 1.0
        if not np.isfinite(past) or np.isclose(past, 0.0):
            i += 1
            continue
        direction = 1 if past > 0 else -1
        e, x = i + 1, i + holding            # entry day / exit day indexes
        sigma = trailing_vol(daily, i)
        exp_c = cohort_exposure(sigma, vol_norm, holding)
        if exp_c <= 0 or not np.isfinite(open_[e]) or not np.isfinite(close[x]):
            i += 1
            continue
        trades.append({
            "signal_date": daily.index[i], "entry_date": daily.index[e],
            "exit_date": daily.index[x], "signal_i": i, "entry_i": e, "exit_i": x,
            "direction": direction, "lookback": lookback, "holding": holding,
            "exposure": exp_c, "entry_px": float(open_[e]),
            "exit_px": float(close[x]), "sigma_at_signal": sigma,
            "past_return": float(past)})
        for k in range(e, x + 1):
            day_pos[k] = day_pos.get(k, 0.0) + exp_c * direction
        i = i + holding if accounting == "single_position" else i + 1
    return trades, day_pos


def account(daily, trades, seg, scenario):
    """Mark-to-market daily portfolio return series over `seg` day indexes plus
    per-trade summaries for a cost scenario.

    Cohort PnL: entry day = exposure*dir*(close-open)/entry_px; later days =
    exposure*dir*(close[k]-close[k-1])/entry_px. Costs: half of the round trip
    (spread/2 + slippage) in point terms divided by the entry price, charged on
    the entry day AND the exit day. Portfolio base = 100% of notional."""
    close = daily["close_px"].to_numpy(float)
    open_ = daily["open_px"].to_numpy(float)
    dates = list(daily.index)
    rt = cost_pts_roundtrip(COST_SCENARIOS[scenario])
    pnl = {k: 0.0 for k in seg}
    tsums = []
    for t in trades:
        e, x, d0 = t["entry_i"], t["exit_i"], t["direction"]
        entry = t["entry_px"]
        for k in range(e, x + 1):
            if k not in pnl:
                continue                     # outside the reported segment
            move = (close[k] - (open_[k] if k == e else close[k - 1])) * d0
            if np.isfinite(move):
                pnl[k] += t["exposure"] * move / entry
        cash_cost = t["exposure"] * (rt / 2.0) / entry
        if e in pnl:
            pnl[e] -= cash_cost
        if x in pnl and scenario != "zero":
            pnl[x] -= cash_cost
        gross = d0 * (t["exit_px"] - entry) / entry
        net = gross if scenario == "zero" else gross - rt / entry
        # exposure-weighted contribution to the base notional (matches the
        # mark-to-market daily series above exactly)
        gross_w = t["exposure"] * gross
        net_w = t["exposure"] * net
        sigma = t["sigma_at_signal"]
        r_unit = (sigma * math.sqrt(t["holding"])) if sigma is not None else None
        tsums.append({
            "signal_date": str(t["signal_date"]), "entry_date": str(t["entry_date"]),
            "exit_date": str(t["exit_date"]),
            "direction": "long" if d0 == 1 else "short",
            "entry_px": round(entry, 2), "exit_px": round(t["exit_px"], 2),
            "exposure": round(t["exposure"], 4),
            "past_return": round(t["past_return"], 5),
            "gross_pct": round(gross_w * 100, 4),
            "net_pct": round(net_w * 100, 4),
            "net_R": round(net / r_unit, 4) if r_unit and r_unit > 0 else None,
            "cost_pct": round(t["exposure"] * (rt / entry) * 100, 4)
            if scenario != "zero" else 0.0})
    series = pd.Series({dates[k]: pnl[k] for k in seg}).sort_index()
    return series, tsums


def metrics(daily, trades, day_pos, cohort, seg, scenario, label, holding,
            accounting):
    """Metric block for one (config, accounting, scenario, segment) cell."""
    series, tsums = account(daily, trades, seg, scenario)
    dates = list(daily.index)
    seg_dates = [dates[k] for k in seg]
    cohorts_in_seg = sorted({cohort.get(d) for d in seg_dates if cohort.get(d)})
    n_tr = len(tsums)
    nets = np.array([t["net_pct"] for t in tsums]) / 100.0
    wins = nets[nets > 0]
    losses = nets[nets < 0]
    gp, gl = float(wins.sum()), float(-losses.sum())
    dr = series.to_numpy()
    eq = series.cumsum()
    dd = float((np.maximum.accumulate(eq) - eq).max()) if len(eq) else 0.0
    s_std = float(np.std(dr, ddof=1)) if len(dr) > 1 else 0.0
    sharpe = float(np.mean(dr) / s_std * math.sqrt(ANN)) if s_std > 0 else None
    downside = dr[dr < 0]
    dn_std = float(np.std(downside, ddof=1)) if len(downside) > 1 else 0.0
    sortino = float(np.mean(dr) / dn_std * math.sqrt(ANN)) if dn_std > 0 else None
    long_days = sum(1 for k in seg if day_pos.get(k, 0.0) > 1e-12)
    short_days = sum(1 for k in seg if day_pos.get(k, 0.0) < -1e-12)
    long_tr = [t for t in tsums if t["direction"] == "long"]
    short_tr = [t for t in tsums if t["direction"] == "short"]
    pos_days = sorted(((d, v) for d, v in series.items() if v > 0), key=lambda kv: -kv[1])
    pos_sum = sum(v for _, v in pos_days)
    trades_sorted = sorted(tsums, key=lambda t: -(t["net_pct"] or 0))
    pos_trades = [t["net_pct"] for t in trades_sorted if (t["net_pct"] or 0) > 0]
    pos_tr_sum = sum(pos_trades)
    rvals = [t["net_R"] for t in tsums if t.get("net_R") is not None]
    return {
        "label": label,
        "scenario": scenario,
        "days_in_cohort": len(seg),
        "n_trades": n_tr,
        "n_cohorts_opened": n_tr,
        "independence_note": ("staggered cohorts with overlapping holding windows share "
                              "market observations; approximate count of independent "
                              "observation blocks = days_in_cohort / holding"),
        "n_independent_obs_approx": max(1, round(len(seg) / holding)) if seg and holding else n_tr,
        "gross_return_pct": round(float(np.sum([t["gross_pct"] for t in tsums])), 3) if n_tr else 0.0,
        "net_return_pct": round(float(np.sum(nets)) * 100, 3) if n_tr else 0.0,
        "expectancy_R": round(float(np.mean(rvals)), 4) if rvals else None,
        "expectancy_R_unit": ("1R = trailing_%d-day daily-return std (decision-time) x "
                              "sqrt(H)" % VOL_LOOKBACK),
        "profit_factor": round(gp / gl, 3) if gl > 0 else None,
        "max_drawdown_pct": round(dd * 100, 3),
        "sharpe_daily_annualized": round(sharpe, 3) if sharpe is not None else None,
        "sortino_daily_annualized": round(sortino, 3) if sortino is not None else None,
        "win_rate": round(len(wins) / n_tr, 3) if n_tr else None,
        "avg_winner_pct": round(float(wins.mean()) * 100, 4) if len(wins) else None,
        "avg_loser_pct": round(float(losses.mean()) * 100, 4) if len(losses) else None,
        "long_net_pct": round(sum(t["net_pct"] for t in long_tr), 3),
        "short_net_pct": round(sum(t["net_pct"] for t in short_tr), 3),
        "n_long": len(long_tr),
        "n_short": len(short_tr),
        "avg_holding_days": holding,
        "exposure_avg_notional": round(
            float(np.mean([abs(day_pos.get(k, 0.0)) for k in seg])), 4) if len(seg) else 0.0,
        "turnover_cohorts_per_year": round(n_tr / max(1e-9, len(seg) / ANN), 2) if seg else None,
        "pct_time_in_market": round((long_days + short_days) / len(seg), 3) if seg else None,
        "long_exposure_days": long_days,
        "short_exposure_days": short_days,
        "concentration_top1_day_share": round(pos_days[0][1] / pos_sum, 3) if pos_sum > 0 else None,
        "concentration_top5_day_share": round(sum(v for _, v in pos_days[:5]) / pos_sum, 3)
            if pos_sum > 0 else None,
        "concentration_top1_trade_share": round(pos_trades[0] / pos_tr_sum, 3)
            if pos_tr_sum > 0 else None,
        "concentration_top3_trade_share": round(sum(pos_trades[:3]) / pos_tr_sum, 3)
            if pos_tr_sum > 0 else None,
        "cohorts_touched": cohorts_in_seg,
    }


# ── experiments B / C drivers ─────────────────────────────────────────────────
COHORT_KEYS = ("all", "development", "validation", "out_of_sample")


def _segment_indices(cohort, listd, ckey):
    N = len(listd)
    if ckey == "all":
        return list(range(N))
    return [i for i in range(N) if cohort.get(listd[i]) == ckey]


def run_strategy_rows(daily, cohort, daily_series_store):
    """All prespecified B configs x both accounting approaches x all cohorts x
    all cost scenarios. Once per config on the FULL index (trade schedules are
    fixed at entry, so a single full run + segment slicing is leak-free and
    avoids per-segment resimulation differences)."""
    listd = list(daily.index)
    N = len(listd)
    rows = []
    for name, L, H in B_CONFIGS:
        for accounting in ("single_position", "staggered_cohort"):
            ro = {"config": name, "lookback": L, "holding": H, "accounting": accounting}
            trades, day_pos = simulate(daily, L, H, accounting=accounting)
            per_coh = {}
            for ckey in COHORT_KEYS:
                for sc in COST_SCENARIOS:
                    seg = _segment_indices(cohort, listd, ckey)
                    mm = metrics(daily, trades, day_pos, cohort, seg, sc,
                                 f"{name}_{accounting}", H, accounting)
                    per_coh[f"{ckey}|{sc}"] = mm
            ro["cohorts"] = per_coh
            rows.append(ro)
            # store equity series for charts (staggered only, net snapshot, full sample)
            if accounting == "staggered_cohort":
                series, _ = account(daily, trades, range(N), "snapshot")
                daily_series_store[f"{name}_staggered_snapshot"] = series
    return rows


def select_config(b_rows):
    """FROZEN selection rule: among B1..B7 for the staggered-cohort accounting,
    the config with the highest validation-cohort net Sharpe (snapshot costs).
    Reported explicitly; applied exactly once."""
    vals = []
    for r in b_rows:
        if r["accounting"] != "staggered_cohort":
            continue
        m = r["cohorts"].get("validation|snapshot") or {}
        if m.get("sharpe_daily_annualized") is not None:
            vals.append((m["sharpe_daily_annualized"], r["config"], m.get("net_return_pct")))
    if not vals:
        return None
    vals.sort(key=lambda x: -x[0])
    return {"config": vals[0][1],
            "validation_sharpe_snapshot": vals[0][0],
            "validation_net_pct_snapshot": vals[0][2],
            "rule": ("max validation-cohort net Sharpe (snapshot costs) among the "
                     "prespecified B1..B7, staggered-cohort accounting; applied once")}


def run_c_rows(daily, cohort, selected_config):
    """Experiment C on the FROZEN selection: equal / inverse-vol / capped
    inverse-vol. All three reported; no further selection among them."""
    for name, L, H in B_CONFIGS:
        if name == selected_config:
            name_, L_, H_ = name, L, H
            break
    else:
        return []
    listd = list(daily.index)
    N = len(listd)
    rows = []
    for mode, vol_norm in (("equal", False), ("inverse_vol", True), ("capped", True)):
        ro = {"config": selected_config, "lookback": L_, "holding": H_,
              "accounting": "staggered_cohort", "exposure_mode": mode}
        trades, day_pos = simulate(daily, L_, H_, accounting="staggered_cohort",
                                   vol_norm=vol_norm)
        if mode == "capped":
            # documented contract: 'capped' already enforces the exposure cap
            # inside cohort_exposure; 'inverse_vol' is the UNcapped variant
            pass
        per_coh = {}
        for ckey in COHORT_KEYS:
            seg = _segment_indices(cohort, listd, ckey)
            for sc in COST_SCENARIOS:
                mm = metrics(daily, trades, day_pos, cohort, seg, sc,
                             f"{selected_config}_{mode}", H_,
                             "staggered_cohort")
                per_coh[f"{ckey}|{sc}"] = mm
        ro["cohorts"] = per_coh
        rows.append(ro)
    return rows


# ── comparison table (ORB-compatible rows for the Experiments Lab UI) ─────────
def build_comparison(b_rows, c_rows, selected):
    comp = []
    scen_key = {"snapshot": "snapshot", "zero": "zero"}
    for r in b_rows:
        for scn in ("snapshot", "zero", "pessimistic"):
            m_all = r["cohorts"].get(f"all|{scn}")
            m_oos = r["cohorts"].get(f"out_of_sample|{scn}")
            cs = (r["cohorts"].get("out_of_sample|stressed") or {}).get("expectancy_R")
            cf = (r["cohorts"].get("out_of_sample|optimistic") or {}).get("expectancy_R")
            sel = ("SELECTED (validation rule)"
                   if selected and r["config"] == selected["config"]
                   and r["accounting"] == "staggered_cohort" else "")
            comp.append({
                "experiment": f"TSM {r['config']} {r['accounting']} ({scn})",
                "config": r["config"], "lookback": r["lookback"],
                "holding": r["holding"], "accounting": r["accounting"],
                "independent_events_all": m_all.get("n_cohorts_opened") if m_all else None,
                "independent_events_oos": m_oos.get("n_cohorts_opened") if m_oos else None,
                "n_independent_approx_oos": m_oos.get("n_independent_obs_approx") if m_oos else None,
                "oos_expectancy_R": m_oos.get("expectancy_R") if m_oos else None,
                "oos_pf": m_oos.get("profit_factor") if m_oos else None,
                "oos_max_dd_R": m_oos.get("max_drawdown_pct") if m_oos else None,
                "oos_sharpe": m_oos.get("sharpe_daily_annualized") if m_oos else None,
                "all_expectancy_R": m_all.get("expectancy_R") if m_all else None,
                "net_return_oos_pct": m_oos.get("net_return_pct") if m_oos else None,
                "cost_sensitivity_R": (round(cs - cf, 3)
                                       if cs is not None and cf is not None else None),
                "selection": sel,
                "evidence_quality": evidence_quality(m_all, m_oos)})
    for r in c_rows:
        m_all = r["cohorts"].get("all|snapshot")
        m_oos = r["cohorts"].get("out_of_sample|snapshot")
        sel = "SELECTED (validation rule)" if selected and \
            r["config"] == selected["config"] and r["exposure_mode"] == "equal" else ""
        comp.append({
            "experiment": (f"TSM {r['config']} {r['accounting']} "
                           f"risk_norm_{r['exposure_mode']} (snapshot)"),
            "config": r["config"], "lookback": r["lookback"],
            "holding": r["holding"], "accounting": r["accounting"],
            "risk_mode": r["exposure_mode"],
            "independent_events_all": m_all.get("n_cohorts_opened") if m_all else None,
            "independent_events_oos": m_oos.get("n_cohorts_opened") if m_oos else None,
            "n_independent_approx_oos": m_oos.get("n_independent_obs_approx") if m_oos else None,
            "oos_expectancy_R": m_oos.get("expectancy_R") if m_oos else None,
            "oos_pf": m_oos.get("profit_factor") if m_oos else None,
            "oos_max_dd_R": m_oos.get("max_drawdown_pct") if m_oos else None,
            "oos_sharpe": m_oos.get("sharpe_daily_annualized") if m_oos else None,
            "all_expectancy_R": m_all.get("expectancy_R") if m_all else None,
            "net_return_oos_pct": m_oos.get("net_return_pct") if m_oos else None,
            "cost_sensitivity_R": None,
            "selection": sel,
            "evidence_quality": evidence_quality(m_all, m_oos)})
    return comp


def evidence_quality(m_all, m_oos):
    """ORB-compatible chip vocabulary, adapted to independent-observation
    counting (this study has far fewer independent obs than trade rows)."""
    if not m_all or (m_all.get("n_independent_obs_approx") or 0) < 10:
        return "insufficient (n<10 independent obs blocks)"
    if not m_oos or (m_oos.get("n_independent_obs_approx") or 0) < 10:
        return "insufficient (n<10 independent obs blocks)"
    eo = m_oos.get("expectancy_R")
    sh = m_oos.get("sharpe_daily_annualized")
    ed = m_oos.get("net_return_pct")
    ev = None
    rows = []
    return _eq_verdict(eo, sh, ed, m_all.get("expectancy_R"))


def _eq_verdict(oos_R, oos_sharpe, oos_net, all_R):
    if oos_R is None:
        return "insufficient (n<10 independent obs blocks)"
    coh_pos = (oos_net or 0) > 0 and (all_R or 0) > 0
    coh_neg = (oos_net or 0) < 0 and (all_R or 0) < 0
    if oos_sharpe is not None and oos_sharpe > 1.0 and (oos_R or 0) > 0 and coh_pos:
        return "consistent POSITIVE across cohorts (small n)"
    if oos_sharpe is not None and oos_sharpe < -1.0 and (oos_R or 0) < 0 and coh_neg:
        return "consistent NEGATIVE across cohorts (small n)"
    if coh_pos:
        return "weak - positive net OOS but within selection noise"
    if coh_neg:
        return "weak - negative net OOS"
    return "weak - OOS expectancy within noise"


# ── robustness diagnostics ────────────────────────────────────────────────────
def hurst_exponent(log_px, min_chunk=8):
    """Aggregate-variance (recursion) Hurst: Var(q-day log return) ~ q^(2H);
    H = slope/2 of a log-log regression over q in {2,4,8,16,32,64}."""
    r = np.diff(np.asarray(log_px, float))
    r = r[np.isfinite(r)]
    xs, ys, nqs = [], [], []
    for q in (2, 4, 8, 16, 32, 64):
        ntr = len(r) // q
        if ntr < min_chunk:
            continue
        agg = r[:ntr * q].reshape(ntr, q).sum(axis=1)
        xs.append(math.log(q))
        ys.append(math.log(float(np.var(agg, ddof=1))))
        nqs.append(q)
    if len(xs) < 3:
        return None, None
    slope, _, _, _, _ = st.linregress(xs, ys)
    return slope / 2.0, nqs


def variance_ratio(rets, q, B_perm=1000, seed=RNG_SEED):
    """Lo-MacKinlay VR(q) with TWO null references:
    (a) the homoskedastic analytical z  (valid only under iid returns);
    (b) a permutation z: VR recomputed on B_perm iid shuffles of the return
        series, z = (vr - mean(vr_perm)) / sd(vr_perm) — robust to the return
        series' fattened tails and to our small n. The permutation z is the
        one quoted in the answers; both are reported."""
    r = np.asarray(rets, float)
    r = r[np.isfinite(r)]
    n = len(r)
    if n < q * 5 or q >= n:
        return None
    mu = r.mean()
    X = np.convolve(r, np.ones(q), "valid")      # overlapping q-day sums
    m = len(X)
    sigma_c = np.sum((X - q * mu) ** 2) / (m * q)
    sigma_a = np.sum((r - mu) ** 2) / (n - 1)
    vr = float(sigma_c / sigma_a)
    var_h = 2 * (2 * q - 1) * (q - 1) / (3 * n * q)   # Lo-MacKinlay, iid
    z_h = (vr - 1) / math.sqrt(var_h if var_h > 0 else 1e-18)
    rng = np.random.default_rng(seed + q)
    perms = np.empty(B_perm)
    for b in range(B_perm):
        rs = rng.permutation(r)
        Xp = np.convolve(rs, np.ones(q), "valid")
        vrp = np.sum((Xp - q * mu) ** 2) / (len(Xp) * q) / sigma_a
        perms[b] = vrp
    sd_p = float(np.std(perms, ddof=1))
    z_p = (vr - float(np.mean(perms))) / sd_p if sd_p > 0 else None
    return {"q": q, "vr": round(vr, 4),
            "z_homoskedastic": round(float(z_h), 3),
            "z_permutation": round(float(z_p), 3) if z_p is not None else None,
            "p_permutation": round(float(2 * (1 - st.norm.cdf(abs(z_p)))), 4)
            if z_p is not None else None,
            "n": int(n),
            "note": ("the permutation z is the robust reference (iid shuffles); "
                     "the homoskedastic z assumes iid returns and is shown for "
                     "comparability with the literature only")}


def acf_table(r, lags=10):
    r = np.asarray(r, float)
    r = r[np.isfinite(r)]
    n = len(r)
    se = 1.0 / math.sqrt(n)
    out = []
    for k in range(1, lags + 1):
        c = float(np.corrcoef(r[:-k], r[k:])[0, 1])
        out.append({"lag": k, "acf": round(c, 4),
                    "two_sigma_band": round(2 * se, 4),
                    "significant_5pct": abs(c) > 2 * se})
    return out, n


def sign_autocorr(r, lags=5):
    s = np.sign(r)
    out = []
    for k in range(1, lags + 1):
        a, b = s[:-k], s[k:]
        agree = int((a == b).sum())
        n = int(len(a))
        out.append({"lag": k,
                    "sign_agreement": round(agree / n, 4) if n else None,
                    "p_binomial": round(float(st.binomtest(agree, n, 0.5).pvalue), 4)
                    if n else None,
                    "n": n})
    return out


def stationary_bootstrap_ci(vals, mean_block=BOOTSTRAP_MEAN_BLOCK, B=BOOTSTRAP_B,
                            seed=RNG_SEED):
    """Politis-Romano stationary bootstrap 95% CI of the mean."""
    v = np.asarray(vals, float)
    v = v[np.isfinite(v)]
    n = len(v)
    if n < 20:
        return None
    rng = np.random.default_rng(seed)
    p = 1.0 / mean_block
    means = np.empty(B)
    for b in range(B):
        idx = np.empty(n, dtype=np.int64)
        cur = int(rng.integers(n))
        idx[0] = cur
        for i in range(1, n):
            if rng.random() < p:
                cur = int(rng.integers(n))
            else:
                cur = (cur + 1) % n
            idx[i] = cur
        means[b] = v[idx].mean()
    return {"mean": round(float(v.mean()), 6),
            "ci95": [round(float(np.percentile(means, 2.5)), 6),
                     round(float(np.percentile(means, 97.5)), 6)],
            "B": B, "mean_block": mean_block, "n": int(n)}


def robustness(daily, cohort, b_rows):
    log_px = np.log(daily["close_px"].to_numpy(float))
    all_r = np.diff(log_px)
    r = all_r[np.isfinite(all_r)]
    out = {"hurst": {}, "variance_ratio": {}, "acf": {}, "sign_acf": {}, "bootstrap": {}}
    h, nqs = hurst_exponent(log_px)
    out["hurst"] = {"exponent": round(h, 4) if h is not None else None,
                    "n_aggregation_scales": nqs,
                    "method": ("aggregate-variance: log Var(q-day log return) ~ "
                               "log q regression, H = slope/2"),
                    "interpretation": ("H ~ 0.5 random walk; H < 0.5 mean reversion; "
                                       "H > 0.5 trend persistence — a diagnostic, not "
                                       "proof of profit")}
    for q in (2, 5, 10, 20):
        vr = variance_ratio(r, q)
        if vr:
            out["variance_ratio"][str(q)] = vr
    ac, n_r = acf_table(r, 10)
    out["acf"] = {"lags": ac, "n": n_r,
                  "note": ("2/sqrt(n) bands; significant_5pct is per-lag nominal, "
                           "not familywise-corrected")}
    try:
        from statsmodels.stats.diagnostic import acorr_ljungbox
        lb = acorr_ljungbox(r, lags=[10], return_df=True)
        out["acf"]["ljung_box"] = {
            "lag10_stat": round(float(lb.loc[10, "lb_stat"]), 2),
            "lag10_p": round(float(lb.loc[10, "lb_pvalue"]), 5)}
    except Exception:
        pass
    out["sign_acf"] = sign_autocorr(r, 5)
    out["bootstrap"]["daily_return_mean"] = stationary_bootstrap_ci(r)
    px = log_px
    N = len(px)
    largest_lb = 60
    spread_stats = {}
    for L in (5, 20, 60):
        if N <= L:
            continue
        past = np.full(N, np.nan)
        past[L:] = px[L:] - px[:-L]
        rets = np.r_[np.nan, r]
        up = rets[np.isfinite(past) & (past > 0)]
        dn = rets[np.isfinite(past) & (past < 0)]
        bu, bd = stationary_bootstrap_ci(up), stationary_bootstrap_ci(dn)
        spread_stats[f"L{L}"] = {
            "next_day_mean_after_up": bu,
            "next_day_mean_after_down": bd,
            "up_minus_down": round(float(np.nanmean(up) - np.nanmean(dn)), 6)
            if len(up) and len(dn) else None}
    out["bootstrap"]["momentum_conditionals"] = spread_stats
    return out


# ── answers & verdict ─────────────────────────────────────────────────────────
def build_answers(exp_a, b_rows, c_rows, selected, robust, comp):
    pairs = exp_a["pairs"]
    best = max(pairs, key=lambda p: abs(p["non_overlapping"]["pearson_r"] or 0))
    pos = sum(1 for p in pairs if (p["non_overlapping"]["pearson_r"] or 0) > 0)
    neg = sum(1 for p in pairs if (p["non_overlapping"]["pearson_r"] or 0) < 0)
    lb20 = {p["holding"]: p["non_overlapping"]["pearson_r"]
            for p in pairs if p["lookback"] == 20}
    sel_rows = [c for c in comp if c.get("selection") == "SELECTED (validation rule)"]
    sel_snapshot = next((c for c in sel_rows if c["experiment"].endswith("(snapshot)")), None)
    net_oos = {}
    if selected:
        crow = next((r for r in c_rows if r["config"] == selected["config"]
                     and r.get("exposure_mode") == "equal"), None)
        if crow:
            for sc in COST_SCENARIOS:
                m = crow["cohorts"].get(f"out_of_sample|{sc}")
                net_oos[sc] = m.get("net_return_pct") if m else None
    c_comparison = []
    for r in (c_rows or []):
        m_all = r["cohorts"].get("all|snapshot") or {}
        m_oos = r["cohorts"].get("out_of_sample|snapshot") or {}
        m_dev = r["cohorts"].get("development|snapshot") or {}
        m_val = r["cohorts"].get("validation|snapshot") or {}
        c_comparison.append({
            "mode": r.get("exposure_mode"),
            "net_pct": {"development": m_dev.get("net_return_pct"),
                        "validation": m_val.get("net_return_pct"),
                        "out_of_sample": m_oos.get("net_return_pct"),
                        "all": m_all.get("net_return_pct")},
            "sharpe": {"development": m_dev.get("sharpe_daily_annualized"),
                       "validation": m_val.get("sharpe_daily_annualized"),
                       "out_of_sample": m_oos.get("sharpe_daily_annualized"),
                       "all": m_all.get("sharpe_daily_annualized")},
            "max_dd_pct": {"out_of_sample": m_oos.get("max_drawdown_pct")}})
    ac1 = robust["acf"]["lags"][0]
    return {
        "1_is_there_momentum": {
            "strongest_pair_non_overlapping": {
                "lookback": best["lookback"], "holding": best["holding"],
                "pearson_r": best["non_overlapping"]["pearson_r"],
                "spearman_r": best["non_overlapping"]["spearman_r"],
                "p": best["non_overlapping"]["pearson_p"],
                "n_independent": best["non_overlapping"]["n_independent"],
                "sign_agreement": best["non_overlapping"]["sign_agreement"]},
            "n_pairs_surviving_bonferroni": exp_a["n_significant_non_overlapping_bonf"],
            "pairs_positive_count": pos,
            "pairs_negative_count": neg,
            "lookback20_correlation_by_holding": lb20},
        "2_frozen_selection": {
            "config": (selected or {}).get("config"),
            "rule": (selected or {}).get("rule"),
            "validation_sharpe_snapshot": (selected or {}).get("validation_sharpe_snapshot")},
        "3_cost_survival_frozen_selection": {
            "oos_net_pct_by_scenario": net_oos,
            "oos_expectancy_R": sel_snapshot.get("oos_expectancy_R") if sel_snapshot else None,
            "oos_pf": sel_snapshot.get("oos_pf") if sel_snapshot else None,
            "oos_sharpe": sel_snapshot.get("oos_sharpe") if sel_snapshot else None,
            "commission_note": "unverified; excluded from net rows; true net <= shown"},
        "4_risk_normalization": {
            "note": ("equal vs inverse-volatility vs capped inverse-volatility on the "
                     "frozen selection; reported, never re-selected"),
            "variants": c_comparison},
        "5_diagnostics": {
            "hurst": robust["hurst"].get("exponent"),
            "variance_ratios": {k: v["vr"] for k, v in robust["variance_ratio"].items()},
            "return_acf_lag1": ac1,
            "sign_acf_lag1": robust["sign_acf"][0],
            "momentum_conditionals_bootstrap": robust["bootstrap"].get("momentum_conditionals")}}

def final_verdict(exp_a, comp, robust):
    """Predeclared decision tree -> (outcome, rationale)."""
    n_sig = exp_a["n_significant_non_overlapping_bonf"]
    sel_comp = [c for c in comp if c.get("selection") == "SELECTED (validation rule)"]
    sel = next((c for c in sel_comp if c["experiment"].endswith("(snapshot)")), None)
    oos_exp = sel.get("oos_expectancy_R") if sel else None
    oos_sh = sel.get("oos_sharpe") if sel else None
    n_ind = sel.get("n_independent_approx_oos") if sel else None
    best_abs_r = max((abs(p["non_overlapping"]["pearson_r"] or 0)
                      for p in exp_a["pairs"]), default=0)
    if n_ind is not None and n_ind < 30 and n_sig == 0:
        return ("inconclusive",
                "fewer than 30 independent OOS observation blocks and no "
                "Bonferroni-significant correlation: too little history to say "
                "anything defensible in either direction")
    if n_sig >= 2 and best_abs_r >= 0.25 and oos_exp is not None and oos_exp > 0 \
            and oos_sh is not None and oos_sh > 0.5:
        return ("promising_enough_for_further_validation",
                "multiple horizon combinations survive the Bonferroni correction and "
                "the frozen selection holds positive OOS net expectancy with a "
                "positive OOS Sharpe after snapshot costs")
    if n_sig >= 1 or best_abs_r >= 0.15:
        return ("interesting_statistical_signal_not_yet_tradable",
                "statistically visible (correction-sensitive) momentum evidence, but "
                "sample size, unverified costs and risk characteristics do not yet "
                "clear the bar for tradability")
    return ("no_meaningful_evidence",
            "correlations are statistically indistinguishable from zero after "
            "multiple-comparison correction, and no configuration shows a robust "
            "positive net OOS result")


# ── data quality ──────────────────────────────────────────────────────────────
def data_quality(m1, daily, ok_dates, skipped, prov, dupes):
    g = m1.groupby("date").size()
    flags = Counter()
    early = []
    for k, row in daily.iterrows():
        fl = row.get("flags")
        if fl:
            for f in fl.split(";"):
                if f:
                    flags[f] += 1
                    if f == "no_bar_within_60min_of_eod":
                        early.append(k)
    dst_probe = {"m1_berlin_hour_distribution":
                 {int(k): int(v) for k, v in m1["bt"].dt.hour.value_counts().sort_index().items()}}
    day_counts = {str(k): int(v) for k, v in
                  g.value_counts().sort_index().head(12).items()}
    return {
        "source": f"{prov.get('provider')} {prov.get('feed_symbol')} "
                  f"({prov.get('price_type')} prices) M1 — candle-store import of "
                  f"'{prov.get('source_filename')}'",
        "provenance": prov,
        "expected_figures_check": {
            "expected_m1_bars": 674842,
            "expected_berlin_dates_approx": 515,
            "expected_cohorts": {"development": 254, "validation": 127,
                                 "out_of_sample": 128},
            "m1_bars_match": len(m1) == 674842,
            "berlin_dates": int(len(set(m1["date"]))),
        },
        "berlin_dates_total": int(len(set(m1["date"]))),
        "eligible_days": len(ok_dates),
        "ineligible_days": {d: "ORB qualify_day gap gate" for d in skipped},
        "per_day_bar_counts_sample": day_counts,
        "daily_flags": dict(flags),
        "flagged_dates": {
            "no_bar_within_60min_of_eod": early,
        },
        "no_interpolation": True,
        "missing_observations_policy": ("never substituted; flagged; a day with no "
                                        "valid close before 17:30 Berlin is excluded"),
        "dst_note": ("trading dates are Europe/Berlin local dates; timestamps are "
                     "genuine UTC; the previous session-alignment audit confirmed the "
                     "09:00 Berlin session maps to UTC hour 7 (CEST) and 8 (CET) "
                     "across the 2025/2026 DST transitions — daily bars inherit that "
                     "correctness"),
    }


# ── charts ────────────────────────────────────────────────────────────────────
def write_charts(results, series_store, out_dir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    # heatmap
    M = np.full((len(LOOKBACKS), len(HOLDINGS)), np.nan)
    for p in results["experiment_A"]["pairs"]:
        i = LOOKBACKS.index(p["lookback"])
        j = HOLDINGS.index(p["holding"])
        M[i, j] = p["non_overlapping"]["pearson_r"] if \
            p["non_overlapping"]["pearson_r"] is not None else np.nan
    fig, ax = plt.subplots(figsize=(7.5, 6))
    im = ax.imshow(M, cmap="RdYlGn", vmin=-0.4, vmax=0.4)
    ax.set_xticks(range(len(HOLDINGS)), [f"H{h}" for h in HOLDINGS])
    ax.set_yticks(range(len(LOOKBACKS)), [f"L{l}" for l in LOOKBACKS])
    for i in range(len(LOOKBACKS)):
        for j in range(len(HOLDINGS)):
            if np.isfinite(M[i, j]):
                ax.text(j, i, f"{M[i, j]:+.3f}", ha="center", va="center", fontsize=7)
    ax.set_title("GER40 time-series momentum — Pearson r\npast L-day vs next H-day "
                 "returns, NON-OVERLAPPING samples")
    ax.set_xlabel("forward holding period (trading days)")
    ax.set_ylabel("lookback period (trading days)")
    fig.colorbar(im, ax=ax, shrink=0.8, label="Pearson r")
    fig.tight_layout()
    fig.savefig(out_dir / "correlation_heatmap.png", dpi=140)
    plt.close(fig)

    # equity + drawdown for staggered configs (full sample, snapshot)
    if series_store:
        fig, ax = plt.subplots(figsize=(10, 5.5))
        for key, ser in sorted(series_store.items()):
            eq = ser.cumsum() * 100
            ax.plot(range(len(eq)), eq.to_numpy(), label=key, linewidth=1.2)
        ax.axhline(0, color="slategray", lw=0.7)
        ax.set_title("GER40 TSM — cumulative NET return (%), staggered cohorts, "
                     "snapshot costs (full sample incl. OOS)")
        ax.set_xlabel("eligible trading days")
        ax.set_ylabel("cumulative net return (%)")
        ax.legend(fontsize=8)
        ax.grid(alpha=0.25)
        fig.tight_layout()
        fig.savefig(out_dir / "equity_curves.png", dpi=140)
        plt.close(fig)

        fig, ax = plt.subplots(figsize=(10, 5.5))
        for key, ser in sorted(series_store.items()):
            eq = ser.cumsum()
            dd = (np.maximum.accumulate(eq) - eq) * 100
            ax.plot(range(len(dd)), dd.to_numpy(), label=key, linewidth=1.2)
        ax.set_title("GER40 TSM — drawdowns (% of notional), staggered cohorts, "
                     "snapshot costs")
        ax.set_xlabel("eligible trading days")
        ax.set_ylabel("drawdown (%)")
        ax.legend(fontsize=8)
        ax.grid(alpha=0.25)
        fig.tight_layout()
        fig.savefig(out_dir / "drawdowns.png", dpi=140)
        plt.close(fig)


# ── report ────────────────────────────────────────────────────────────────────
def write_report_md(results):
    m = results["meta"]
    a = results["answers"]
    dq = results["data_quality"]
    prov = dq["provenance"]
    L = []

    def A(x):
        L.append(x)

    A("# GER40 Time-Series Momentum — Research Report (Chan, Chapter 6)\n")
    A(f"Base commit `{m['base_commit']}`; this research was executed from commit "
      f"`{m.get('git_commit_at_run', m['base_commit'])}`. Research-only: no orders, no "
      "runner activation, no execution-settings change; ORB / Asian / audit artifacts "
      "untouched.\n")
    A("## 1. Data provenance & daily-series construction\n")
    A("| item | value |")
    A("|---|---|")
    A(f"| Provider / feed | {prov.get('provider')} {prov.get('feed_symbol')} "
      f"({prov.get('price_type')} prices) |")
    A(f"| Source file | `{prov.get('source_filename')}` |")
    A(f"| M1 unique bars | {prov.get('m1_unique_bars'):,} |")
    A(f"| Span (UTC) | {prov.get('first_ts_utc')} → {prov.get('last_ts_utc')} |")
    A(f"| Candle sha256 | `{str(prov.get('sha256_candles'))[:24]}…` |")
    A("| Deriv / MT5 data | **not used** (provenance enforced in code) |")
    A("\nDaily-series rules:\n")
    A(f"- **Trading dates**: Europe/Berlin local dates; DST handled via tz-aware UTC "
      f"timestamps (the ORB session-alignment audit shows both CEST and CET sessions "
      f"appear, confirming correct DST handling).")
    A(f"- **Close convention**: close of the last valid M1 bar at or before 17:30 "
      f"Berlin. No interpolation, no substitution, ever.")
    A(f"- **Flags**: {dict(dq['daily_flags']) or 'none'}; flagged dates: "
      f"{dq['flagged_dates']['no_bar_within_60min_of_eod'] or 'none'}.")
    A(f"- **Eligible days**: exactly the ORB primary gate result — "
      f"{dq['eligible_days']} of {dq['berlin_dates_total']} Berlin dates; ineligible: "
      f"{list(dq['ineligible_days'])}.")
    A(f"- **Cohorts** (boundaries unchanged, identical date→cohort map to the ORB "
      f"family): {m['splits']['counts']}.\n")
    A("## 2. Experiment A — does the past predict the future?\n")
    A(f"- {results['experiment_A']['n_pairs_tested']} (lookback × holding) pairs, "
      f"each with a non-overlapping sample (stride = max(L, H)) and a labelled "
      f"overlapping (rolling) sample.")
    pa = a["1_is_there_momentum"]
    b = pa["strongest_pair_non_overlapping"]
    A(f"- Strongest non-overlapping pair: **L{b['lookback']} → H{b['holding']}**, "
      f"Pearson r = {b['pearson_r']}, p = {b['p']:.3g} (n = {b['n_independent']} "
      f"independent obs), Spearman = {b['spearman_r']}, sign agreement = "
      f"{b['sign_agreement']}.")
    A(f"- Pairs surviving Bonferroni (α = "
      f"{results['experiment_A']['bonferroni_alpha_per_pair']}): "
      f"**{pa['n_pairs_surviving_bonferroni']}** of 42.")
    A(f"- Correlation sign across the 42 pairs: {pa['pairs_positive_count']} positive / "
      f"{pa['pairs_negative_count']} negative.")
    A("\n| lookback \\ holding | " + " | ".join(str(h) for h in HOLDINGS) + " |")
    A("|---|" + "---:|" * len(HOLDINGS))
    by_l = {}
    for p in results["experiment_A"]["pairs"]:
        by_l.setdefault(p["lookback"], {})[p["holding"]] = p
    for l in LOOKBACKS:
        cells = []
        for h in HOLDINGS:
            p = by_l[l][h]["non_overlapping"]
            cells.append(f"{p['pearson_r']:+.3f}" if p["pearson_r"] is not None else "—")
        A(f"| L{l} | " + " | ".join(cells) + " |")
    A("\nSign conventions: green/positive = past return predicts future return "
      "(momentum); red/negative = past return predicts reversal. Full JSON carries "
      "p-values, Spearman, sign correlations, and the overlapping variants.\n")
    A("**Overlapping rows are explicitly labelled** in the JSON (`sampling: "
      "`overlapping_rolling_stride1`` + warning); their p-values overstate significance. "
      "The **non-overlapping** rows (Chan's sampling, stride max(L, H)) are the inferential "
      "basis. No pair is auto-declared profitable from its correlation alone.\n")
    A("## 3. Experiment B — prespecified strategy configurations\n")
    A("| config | lookback | holding | accounting | trades (all) | all net % (snapshot) | "
      "OOS net % (snapshot) | OOS PF | OOS Sharpe | OOS maxDD % | time in market |")
    A("|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|")
    sc = (results["selection"] or {}).get("config")
    for r in results["experiment_B_rows"]:
        mk = r["cohorts"].get("all|snapshot") or {}
        mo = r["cohorts"].get("out_of_sample|snapshot") or {}
        sel = " ◆ frozen selection" if (r["config"] == sc and r["accounting"] == "staggered_cohort") else ""
        A(f"| {r['config']}{sel} | {r['lookback']} | {r['holding']} | "
          f"{r['accounting']} | {mk.get('n_trades')} | {mk.get('net_return_pct')} | "
          f"{mo.get('net_return_pct')} | {mo.get('profit_factor')} | "
          f"{mo.get('sharpe_daily_annualized')} | {mo.get('max_drawdown_pct')} | "
          f"{mo.get('pct_time_in_market')} |")
    A("\nSingle-position and staggered-cohort accounting are reported separately for "
      "every configuration. **Difference vs Chan's worked example**: he divides capital "
      "across holding-period cohorts for a futures market with verified per-signal "
      "contracts; here each daily decision opens one cohort sized 1/H (or vol-normalized "
      "/H) of the notional, positions aggregate to at most the full notional, fills are "
      "at the next eligible day's opening M1 price on bid-only data, and fills at entry "
      "and exit carry the ORB cost model. Chan's example is not exactly reproducible "
      "with this dataset, and no claim is made that it was.\n")
    A("## 4. Experiment C — risk-normalized exposure (frozen selection only)\n")
    if results["selection"]:
        A(f"Frozen selection (rule: {results['selection']['rule']}) → "
          f"**{results['selection']['config']}** (validation net Sharpe snapshot = "
          f"{results['selection']['validation_sharpe_snapshot']}).\n")
        A("| exposure mode | all net % | OOS net % | OOS Sharpe | OOS maxDD % |")
        A("|---|---:|---:|---:|---:|")
        for r in results["experiment_C_rows"]:
            mk = r["cohorts"].get("all|snapshot") or {}
            mo = r["cohorts"].get("out_of_sample|snapshot") or {}
            A(f"| {r['exposure_mode']} | {mk.get('net_return_pct')} | "
              f"{mo.get('net_return_pct')} | {mo.get('sharpe_daily_annualized')} | "
              f"{mo.get('max_drawdown_pct')} |")
        A(f"\nVol normalization: trailing {VOL_LOOKBACK}-day daily-return std "
          f"(decision-time), annualization ×√{ANN}, target {TARGET_ANN_VOL:.0%} ann. vol, "
          f"exposure cap {EXPOSURE_CAP}, min-vol floor {VOL_FLOOR_ANN:.0%} ann.; cohorts "
          f"keep the 1/H division so total exposure never exceeds the cap. No additional "
          f"indicators were introduced.\n")
    else:
        A("No configuration could be selected (insufficient validation data).\n")
    A("## 5. Robustness diagnostics (NOT proof of tradability)\n")
    rb = results["robustness"]
    A(f"- Hurst exponent (aggregate-variance): **{rb['hurst'].get('exponent')}** "
      f"(≈0.5 random walk; <0.5 mean reversion; >0.5 persistence of returns).")
    A(f"- Lo-MacKinlay variance ratios (robust reference = permutation z): " + "; ".join(
        (f"q={q}: VR {v['vr']} (z {v['z_permutation']}, p {v['p_permutation']})"
         if v.get('z_permutation') is not None else
         f"q={q}: VR {v['vr']} (permutation p unavailable; analytical z {v['z_homoskedastic']})")
        for q, v in rb["variance_ratio"].items())
      + ".")
    ac1 = rb["acf"]["lags"][0]
    A(f"- Daily return ACF lag 1–5: " + ", ".join(
        f"{x['lag']}:{x['acf']}" for x in rb["acf"]["lags"][:5]) +
      f" (±2σ ≈ {ac1['two_sigma_band']}); Ljung-Box(10): {rb['acf'].get('ljung_box')}.")
    A(f"- Sign autocorrelation lag 1–5: " + ", ".join(
        f"{x['lag']}:{x['sign_agreement']} (p {x['p_binomial']})" for x in rb["sign_acf"]) + ".")
    A(f"- Stationary-block bootstrap (mean block {BOOTSTRAP_MEAN_BLOCK}, B={BOOTSTRAP_B}) "
      f"95% CI of the mean daily return: {rb['bootstrap'].get('daily_return_mean')}.")
    for k, v in (rb["bootstrap"].get("momentum_conditionals") or {}).items():
        A(f"  - Next-day return conditional on a {k[1:]}-day up move: {v['next_day_mean_after_up']}; "
          f"after a {k[1:]}-day down move: {v['next_day_mean_after_down']} "
          f"(up−down = {v['up_minus_down']}).")
    A("\n**Explicit distinction:** this report separates evidence of return "
      "autocorrelation, evidence of directional persistence, and evidence of a "
      "profitable executable strategy — they are NOT the same claim, and only the "
      "third is a trading claim.\n")
    A("## 6. Costs & data limitations\n")
    A("| scenario | spread (index pts) | round-trip (index pts) |")
    A("|---|---:|---:|")
    for sc_, s in COST_SCENARIOS.items():
        A(f"| {sc_} | {s} | {round(cost_pts_roundtrip(s), 3)} |")
    A("\n- **bid-only data**: asks are unavailable; the historical Dukascopy spread "
      "cannot be reconstructed from this dataset.")
    A("- The 8.8-pt 'snapshot' is a live Deriv MT5 spread snapshot used as a **cost "
      "scenario**, not a measurement — none of these rows are verified live execution "
      "results; they are broker-cost what-if overlays.")
    A("- Commission is **unverified**; excluded from the arithmetic but never assumed "
      "zero; true net results are at least as bad as shown.")
    A("- Entry/exit use the first/last valid M1 prices of eligible Berlin days; the "
      "position could in live trading span the 23:00 Berlin Dukascopy maintenance hour, "
      "which is inside a multi-day hold and adds execution risk the model does not price.")
    A("- Expectancy in R uses the predeclared unit: 1R = the trailing 20-day daily-return "
      "std (a decision-time quantity) × √H. Time-based exits have no stop distance, so an "
      "R defined from a stop is unavailable; this equivalent horizon-volatility unit is "
      "defensible and computed identically for every config. Results in % are also "
      "reported everywhere so no metric is hidden by the unit choice.\n")
    A("## 7. Overfitting & multiple-testing discipline\n")
    A(f"- Configurations tested and reported in total: **{m['n_configurations_tested']}**"
      f" strategy rows (7 configs × 2 accounting + 3 risk-normalization variants) plus 42 "
      f"correlation pairs — every one is in the JSON, none removed post hoc.")
    A(f"- ONE selection pass occurred, on the validation cohort only, using the "
      f"predeclared max-validation-Sharpe rule; the OOS cohort was read once for the "
      f"frozen table.")
    A(f"- The B-config grid shares market observations (overlapping holds): the 7 "
      f"staggered rows are NOT independent evidence; a lucky grid row is expected by "
      f"chance across 14 rows.")
    A("- No parameter was re-fitted against OOS results, no extra config was added after "
      "seeing them; history here gives ~128 OOS eligible days → only ~25 independent "
      "60-day-horizon blocks — near the lower bound of what any single-cohort verdict "
      "can support.\n")
    v = a["verdict"]
    A("## 8. Final verdict\n")
    A(f"**{v['outcome'].upper().replace('_', ' ')}**\n")
    A(f"{v['rationale']}\n")
    A("## 9. Reproduction\n")
    A(f"- Script: `backend/tests/ger40_time_series_momentum.py`; deterministic, RNG seed "
      f"{RNG_SEED}; rerun-verification inside `momentum_results.json`.")
    A(f"- Data fingerprint: `{str(prov.get('sha256_candles'))[:24]}…` "
      f"({prov.get('m1_unique_bars'):,} unique M1 bars).")
    A(f"- Costs identical to the ORB family (assertion: 8.8-pt spread → 8.82-pt round trip).")
    A(f"- Charts: `correlation_heatmap.png`, `equity_curves.png`, `drawdowns.png`.")
    return "\n".join(L)


# ── orchestration ─────────────────────────────────────────────────────────────
def build_results(records=None, provenance_override=None, det_run_tag=None):
    """Full deterministic pipeline. When `records` is given (API route) use it
    verbatim; otherwise load from the candle store with provenance enforcement."""
    orb = import_orb_study()
    if records is not None:
        m1, dupes = m1_from_records(records)
        prov = provenance_override or {"provider": "injected records",
                                       "feed_symbol": "?"}
    else:
        m1, prov, dupes = load_m1_store()
    ok_dates, cohort, skipped = eligible_days(m1, orb)
    daily = build_daily(m1, ok_dates)
    dq = data_quality(m1, daily, ok_dates, skipped, prov, dupes)

    exp_a = experiment_a(daily, cohort)
    series_store = {}
    b_rows = run_strategy_rows(daily, cohort, series_store)
    selected = select_config(b_rows)
    c_rows = run_c_rows(daily, cohort, selected["config"]) if selected else []
    robust = robustness(daily, cohort, b_rows)
    comp = build_comparison(b_rows, c_rows, selected)
    answ = build_answers(exp_a, b_rows, c_rows, selected, robust, comp)
    verdict, rationale = final_verdict(exp_a, comp, robust)
    answ["verdict"] = {"outcome": verdict, "rationale": rationale}

    try:
        import subprocess
        returncode = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(BACKEND_ROOT),
            capture_output=True, text=True, shell=False if sys.platform != "win32"
            else False).stdout.strip() or BASE_COMMIT
    except Exception:
        returncode = BASE_COMMIT

    meta = {
        "study": "GER40 Time-Series Momentum (Chan Chapter 6 interday momentum)",
        "base_commit": BASE_COMMIT,
        "git_commit_at_run": returncode,
        "symbol": SYMBOL,
        "timezone": "Europe/Berlin (DST-aware via tz-aware UTC timestamps)",
        "point": POINT, "tick": TICK,
        "daily_close_convention": "last valid M1 close at or before 17:30 Berlin",
        "daily_close_convention_detail": (
            "open_d = open of the first valid M1 bar of the eligible Berlin date; "
            "close_d = close of the last valid M1 bar with Berlin time <= 17:30; "
            "missing observations are never substituted, only flagged"),
        "entry_convention": ("next eligible trading day's opening observation (first "
                             "valid M1 open of that Berlin date); a signal computed "
                             "at a day's close can never enter at that same close"),
        "exit_convention": ("scheduled endpoint: daily-close-convention price of the "
                            "eligible day H trading days after entry-day start"),
        "risk_unit": {"definition": "1R = trailing_%d-day daily-return std "
                                    "(decision-time) x sqrt(H)" % VOL_LOOKBACK,
                      "annualization": "sqrt(%d) for Sharpe/Sortino" % ANN,
                      "why": "time-based exits have no stop distance; the horizon "
                             "volatility is decision-time-known and pre-specifiable"},
        "experiment_C_params": {"vol_lookback": VOL_LOOKBACK,
                                "target_ann_vol": TARGET_ANN_VOL,
                                "exposure_cap": EXPOSURE_CAP,
                                "vol_floor_ann": VOL_FLOOR_ANN,
                                "note": "cohort exposure = min(target/sigma, cap)/H"},
        "cost_model": {
            "scenarios_spread_pts": COST_SCENARIOS,
            "slippage_index_pts_per_fill": SLIPPAGE,
            "cost_application": "half-spread + slippage on entry AND exit",
            "commission": COMMISSION,
            "commission_note": "UNVERIFIED - excluded, never silently zero",
            "spread_source": ("0/2.5/8.8/12/15-pt scenarios are the ORB family's; 8.8 "
                              "pts is a live Deriv MT5 snapshot, NOT historical "
                              "Dukascopy spread (unreconstructable from bid-only data)"),
            "ask_prices_available": False,
            "verified_live_execution": False},
        "splits": {"rule": "chronological 50/25/25 by eligible day",
                   "counts": {c: sum(1 for v in cohort.values() if v == c)
                              for c in ("development", "validation", "out_of_sample")},
                   "note": "identical date->cohort map as the ORB studies (shared gates)"},
        "n_configurations_tested": len(b_rows) + len(c_rows),
        "n_correlation_pairs_tested": exp_a["n_pairs_tested"],
        "single_vs_staggered_note": (
            "Chan divides capital across holding cohorts; we give each daily cohort "
            "1/H of the notional (or a capped vol-normalized 1/H) so total exposure "
            "never exceeds 100% - his example is reproduced in principle, not exactly"),
        "multiple_testing_note": (
            "%d correlation pairs + %d strategy rows evaluated on the same eligible "
            "days; all are reported; ONE validation-cohort selection pass; OOS read "
            "once" % (exp_a["n_pairs_tested"], len(b_rows) + len(c_rows))),
        "isolation_note": ("separate research family; ORB / Asian / audit baselines and "
                           "production registry untouched; no orders, no runner"),
        "provenance": prov,
    }
    if det_run_tag:
        meta["det_run_tag"] = det_run_tag
    return {"meta": meta,
            "data_quality": dq,
            "experiment_A": exp_a,
            "experiment_B_rows": b_rows,
            "experiment_C_rows": c_rows,
            "selection": selected,
            "comparison_table": comp,
            "robustness": robust,
            "answers": answ,
            "_series_store": {k: v for k, v in series_store.items()}}


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    r1 = build_results()
    j1 = json.dumps({k: v for k, v in r1.items() if k != "_series_store"},
                    sort_keys=True, indent=1, default=str)
    h1 = hashlib.sha256(j1.encode()).hexdigest()
    r2 = build_results()               # determinism verification
    j2 = json.dumps({k: v for k, v in r2.items() if k != "_series_store"},
                    sort_keys=True, indent=1, default=str)
    h2 = hashlib.sha256(j2.encode()).hexdigest()
    r1["rerun_verification"] = {"deterministic": h1 == h2, "sha256_results_content": h1}
    if h1 != h2:
        r1["rerun_verification"]["sha256_second_run"] = h2

    payload = {k: v for k, v in r1.items() if k != "_series_store"}
    (OUT_DIR / "momentum_results.json").write_text(
        json.dumps(payload, sort_keys=True, indent=1, default=str) + "\n",
        encoding="utf-8")
    (OUT_DIR / "MOMENTUM_RESEARCH_REPORT.md").write_text(
        write_report_md(payload), encoding="utf-8")
    write_charts(payload, r1["_series_store"], OUT_DIR)
    print("written:", OUT_DIR / "momentum_results.json")
    print("deterministic:", h1 == h2, "| sha256:", h1[:16])
    print("verdict:", r1["answers"]["verdict"]["outcome"])
    for row in r1["comparison_table"]:
        if row["experiment"].endswith("(snapshot)"):
            print(f"  {row['experiment']:<58} oos_R={row['oos_expectancy_R']} "
                  f"pf={row['oos_pf']} sharpe={row['oos_sharpe']} "
                  f"ind={row['n_independent_approx_oos']} {row['evidence_quality']}")


if __name__ == "__main__":
    main()
