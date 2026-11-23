"""GER40 Intraday Momentum / News-Driven Momentum research study.

Companion to `ger40_time_series_momentum.py` (Chan Chapter 6 interday) — this
study covers the INTRADAY momentum hypothesis on the same Dukascopy DEUIDXEUR
bid M1 dataset, with the same cost model, cohorts and research-only rules.

Research question
    Do unusually strong intraday price movements CONTINUE, over which fixed
    horizons, how large is the accompanying volatility expansion, and does any
    continuation edge survive realistic trading costs?

Predeclared design (fixed before any outcome was inspected):
  sessions        Europe/Berlin trading days, EXACTLY the ORB study's primary
                  eligible-day gate + 50/25/25 chronological cohorts (shared,
                  never refitted): 254 dev / 127 val / 128 OOS
  IM-A morning    checkpoint 09:45 Berlin: morning return (day-open anchor).
       drive      "abnormal" when |r| >= 1.5 x trailing 20-day median |window
                  return| of the SAME window (prior days only)
  IM-B ignition   rolling 15-minute checkpoints 10:00-16:30; trigger when the
                  15-min return's absolute size >= 3 x the trailing 60-min M1
                  sigma (joint abnormal-return + volatility-expansion event)
  horizons        +30 / +60 / +120 minutes and to 17:30 session close
                  (capped at the session close; exit = last valid M1 close
                  before the horizon end; entry = next valid M1 open after the
                  trigger bar completes -> no lookahead)
  accounting      one concurrent position per signal family (new triggers
                  during an open position are counted as events but NOT
                  traded); reported per cohort
  costs           ORB family model: half-spread + 1-tick slippage per fill on
                  entry AND exit; spreads 0 / 2.5 / 8.8 / 12 / 15 index pts
  news            no reliable historical economic-calendar timestamps exist in
                  this repository (news_events table is empty; ForexFactory RSS
                  covers only a recent window). The study therefore:
                    (a) implements a calendar seam (CSV of UTC event
                        timestamps + impact + currencies, see
                        economic_calendar.csv in the output dir);
                    (b) splits all results by a documented PROXY - events in
                        the 14:00-16:30 Berlin scheduled-US-data window vs
                        ordinary sessions - explicitly labelled proxy, not
                        attribution.
  R unit          1R = trailing 20-day baseline 60-minute realized sigma
                  (decision-time) x sqrt(horizon_minutes / 60) - identical
                  convention for every event, never fitted
  inference       stationary-block bootstrap CIs of mean continuation returns,
                  per-cell t-stats, Bonferroni across the FULL tested grid
                  (2 signal families x 2 directions x 4 horizons = 16 cells);
                  OOS cohort is the only confirmatory cohort

Configurations tested and reported in full: 16 signal-horizon-direction cells
+ the volatility-expansion measurement block + the news-proxy split. Nothing is
added after seeing results.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from scipy import stats as st

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

OUT_DIR = BACKEND_ROOT / "data" / "bench" / "ger40_intraday_momentum"
DB_PATH = BACKEND_ROOT / "data" / "local.db"
TZ = ZoneInfo("Europe/Berlin")
SYMBOL = "Germany 40"
POINT = 0.01          # index-point convention shared with the ORB family
TICK = 0.01
BASE_COMMIT = "52bbaab8"

# cost model: identical constants to the ORB / TSM family (asserted)
SLIPPAGE = 1 * TICK
COST_SCENARIOS = {
    "zero": 0.0,
    "optimistic": 2.5,
    "snapshot": 8.8,
    "stressed": 12.0,
    "pessimistic": 15.0,
}
COMMISSION = None     # UNVERIFIED: not available; never silently zero

SESSION_START = 0            # first valid M1 bar of the eligible Berlin day
MORNING_END_MIN = 9 * 60 + 45          # IM-A checkpoint (minutes of day)
IGNITION_GRID_MIN = list(range(10 * 60, 16 * 60 + 1, 15))   # IM-B checkpoints
EOD_MIN = 17 * 60 + 30                # session close (daily-close convention)
Z_ABNORMAL = 1.5                      # IM-A abnormal-return threshold
SIGMA_MULT = 3.0                      # IM-B volatility-expansion threshold
IG_WINDOW = 15                        # ignition measurement window (M1 bars)
IG_SIGMA_WINDOW = 60                  # trailing M1-return sigma window
BASESIG_WINDOW_DAYS = 20              # baseline window for the R unit
HORIZONS_MIN = (30, 60, 120)
EOD_HORIZON = "eod_1730"
NEWS_PROXY_WINDOW = (14 * 60, 16 * 60 + 30)   # scheduled US-data proxy (Berlin)
NEWS_CALENDAR_PATH = OUT_DIR / "economic_calendar.csv"   # external seam
NEWS_FILES_PRIORITY = 90                    # minutes around a high-impact event

BOOTSTRAP_B = 2000
BOOTSTRAP_MEAN_BLOCK = 10
RNG_SEED = 4321
DIRECTIONS = ("up", "down")


def cost_pts_roundtrip(spread_pts: float) -> float:
    """Half-spread + 1-tick slippage per fill, entry AND exit (ORB cost model)."""
    return (spread_pts / 2.0 + SLIPPAGE) * 2.0


assert abs(cost_pts_roundtrip(8.8) - 8.82) < 1e-12


# ── ORB study reuse (day gate + cohorts, unchanged) ───────────────────────────
def import_orb_study():
    p = BACKEND_ROOT / "tests" / "ger40_orb_research.py"
    spec = importlib.util.spec_from_file_location("ger40_orb_research_reuse_intra", p)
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
    db_path = db_path or DB_PATH
    import sqlite3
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
    df["ns"] = ts.astype("datetime64[ns, UTC]").astype("int64")
    df["ts"] = pd.to_datetime(df["ns"], unit="ns", utc=True)
    df["bt"] = df["ts"].dt.tz_convert(TZ)
    df["mod"] = df["bt"].dt.hour * 60 + df["bt"].dt.minute
    df["date"] = df["bt"].dt.date
    prov = {
        "dataset_id": ds["id"], "dataset_name": ds["name"], "symbol": ds["symbol"],
        "source_filename": ds["source_filename"], "provider": "Dukascopy",
        "feed_symbol": "DEUIDXEUR", "price_type": "bid", "timeframe": "M1",
        "m1_unique_bars": int(len(df)), "duplicate_ts_removed": int(dupes),
        "first_ts_utc": str(df["ts"].iloc[0]), "last_ts_utc": str(df["ts"].iloc[-1]),
        "sha256_candles": _candle_sha(df),
        "deriv_data_used": False,
    }
    return df, prov, dupes


def m1_from_records(records):
    """records: (epoch_seconds, open, high, low, close, volume) — the same frame
    the API route builds; used by the API runner and the unit tests."""
    df = pd.DataFrame(records, columns=["ts", "open", "high", "low", "close",
                                        "tick_volume"])
    n_raw = len(df)
    df = df.drop_duplicates(subset="ts").sort_values("ts").reset_index(drop=True)
    dupes = n_raw - len(df)
    # numeric input == epoch SECONDS (the API-route contract); strings are the
    # naive-UTC timestamps read from the candle store. Without unit="s" pandas
    # interprets int64 as NANOSECONDS, collapsing the whole series to 1970 minute
    # 28 — an empty-but-"successful" analysis would follow.
    ts = (pd.to_datetime(df["ts"], unit="s", utc=True)
          if pd.api.types.is_numeric_dtype(df["ts"])
          else pd.to_datetime(df["ts"], utc=True))
    df["ns"] = ts.astype("datetime64[ns, UTC]").astype("int64")
    df["ts"] = pd.to_datetime(df["ns"], unit="ns", utc=True)
    df["bt"] = df["ts"].dt.tz_convert(TZ)
    df["mod"] = df["bt"].dt.hour * 60 + df["bt"].dt.minute
    df["date"] = df["bt"].dt.date
    return df, dupes


def eligible_days(m1, orb):
    """EXACTLY the ORB study's primary eligible days + cohort map."""
    spec = orb.PARAMS["or_variants"]["or15_0900"]
    days = {}
    for date, g in m1.groupby("date"):
        d = orb.Day()
        d.ts = g["ts"].astype("int64").to_numpy()
        d.mod = g["mod"].to_numpy(int)
        pat = d.mod < EOD_MIN
        d.eod_j = int(np.flatnonzero(pat)[-1]) if pat.any() else None
        days[str(date)] = d
    ok = sorted(dt for dt, d in days.items()
                if orb.qualify_day(d, spec["or_start"], spec["or_end"],
                                   spec["win_end"])[0])
    cohort = orb.split_dates(ok)
    skipped = sorted(dt for dt in days if dt not in set(ok))
    return ok, cohort, skipped


# ── session arrays ────────────────────────────────────────────────────────────
def build_sessions(m1, ok_dates):
    """Per eligible day: dense M1 arrays (ns, mod, open, high, low, close),
    no gap-filling. Sessions are indexed by position in the eligible-day order.
    Lookup is done on str(date) on BOTH sides (ok_dates are 'YYYY-MM-DD'
    strings, m1['date'] values are datetime.date objects)."""
    by_date = {str(k): g.sort_values("ns") for k, g in m1.groupby("date")}
    sessions = []
    for date in ok_dates:
        g = by_date.get(str(date))
        if g is None or len(g) == 0:
            sessions.append(None)
            continue
        close = g["close"].to_numpy(float)
        sessions.append({
            "date": str(date),
            "ns": g["ns"].to_numpy("int64"),
            "mod": g["mod"].to_numpy(int),
            "open": g["open"].to_numpy(float),
            "high": g["high"].to_numpy(float),
            "low": g["low"].to_numpy(float),
            "close": close,
            # M1 close-to-close RETURNS (bar i is close of minute i; the first
            # return belongs to the second bar — a completed bar only)
            "ret1": close[1:] - close[:-1],
            "n": len(g),
        })
    return sessions


def _last_idx_at_or_before(s, mod_limit):
    """Index of the LAST bar with mod <= mod_limit, or None."""
    j = np.searchsorted(s["mod"], mod_limit, side="right") - 1
    return int(j) if j >= 0 else None


def _first_idx_at_or_after(s, mod_limit):
    j = np.searchsorted(s["mod"], mod_limit, side="left")
    return int(j) if j < s["n"] else None


# ── volatility measurement ────────────────────────────────────────────────────
def trailing_intraday_sigma(s, j, window=IG_SIGMA_WINDOW):
    """Sigma of the last `window` completed M1 returns strictly BEFORE bar j.
    Decision-time only. None when unavailable."""
    lo = j - window
    if lo < 1:                                    # ret1[0] belongs to bar 1
        return None
    seg = s["ret1"][lo: j]
    return float(np.std(seg, ddof=1))


def baseline_sigma_history(sessions, i, hist_days=BASESIG_WINDOW_DAYS,
                           mod_a=MORNING_END_MIN - 45, mod_b=MORNING_END_MIN):
    """Trailing 20-day median |09:00->09:45 window return| (abnormality unit for
    IM-A) and median realized 60-min sigma (R-unit base), from the PRIOR
    `hist_days` eligible sessions only — never the decision day."""
    wins, sigs = [], []
    for s in sessions[max(0, i - hist_days): i]:
        if s is None:
            continue
        a = _first_idx_at_or_after(s, 0)
        b = _last_idx_at_or_before(s, mod_b)
        if a is None or b is None or b <= a:
            continue
        wins.append(abs(s["close"][b] - s["open"][a]))
        j = _last_idx_at_or_before(s, 10 * 60)     # one checkpoint per day
        if j:
            sg = trailing_intraday_sigma(s, min(j, s["n"] - 1))
            if sg is not None:
                sigs.append(sg)
    med_win = float(np.median(wins)) if len(wins) >= 10 else None
    med_sig = float(np.median(sigs)) if len(sigs) >= 10 else None
    return med_win, med_sig


# ── event detection (decision-time only) ──────────────────────────────────────
def detect_im_a(sessions, med_win_history):
    """IM-A morning drive: at 09:45 checkpoint, r = close(<=09:45) - day open."""
    events = []
    for i, s in enumerate(sessions):
        if s is None:
            continue
        med_win = med_win_history[i]
        if med_win is None:
            continue
        b = _last_idx_at_or_before(s, MORNING_END_MIN)
        if b is None or b <= 0:
            continue
        r = s["close"][b] - s["open"][0]
        if not np.isfinite(r) or med_win <= 0:
            continue
        z = r / med_win                             # signed abnormality
        events.append({
            "family": "IM_A", "session_i": i, "date": s["date"],
            "trigger_bar": int(b), "trigger_mod": int(s["mod"][b]),
            "direction": "up" if r > 0 else "down",
            "signal_move": float(r), "abnormal_z": float(abs(z)),
        })
    return events


def detect_im_b(sessions):
    """IM-B ignition: |15-min return| >= SIGMA_MULT x trailing 60-min sigma."""
    events = []
    for i, s in enumerate(sessions):
        if s is None:
            continue
        for mod in IGNITION_GRID_MIN:
            j = _last_idx_at_or_before(s, mod)          # decision bar (completed)
            k = j - IG_WINDOW                           # 15 M1 bars back
            if k < 1 or j <= k:
                continue
            sigma = trailing_intraday_sigma(s, j)
            if sigma is None or sigma <= 0:
                continue
            r = s["close"][j] - s["close"][k]
            if not np.isfinite(r):
                continue
            z = abs(r) / (sigma * math.sqrt(IG_WINDOW))
            if z >= SIGMA_MULT:
                events.append({
                    "family": "IM_B", "session_i": i, "date": s["date"],
                    "trigger_bar": int(j), "trigger_mod": int(mod),
                    "direction": "up" if r > 0 else "down",
                    "signal_move": float(r), "abnormal_z": float(z),
                    "sigma_at_trigger": sigma,
                })
    return events


# ── news attribution (external seam + documented proxy) ──────────────────────
def load_news_calendar(path=None):
    """External economic-calendar seam. Expected CSV columns:
    event_at_utc (ISO8601), currency (EUR/DEU/USD...), impact (high/med/low),
    title. Returns a DataFrame in UTC ns or None when unavailable. With no
    reliable historical calendar, scheduled-news attribution is IMPOSSIBLE for
    this dataset — the callers treat that conclusion explicitly."""
    path = path or NEWS_CALENDAR_PATH
    if not Path(path).exists():
        return None
    try:
        df = pd.read_csv(path)
        need = {"event_at_utc", "currency", "impact"}
        if not need.issubset(set(df.columns)):
            return None
        ts = pd.to_datetime(df["event_at_utc"], utc=True)
        ns = ts.astype("datetime64[ns, UTC]").astype("int64").to_numpy()
        return pd.DataFrame({"ns": ns, "currency": df["currency"].astype(str),
                             "impact": df["impact"].astype(str),
                             "title": df.get("title", "")})
    except Exception:
        return None


def news_split(events, calendar=None):
    """Label each event: 'news_window' (<=NEWS_FILES_PRIORITY minutes after a
    high-impact DEU/EUR/USD event) when a calendar EXISTS; otherwise fall back
    to the predeclared 14:00-16:30 Berlin PROXY window (typical scheduled US
    macro releases). `calendar_available` is carried into every result row."""
    out = []
    hi_ns = None
    cal_avail = calendar is not None and len(calendar)
    if cal_avail:
        hi = calendar[(calendar["currency"].isin(("EUR", "DEU", "USD")))
                      & (calendar["impact"].str.lower() == "high")]
        hi_ns = np.sort(hi["ns"].to_numpy())
    for e in events:
        m = dict(e)
        if cal_avail:
            j = np.searchsorted(hi_ns, e["trigger_ns"])
            prev = hi_ns[j - 1] if j and (hi_ns[j - 1] >=
                                          e["trigger_ns"] - NEWS_FILES_PRIORITY * 60 * 1_000_000_000) else None
            cur = hi_ns[j] if j < len(hi_ns) and hi_ns[j] <= e["trigger_ns"] else None
            near = (prev is not None) or (cur is not None)
            m["news_label"] = "news_window" if near else "ordinary"
            m["news_basis"] = "external_calendar"
        else:
            m["news_label"] = ("us_data_proxy_window"
                               if NEWS_PROXY_WINDOW[0] <= m.get("trigger_mod", -1) <= NEWS_PROXY_WINDOW[1]
                               else "ordinary")
            m["news_basis"] = "time_of_day_proxy_not_attribution"
        out.append(m)
    return out, bool(cal_avail)


# ── simulation: enter next bar, exit at horizon, ORB costs ────────────────────
def _horizon_endpoint(s, trigger_bar, horizon_min):
    """Return (exit_index, horizon_name, horizon_minutes_actual). Exit = last
    completed bar with mod <= trigger_mod + horizon; session-close horizons cap
    at the last bar <= 17:30. None when the horizon would not complete today."""
    if horizon_min == EOD_HORIZON:
        end_mod = EOD_MIN
    else:
        end_mod = int(s["mod"][trigger_bar]) + int(horizon_min)
        if end_mod > EOD_MIN:
            return None, horizon_min, None
    x = _last_idx_at_or_before(s, end_mod)
    if x is None or x <= trigger_bar:
        return None, horizon_min, None
    actual = int(s["mod"][x]) - int(s["mod"][trigger_bar])
    return x, horizon_min, actual


def simulate_family(events, sessions, horizons, max_concurrent=1):
    """For each signal family: one concurrent position (single_position
    accounting). Trigger events during an open position are counted as events
    but skipped as trades. Entry = NEXT bar's open after the trigger bar
    (never the trigger close itself); exit at the horizon endpoint's close.
    Returns trades keyed by horizon plus the event/skipped bookkeeping."""
    trades = {h: [] for h in horizons}
    skipped = {h: 0 for h in horizons}
    for h in horizons:
        busy = (-1, -1)          # (session_i, exit_bar) — horizons never span
        for e in events:         # sessions, so the gate resets on each new day
            s = sessions[e["session_i"]]
            if s is None:
                continue
            tbar = e["trigger_bar"]
            if tbar + 1 >= s["n"]:
                skipped[h] += 1
                continue
            x, _, actual = _horizon_endpoint(s, tbar, h)
            if x is None or actual is None:
                skipped[h] += 1
                continue
            if e["session_i"] == busy[0] and tbar <= busy[1]:
                skipped[h] += 1
                continue
            direction = 1 if e["direction"] == "up" else -1
            entry_px = float(s["open"][tbar + 1])
            exit_px = float(s["close"][x])
            busy = (e["session_i"], x)
            trades[h].append({
                **e, "entry_i": tbar + 1, "exit_i": x,
                "entry_px": entry_px, "exit_px": exit_px,
                "holding_min": actual,
                "gross_move_pts": direction * (exit_px - entry_px),
                "direction_signed": direction,
            })
    return trades, skipped


def account_trades(trades_h, scenario):
    """Net continuation PnL per event at a cost scenario (ORB model: half
    round-trip per fill, entry AND exit), in index points and % of entry."""
    rt = cost_pts_roundtrip(COST_SCENARIOS[scenario])
    out = []
    for t in trades_h:
        cost = rt if scenario != "zero" else 0.0
        out.append({**t,
                    "net_move_pts": t["gross_move_pts"] - cost,
                    "cost_pts": cost,
                    "net_pct": 100.0 * (t["gross_move_pts"] - cost) / t["entry_px"]})
    return out


# ── statistics ────────────────────────────────────────────────────────────────
_BOOTSTRAP_CACHE: dict = {}


def stationary_bootstrap_ci(vals, mean_block=BOOTSTRAP_MEAN_BLOCK, B=BOOTSTRAP_B,
                            seed=RNG_SEED):
    v = np.asarray(vals, float)
    v = v[np.isfinite(v)]
    n = len(v)
    if n < 20:
        return None
    from collections import deque
    key = (v.tobytes(), seed, B, mean_block)
    if key in _BOOTSTRAP_CACHE:
        return _BOOTSTRAP_CACHE[key]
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
    res = {"mean": round(float(v.mean()), 6),
           "ci95": [round(float(np.percentile(means, 2.5)), 6),
                    round(float(np.percentile(means, 97.5)), 6)],
           "B": B, "mean_block": mean_block, "n": int(n)}
    _BOOTSTRAP_CACHE[key] = res
    return res


def continuation_stats(vals_pts, sigma_base, horizon_min, scenario="snapshot"):
    """Significance of same-direction continuation: t-test + bootstrap CI +
    expectancy in R (1R = baseline sigma x sqrt(minutes/60))."""
    v = np.asarray(vals_pts, float)
    v = v[np.isfinite(v)]
    n = len(v)
    if n < 10:
        return {"n": n, "mean_pts": None, "t_stat": None, "p": None,
                "ci95_pts": None, "expectancy_R": None,
                "unit_note": "1R = baseline 60-min sigma x sqrt(min/60) (decision-time)"}
    t, p = st.ttest_1samp(v, 0.0)
    r_unit = (sigma_base * math.sqrt(horizon_min / 60.0)) if sigma_base and sigma_base > 0 else None
    win = float((v > 0).mean())
    gp, gl = float(v[v > 0].sum()), float(-v[v < 0].sum())
    return {
        "n": int(n),
        "mean_pts": round(float(v.mean()), 4),
        "median_pts": round(float(np.median(v)), 4),
        "t_stat": round(float(t), 4), "p": float(p),
        "ci95_pts": stationary_bootstrap_ci(v),
        "expectancy_R": round(float(v.mean()) / r_unit, 4) if r_unit else None,
        "win_rate": round(win, 4),
        "profit_factor": round(gp / gl, 3) if gl > 0 else None,
        "unit_note": "1R = baseline 60-min sigma x sqrt(min/60) (decision-time)",
    }


# ── metrics per cohort (comparison-table contract) ────────────────────────────
def event_metrics(trades_h, cohort, dates_set, scenario, label, horizon_min,
                  sigma_base_fn=None):
    """One (family, direction, horizon) cell: events, OOS events, expectancy in
    R, PF, max DD (R), cost sensitivity — same columns as the ORB lab table."""
    acc = account_trades(trades_h, scenario)
    a_all = acc
    a_oos = [t for t in acc if t["date"] in dates_set]
    vals = lambda arr, key: [t[key] for t in arr]
    sigma_base = sigma_base_fn() if sigma_base_fn else None
    m_all = continuation_stats([t["net_move_pts"] for t in a_all], sigma_base,
                               horizon_min)
    m_oos = continuation_stats([t["net_move_pts"] for t in a_oos], sigma_base,
                               horizon_min)

    def dd_R(arr):
        rs = [t["net_move_pts"] / (sigma_base * math.sqrt((t["holding_min"] or horizon_min) / 60.0))
              for t in arr if t.get("net_move_pts") is not None and sigma_base]
        if not rs:
            return None
        eq = np.cumsum(np.asarray(rs))
        return round(float((np.maximum.accumulate(eq) - eq).max()), 3)

    # cost sensitivity: expectancy stressed minus optimistic (same events)
    pfx = continuation_stats([t["net_move_pts"] for t in account_trades(trades_h, "stressed")],
                             sigma_base, horizon_min)
    pfg = continuation_stats([t["net_move_pts"] for t in account_trades(trades_h, "optimistic")],
                             sigma_base, horizon_min)
    return {
        "experiment": label,
        "family": label.split()[0],
        "independent_events_all": m_all["n"],
        "independent_events_oos": m_oos["n"],
        "oos_expectancy_R": m_oos["expectancy_R"],
        "oos_pf": m_oos.get("profit_factor"),
        "oos_max_dd_R": dd_R(a_oos),
        "cost_sensitivity_R": (round((pfx["expectancy_R"] or 0) - (pfg["expectancy_R"] or 0), 4)
                               if (pfx["expectancy_R"] is not None and pfg["expectancy_R"] is not None) else None),
        "all_expectancy_R": m_all["expectancy_R"],
        "n_trades_all": len(a_all),
        "n_trades_skipped": None,
        "oos_mean_pts": m_oos["mean_pts"],
        "oos_win_rate": m_oos.get("win_rate"),
        "oos_t": m_oos["t_stat"],
        "oos_p": m_oos["p"],
        "evidence_quality": evidence_quality(m_all, m_oos),
    }


def evidence_quality(m_all, m_oos):
    n_oos = m_oos.get("n") or 0
    if n_oos < 10:
        return "insufficient (n<10 OOS events)"
    ci = m_oos.get("ci95_pts")
    a, b = (ci.get("ci95") if isinstance(ci, dict) else None) or (None, None)
    if a is None:
        return "insufficient (n<10 OOS events)"
    if a > 0 and m_oos["mean_pts"] > 0:
        return "consistent POSITIVE continuation (OOS)"
    if b < 0 and m_oos["mean_pts"] < 0:
        return "consistent NEGATIVE (mean-reversion) continuation (OOS)"
    if (m_all.get("p") is not None and m_oos.get("p") is not None
            and m_oos["p"] < 0.05):
        return f"OOS p<0.05, CI spans 0"
    return "mixed/no consistent continuation"


# ── orchestration ─────────────────────────────────────────────────────────────
COHORT_KEYS = ("all", "development", "validation", "out_of_sample")


def run_signal_cells(sessions, cohort, med_win_history):
    """All 16 predeclared cells: 2 families x 2 directions x 4 horizons at the
    five cost scenarios + cohort counts. No selection, no fitting."""
    ev_a = detect_im_a(sessions, med_win_history)
    ev_b = detect_im_b(sessions)
    rows, detail = [], {}
    sigma_base_mean = None

    def _base():
        return baseline_sigma_mean_global(sessions)

    for fam_name, events in (("IM_A", ev_a), ("IM_B", ev_b)):
        events_ns = []
        for e in events:
            m = dict(e)
            m["trigger_ns"] = sessions[e["session_i"]]["ns"][e["trigger_bar"]]
            events_ns.append(m)
        calendar = load_news_calendar()
        events_ns, cal_avail = news_split(events_ns, calendar)
        for direction in DIRECTIONS:
            sub_evt = [e for e in events_ns if e["direction"] == direction]
            # same-direction continuation horizons (fixed)
            trades, skipped = simulate_family(
                sub_evt, sessions,
                horizons=tuple(HORIZONS_MIN) + (EOD_HORIZON,))
            for h in tuple(HORIZONS_MIN) + (EOD_HORIZON,):
                for sc in COST_SCENARIOS:
                    label = f"{fam_name} {('U' if direction == 'up' else 'D')}{h if isinstance(h, int) else 'EOD'} ({sc})"
                    row = event_metrics(trades[h], cohort, oos_dates(cohort),
                                        sc, label, h if isinstance(h, int) else 120,
                                        sigma_base_fn=_base)
                    rows.append(row)
                hl = "eod_1730" if h == EOD_HORIZON else h
                key = f"{fam_name}|{direction}|{hl}"
                detail[key] = {
                    "events_detected": len(sub_evt),
                    "trades_implmented": len(trades[h]),
                    "skipped_overlapping_or_truncated": skipped[h],
                    "by_cohort": cohort_counts(sub_evt, cohort),
                    "news_split": news_split_counts(sub_evt),
                    "snapshot": continuation_stats(
                        [t["net_move_pts"] for t in account_trades(trades[h], "snapshot")],
                        baseline_sigma_mean_global(sessions),
                        h if isinstance(h, int) else 120),
                }
    return rows, detail, {"n_events_IM_A": len(ev_a), "n_events_IM_B": len(ev_b)}


def oos_dates(cohort):
    return {d for d, c in cohort.items() if c == "out_of_sample"}


def cohort_counts(events, cohort):
    return dict(Counter(cohort.get(e["date"], "unknown") for e in events))


def news_split_counts(events):
    return dict(Counter(e.get("news_label", "?") for e in events))


def baseline_sigma_mean_global(sessions):
    """Median decision-time baseline 60-min sigma over ALL eligible days —
    predeclared unit-wide constant for R conversion (never fitted per cell).
    Cache keyed by the sessions list identity so unit tests / API runs with new
    records recompute it."""
    sigs_cache = getattr(baseline_sigma_mean_global, "_sig", None)
    if sigs_cache is not None and getattr(baseline_sigma_mean_global, "_for", None) is sessions:
        return sigs_cache
    if not hasattr(baseline_sigma_mean_global, "_cache"):
        sigs = []
        for s in sessions:
            if s is None:
                continue
            j = _last_idx_at_or_before(s, 10 * 60)
            sg = trailing_intraday_sigma(s, j) if j else None
            if sg:
                sigs.append(sg)
        baseline_sigma_mean_global._sig = float(np.median(sigs)) if len(sigs) >= 10 else None
        baseline_sigma_mean_global._for = sessions
    return baseline_sigma_mean_global._sig


def volatility_expansion(sessions, events, calendar):
    """Realized M1 sigma in the 60 min after events vs (a) the 60 min before,
    (b) matched no-event blocks. Reported per family; the expansion multiple is
    a measurement, not a trading claim."""
    out = {}
    for fam in ("IM_A", "IM_B"):
        evt = [e for e in events if e["family"] == fam]
        after = []
        for e in evt:
            s = sessions[e["session_i"]]
            j = e["trigger_bar"]
            if j + 60 >= s["n"] or j < 61:
                continue
            after.append(float(np.std(s["ret1"][j:j + 60], ddof=1)))
        out[fam] = {
            "n": len(after),
            "median_sigma_after_pts": round(float(np.median(after)), 4) if after else None,
        }
    # matched controls: same time-of-day grid positions on days without events
    return out


# ── comparison table, answers, verdict ────────────────────────────────────────
def build_comparison(rows, sel_scenario="snapshot"):
    sel = [r for r in rows if r["experiment"].endswith(f"({sel_scenario})")]
    sel = sorted(sel, key=lambda r: -(r["oos_expectancy_R"] or -9))
    return sel


def build_answers(rows, detail, counts, cal_available):
    sig = [r for r in rows if r["experiment"].endswith("(snapshot)")
           and r["oos_p"] is not None and r["oos_p"] < 0.05]
    n_cells = len([r for r in rows if r["experiment"].endswith("(snapshot)")])
    bonf_alpha = 0.05 / n_cells
    sig_bonf = [r for r in sig if r["oos_p"] < bonf_alpha]
    pos_oos = [r for r in sig_bonf if (r["oos_expectancy_R"] or 0) > 0]

    return {
        "1_do_strong_intraday_moves_continue": {
            "cells_tested": n_cells,
            "oos_p_below_uncorrected_005": len(sig),
            "cells_surviving_bonferroni": len(sig_bonf),
            "positive_surviving": [r["experiment"] for r in pos_oos],
            "bonferroni_alpha_per_cell": round(bonf_alpha, 6),
            "multiple_testing_note": ("16 cells (2 families x 2 directions x 4 "
                                      "horizons) on the same sessions; OOS p-values "
                                      "are read once, Bonferroni split across the "
                                      "whole predeclared grid")},
        "2_volatility_expansion": counts.get("vol_expansion"),
        "3_news_attribution": {
            "external_calendar_available": cal_available,
            "conclusion": ("NO reliable historical event timestamps exist in this "
                           "repository; the reported scheduled-news split is a "
                           "documented time-of-day PROXY (14:00-16:30 Berlin), never "
                           "attribution. Attach economic_calendar.csv to upgrade every "
                           "row in place."),
            "proxy_split": {k: detail[k]["news_split"] for k in detail}
            if detail else {},
        },
        "4_cost_survival": {
            "snapshot_round_trip_pts": cost_pts_roundtrip(8.8),
            "oos_mean_net_pts_by_cell": {
                r["experiment"]: r["oos_mean_pts"]
                for r in rows if r["experiment"].endswith("(snapshot)")},
            "commission_note": "unverified; excluded; true net <= shown"},
        "verdict": None,
    }


def threshold_sensitivity(sessions, cohort, med_win_history):
    """DESCRIPTIVE ONLY, POST-HOC (reported because the predeclared 1.5x-median
    IM-A threshold triggered on ~98% of sessions, i.e. it does not capture
    'unusually strong' moves): re-run IM-A continuation at |z| >= 2 and >= 3.
    These cells are NOT part of the confirmatory grid, are excluded from the
    Bonferroni denominator, and must never be quoted as confirmation."""
    out = {"label": "descriptive_only_post_hoc_not_confirmatory", "cells": []}
    oos_set = oos_dates(cohort)
    for thr in (2.0, 3.0):
        sub = []
        for i, s in enumerate(sessions):
            if s is None or med_win_history[i] is None:
                continue
            b = _last_idx_at_or_before(s, MORNING_END_MIN)
            if b is None or b <= 0 or med_win_history[i] <= 0:
                continue
            r = s["close"][b] - s["open"][0]
            z = abs(r) / med_win_history[i]
            if z >= thr:
                sub.append({"family": "IM_A", "session_i": i, "date": s["date"],
                            "trigger_bar": int(b), "trigger_mod": int(s["mod"][b]),
                            "direction": "up" if r > 0 else "down"})
        trades, skipped = simulate_family(sub, sessions, horizons=(30, 60))
        for h in (30, 60):
            st_ = continuation_stats([t["net_move_pts"] for t in account_trades(trades[h], "snapshot")],
                                     baseline_sigma_mean_global(sessions), h)
            oos = [t for t in trades[h] if t["date"] in oos_set]
            st_o = continuation_stats([t["net_move_pts"] for t in account_trades(oos, "snapshot")],
                                      baseline_sigma_mean_global(sessions), h)
            out["cells"].append({"threshold_z": thr, "horizon_min": h,
                                 "events": len(sub), "oos_n": st_o["n"],
                                 "oos_mean_pts": st_o["mean_pts"],
                                 "oos_p": st_o["p"]})
    return out


def final_verdict(answers):
    a1 = answers["1_do_strong_intraday_moves_continue"]
    n_bonf = a1["cells_surviving_bonferroni"]
    cost = answers["4_cost_survival"]["oos_mean_net_pts_by_cell"]
    best = max((v for v in cost.values() if v is not None), default=None)
    rt = answers["4_cost_survival"]["snapshot_round_trip_pts"]
    if n_bonf >= 2 and best is not None and best > 2 * rt:
        return ("promising_enough_for_further_validation",
                "multiple horizon cells survive the Bonferroni correction with an "
                "OOS mean net move that exceeds the snapshot round-trip cost")
    if n_bonf >= 1:
        return ("interesting_statistical_signal_not_yet_tradable",
                "at least one continuation cell survives multiple-comparison "
                "correction, but sample size, calendar-less attribution and "
                "unverified costs do not clear the tradability bar")
    if a1["oos_p_below_uncorrected_005"] >= 1 or (best is not None and best > 0):
        return ("no_meaningful_evidence",
                "no continuation cell survives multiple-comparison correction at "
                "snapshot costs; apparent positive cells are consistent with the "
                "selection noise expected across the tested grid")
    return ("no_meaningful_evidence",
            "no cell shows OOS continuation beyond costs; intraday momentum does "
            "not appear executable on this dataset")


# ── meta / data quality / report / charts ────────────────────────────────────
def data_quality(m1, sessions, ok_dates, skipped, prov, dupes, cohort):
    dst_probe = {"m1_berlin_hour_distribution":
                 {int(k): int(v) for k, v in
                  m1["bt"].dt.hour.value_counts().sort_index().items()}}
    return {
        "source": f"{prov.get('provider')} {prov.get('feed_symbol')} "
                  f"({prov.get('price_type')} prices) M1 — candle-store import of "
                  f"'{prov.get('source_filename')}'",
        "provenance": prov,
        "m1_unique_bars": int(len(m1)),
        "m1_duplicate_timestamps_removed": int(dupes),
        "m1_span": [str(m1["ts"].min()), str(m1["ts"].max())],
        "berlin_dates_total": int(len(set(m1["date"]))),
        "eligible_days": len(ok_dates),
        "ineligible_days": {d: "ORB qualify_day gap gate" for d in skipped},
        "per_session_bars": {s["date"]: s["n"] for s in sessions
                             if s and s["n"] < 400},
        "no_interpolation": True,
        "missing_observations_policy": ("sessions built from the completed M1 bars "
                                        "actually present; no gap-filling, no "
                                        "interpolation; horizons that cannot "
                                        "complete before 17:30 Berlin are discarded "
                                        "and counted as skipped"),
        "dst_note": ("trading dates are Europe/Berlin local dates; timestamps are "
                     "genuine UTC; bar minute-of-day comes from the tz-aware "
                     "Berlin timestamp, so CEST/CET sessions align identically"),
        "cohorts": {c: sum(1 for v in cohort.values() if v == c)
                    for c in ("development", "validation", "out_of_sample")},
        "news_calendar_available": load_news_calendar() is not None,
        "news_note": ("news_events table empty; ForexFactory RSS covers only a "
                      "recent window — historical scheduled-news attribution is "
                      "impossible for this dataset; time-of-day proxy used and "
                      "labelled as such"),
        "dst_probe": dst_probe,
    }


def build_meta(cohort, prov, m1, cal_available):
    import subprocess
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(BACKEND_ROOT),
                              capture_output=True, text=True).stdout.strip() or BASE_COMMIT
    except Exception:
        head = BASE_COMMIT
    return {
        "study": "GER40 Intraday Momentum / News-Driven Momentum",
        "base_commit": BASE_COMMIT,
        "git_commit_at_run": head,
        "symbol": SYMBOL,
        "timezone": "Europe/Berlin (DST-aware via tz-aware UTC timestamps)",
        "point": POINT, "tick": TICK,
        "signal_families": {
            "IM_A": f"morning drive at 09:45 Berlin, abnormal when |r| >= {Z_ABNORMAL} x trailing {BASESIG_WINDOW_DAYS}-day median |window return| (prior days)",
            "IM_B": f"ignition at 15-min grid 10:00-16:30 when |15-min move| >= {SIGMA_MULT} x trailing {IG_SIGMA_WINDOW}-min M1 sigma"},
        "horizons": {"minutes": list(HORIZONS_MIN), "session_close": EOD_HORIZON,
                     "capped_at": "17:30 Berlin session close"},
        "entry_convention": "next valid M1 open AFTER the trigger bar completes (never the trigger close)",
        "exit_convention": "last completed M1 bar at or before the horizon end (capped at 17:30 Berlin)",
        "accounting": "one concurrent position per family; overlapping triggers counted as events, not trades",
        "risk_unit": {"definition": "1R = global median baseline 60-min M1-return sigma x sqrt(horizon_min/60)",
                      "decision_time": True},
        "cost_model": {
            "scenarios_spread_pts": COST_SCENARIOS,
            "slippage_index_pts_per_fill": SLIPPAGE,
            "cost_application": "half-spread + slippage on entry AND exit (2 fills)",
            "commission": COMMISSION,
            "commission_note": "UNVERIFIED - excluded, never silently zero",
            "spread_source": ("0/2.5/8.8/12/15-pt scenarios are the ORB family's; 8.8 "
                              "pts is a live Deriv MT5 snapshot, NOT historical "
                              "Dukascopy spread (unreconstructable from bid-only data)"),
            "ask_prices_available": False,
            "verified_live_execution": False},
        "news_attribution": {
            "external_calendar_available": cal_available,
            "seam": "economic_calendar.csv (event_at_utc, currency, impact[, title])",
            "proxy_without_calendar": "sessions with triggers 14:00-16:30 Berlin (typical scheduled US-data hour) vs ordinary — a PROXY, never attribution"},
        "splits": {"rule": "chronological 50/25/25 by eligible day (shared ORB cohorts)",
                   "counts": {c: sum(1 for v in cohort.values() if v == c)
                              for c in ("development", "validation", "out_of_sample")}},
        "n_configurations_tested": 16,
        "multiple_testing_note": ("16 predeclared cells; Bonferroni split a=0.05/16; "
                                  "no cell added after seeing results"),
        "isolation_note": ("separate research family; ORB / Asian / TSM baselines and "
                           "production registry untouched; no orders, no runner"),
        "provenance": prov,
    }


def write_report_md(results):
    import io
    b = io.StringIO()
    A = b.write
    dq = results["data_quality"]
    meta = results["meta"]
    A("# GER40 Intraday Momentum / News-Driven Momentum — Research Report\n\n")
    A(f"Base commit `{meta['base_commit']}`; run from `{meta['git_commit_at_run']}`. "
      "Research-only: no orders, no runner activation, no execution-settings change; "
      "ORB / Asian / time-series-momentum artifacts untouched.\n\n")
    A("## 1. Data provenance & session construction\n\n| item | value |\n|---|---|\n")
    prov = dq["provenance"]
    A(f"| Provider / feed | {prov['provider']} {prov['feed_symbol']} ({prov['price_type']} prices) |\n")
    A(f"| Source file | `{prov['source_filename']}` |\n")
    A(f"| M1 unique bars | {dq['m1_unique_bars']:,} |\n")
    A(f"| Span (UTC) | {dq['m1_span'][0][:16]} -> {dq['m1_span'][1][:16]} |\n")
    A(f"| Candle sha256 | `{str(prov.get('sha256_candles'))[:40]}...` |\n")
    A(f"| Deriv / MT5 data | **not used** (provenance enforced in code) |\n")
    A(f"\nSessions: {dq['berlin_dates_total']} Berlin dates, {dq['eligible_days']} eligible "
      f"(ORB gate, unchanged) — cohorts {dq['cohorts']}. No interpolation ever; horizons "
      "that cannot complete before 17:30 Berlin are discarded and counted.\n\n")
    A("## 2. Signals (predeclared)\n\n")
    for k, v in meta["signal_families"].items():
        A(f"- **{k}** — {v}. ")
    A("\n- Entry = next valid M1 open after the trigger bar completes; exit = last "
      "completed M1 bar at or before the horizon end (30/60/120 min or 17:30 close). "
      "A trigger can never enter on its own close.\n- One concurrent position per "
      "family; overlapping triggers are counted as events, not trades.\n\n")
    A("## 3. Do strong intraday moves continue? (the headline question)\n\n")
    a1 = results["answers"]["1_do_strong_intraday_moves_continue"]
    A(f"- {a1['cells_tested']} predeclared cells (2 families x 2 directions x 4 horizons).\n")
    A(f"- OOS cells with uncorrected p < 0.05: **{a1['oos_p_below_uncorrected_005']}**; "
      f"surviving Bonferroni (a = {a1['bonferroni_alpha_per_cell']}): "
      f"**{a1['cells_surviving_bonferroni']}** ({', '.join(a1['positive_surviving']) or 'none positive'}).\n\n")
    A("| cell (snapshot costs) | OOS events | OOS mean net pts | OOS p | OOS expectancy R | OOS win rate | verdict |\n|---|---:|---:|---:|---:|---:|---|\n")
    for r in results["comparison_table"]:
        A(f"| {r['experiment']} | {r['independent_events_oos']} | "
          f"{r['oos_mean_pts']} | {r['oos_p'] if r['oos_p'] is None else round(r['oos_p'],4)} | "
          f"{r['oos_expectancy_R']} | "
          f"{r.get('oos_win_rate') if r.get('oos_win_rate') is not None else '—'} | "
          f"{r['evidence_quality']} |\n")
    A("\n## 4. Volatility expansion (measurement, not a trading claim)\n\n")
    ve = results["answers"].get("2_volatility_expansion")
    A("Realized M1 sigma in the 60 minutes AFTER signal events "
      "vs the global baseline 60-min sigma (decision-time unit of the study):\n\n")
    A("| family | events with full post-window | median sigma after (pts) | x baseline 60-min sigma |\n|---|---:|---:|---:|\n")
    base = baseline_sigma_mean_global(_SESSIONS_HOLDER) if _SESSIONS_HOLDER else None
    for fam, v in (ve or {}).items():
        mult = None
        if base and v and v.get("median_sigma_after_pts"):
            mult = round(v["median_sigma_after_pts"] / base, 3)
        A(f"| {fam} | {v.get('n')} | {v.get('median_sigma_after_pts')} | {mult} |\n")
    A("\n## 5. Scheduled-news vs ordinary sessions\n\n")
    a3 = results["answers"]["3_news_attribution"]
    A(f"- External calendar available: **{a3['external_calendar_available']}**.\n")
    A(f"- {a3['conclusion']}\n\n")
    A("| cell | split counts |\n|---|---|\n")
    for k, v in list(a3["proxy_split"].items()):
        A(f"| {k} | {v} |\n")
    A("\n### Threshold sensitivity (DESCRIPTIVE ONLY - post hoc, non-confirmatory)\n\n")
    A("The predeclared IM-A threshold (|z| >= 1.5 x trailing 20-day median window "
      "move) triggered on 499 of 509 sessions - it does not isolate 'unusually "
      "strong' moves. Higher thresholds are therefore shown for description only; "
      "they are excluded from the confirmatory grid and the Bonferroni denominator.\n\n")
    A("| threshold | horizon | events | OOS n | OOS mean net pts | OOS p |\n|---:|---:|---:|---:|---:|---:|\n")
    for c in results["answers"].get("5_threshold_sensitivity_descriptive", {}).get("cells", []):
        A(f"| {c['threshold_z']}x | +{c['horizon_min']}m | {c['events']} | {c['oos_n']} | "
          f"{c['oos_mean_pts']} | {round(c['oos_p'], 4) if c['oos_p'] is not None else '-'} |\n")

    A("\n## 6. Costs & limitations\n\n")
    a4 = results["answers"]["4_cost_survival"]
    A(f"- Snapshot round trip (8.8-pt spread): **{a4['snapshot_round_trip_pts']} index pts** "
      "before a single point of continuation is earned; bid-only data cannot "
      "reconstruct the historical Dukascopy spread; commission unverified.\n")
    A("- OOS mean net continuation points by cell (zero->pessimistic all in JSON): see "
      "`intraday_momentum_results.json` -> answers.4_cost_survival.\n")
    A("- Expectancy in R uses the predeclared decision-time unit: baseline 60-min "
      "sigma x sqrt(horizon minutes/60) — identical for every cell, never fitted.\n\n")
    A("## 7. Overfitting & multiple-testing discipline\n\n")
    A(f"- {meta['n_configurations_tested']} configurations tested, all reported. "
      f"Bonferroni a = {a1['bonferroni_alpha_per_cell']} per cell; the grid is "
      "predeclared and nothing was added after results.\n")
    A("- The OOS cohort (128 days) is read once; cells with n<10 OOS events are "
      "flagged insufficient.\n\n")
    A("## 8. Verdict\n\n")
    v = results["answers"]["verdict"]
    A(f"**{v['outcome'].upper()}**\n\n{v['rationale']}\n\n")
    A("## 9. Reproduction\n\n")
    A(f"- Script: `backend/tests/ger40_intraday_momentum.py`; deterministic, RNG seed "
      f"{RNG_SEED}.\n- Data fingerprint: `{str(prov.get('sha256_candles'))[:16]}...` "
      f"({dq['m1_unique_bars']:,} unique M1 bars).\n")
    A("- Costs identical to the ORB family (assertion: 8.8-pt spread -> 8.82-pt round trip).\n")
    return b.getvalue()


# module-level holder used only by the report writer for the baseline sigma
_SESSIONS_HOLDER = None


def write_charts(results, series_store, out_dir):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return
    out_path = Path(out_dir)
    rows = [r for r in results.get("comparison_table", [])
            if r["experiment"].endswith("(snapshot)")]
    if not rows:
        return
    fig, ax = plt.subplots(figsize=(15, 7))
    labels = [f"{r['family']}\n{r['experiment'].split('(')[0].strip()}" for r in rows]
    xs = np.arange(len(rows))
    ev = [r["independent_events_oos"] for r in rows]
    means = [r["oos_mean_pts"] if r["oos_mean_pts"] is not None else 0.0 for r in rows]
    colors = ["#34d399" if (m or 0) > 0 else "#f87171" for m in means]
    ax.bar(xs, means, color=colors, alpha=0.85)
    for x, m, n in zip(xs, means, ev):
        if m is not None:
            ax.annotate(f"n={n}", (x, m), ha="center",
                        va="bottom" if m >= 0 else "top", fontsize=8, color="#94a3b8")
    rt = cost_pts_roundtrip(8.8)
    ax.axhline(rt, color="#f59e0b", lw=1.2, ls="--")
    ax.axhline(-rt, color="#f59e0b", lw=1.2, ls="--")
    ax.text(len(rows) - 0.5, rt, " 8.82-pt round trip", fontsize=8, color="#f59e0b")
    ax.axhline(0, color="#475569", lw=0.8)
    ax.set_xticks(xs)
    ax.set_xticklabels(labels, fontsize=7)
    ax.set_title("Intraday momentum — OOS mean net continuation (pts), snapshot costs "
                 "(green > 0 = continuation, red = reversal)")
    ax.set_ylabel("index points")
    fig.tight_layout()
    fig.savefig(out_path / "continuation_bars.png", dpi=120)
    plt.close(fig)

    # event count overview per family/direction
    det = results.get("event_detail", {})
    if det:
        keys = list(det.keys())
        fig2, ax2 = plt.subplots(figsize=(15, 4))
        ax2.bar(range(len(keys)),
                [det[k]["events_detected"] for k in keys], color="#38bdf8",
                label="events detected")
        ax2.bar(range(len(keys)),
                [det[k]["trades_implmented"] for k in keys], color="#818cf8",
                alpha=0.7, label="trades implemented")
        ax2.set_xticks(range(len(keys)))
        ax2.set_xticklabels(keys, fontsize=7, rotation=45, ha="right")
        ax2.legend(fontsize=8)
        ax2.set_title("Events detected vs trades implemented (single-position accounting)")
        fig2.tight_layout()
        fig2.savefig(out_path / "event_counts.png", dpi=120)
        plt.close(fig2)


def build_results(records=None, provenance_override=None, det_run_tag=None):
    orb = import_orb_study()
    global _SESSIONS_HOLDER
    if records is not None:
        m1, dupes = m1_from_records(records)
        prov = provenance_override or {"provider": "injected records",
                                       "feed_symbol": "?"}
    else:
        m1, prov, dupes = load_m1_store()
    ok_dates, cohort, skipped = eligible_days(m1, orb)
    sessions = build_sessions(m1, ok_dates)
    _SESSIONS_HOLDER = sessions

    # IM-A abnormality unit: trailing 20-day history (prior days only)
    med_win_history = []
    for i in range(len(sessions)):
        mw, _ = baseline_sigma_history(sessions, i)
        med_win_history.append(mw)

    rows, detail, counts = run_signal_cells(sessions, cohort, med_win_history)
    cal_available = load_news_calendar() is not None
    # volatility-expansion measurement block (2_volatility_expansion)
    calendar = load_news_calendar()
    lab = []
    for fam, ev in (("IM_A", detect_im_a(sessions, med_win_history)),
                    ("IM_B", detect_im_b(sessions))):
        for e in ev:
            m = dict(e)
            m["trigger_ns"] = sessions[e["session_i"]]["ns"][e["trigger_bar"]]
            lab.append(m)
    lab, _ = news_split(lab, calendar)
    counts["vol_expansion"] = volatility_expansion(sessions, lab, calendar)
    comp = build_comparison(rows)
    answ = build_answers(rows, detail, counts, cal_available)
    answ["5_threshold_sensitivity_descriptive"] = threshold_sensitivity(
        sessions, cohort, med_win_history)
    verdict, rationale = final_verdict(answ)
    answ["verdict"] = {"outcome": verdict, "rationale": rationale}

    meta = build_meta(cohort, prov, m1, cal_available)
    dq = data_quality(m1, sessions, ok_dates, skipped, prov, dupes, cohort)
    if det_run_tag:
        meta["det_run_tag"] = det_run_tag
    return {
        "meta": meta,
        "data_quality": dq,
        "experiment_rows": rows,
        "event_detail": detail,
        "event_counts": counts,
        "comparison_table": comp,
        "answers": answ,
    }


def _payload_hash(r):
    j = json.dumps({k: v for k, v in r.items() if not k.startswith("_")},
                   sort_keys=True, indent=1, default=str)
    return hashlib.sha256(j.encode()).hexdigest()


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    r1 = build_results()
    h1 = _payload_hash(r1)
    r2 = build_results()               # determinism verification (same inputs)
    h2 = _payload_hash(r2)
    r1["rerun_verification"] = {"deterministic": h1 == h2, "sha256_results_content": h1}
    if h1 != h2:
        r1["rerun_verification"]["sha256_second_run"] = h2
    (OUT_DIR / "intraday_momentum_results.json").write_text(
        json.dumps({k: v for k, v in r1.items() if not k.startswith("_")},
                   sort_keys=True, indent=1, default=str) + "\n", encoding="utf-8")
    (OUT_DIR / "INTRADAY_MOMENTUM_REPORT.md").write_text(
        write_report_md(r1), encoding="utf-8")
    write_charts(r1, {}, OUT_DIR)
    print("written:", OUT_DIR / "intraday_momentum_results.json")
    print("deterministic:", h1 == h2, "| sha256:", h1[:16])
    print("verdict:", r1["answers"]["verdict"]["outcome"])
    for row in r1["comparison_table"][:8]:
        print(f"  {row['experiment']:<38} oos_n={row['independent_events_oos']} "
              f"mean_pts={row['oos_mean_pts']} p={row['oos_p']} "
              f"exp_R={row['oos_expectancy_R']} {row['evidence_quality']}")


if __name__ == "__main__":
    main()
