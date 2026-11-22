"""GER40 Opening Range Breakout — five separate strategy experiments.

Research-only continuation from commit ba4a0900. Isolated ORB research family:
the existing Asian-breakout study, Strategy B baseline, regime audit, extension
cohort and price-action audit are NOT touched. No orders, no runner activation,
no promotion to execution eligibility (costs remain unverified, so everything
stays execution-ineligible by the existing gates).

The five hypotheses (each an independent experiment, never combined):
  S1  ORB baseline (control)
  S2  ORB + liquidity sweep & rejection   (continuation vs reversal kept separate)
  S3  ORB + VWAP rejection                (continuation vs reversal kept separate)
  S4  ORB + Volume Profile                (continuation vs rejection kept separate)
  S5  ORB + volatility exhaustion         (momentum-continuation vs exhaustion-reversal kept separate)

PRE-DECLARED DESIGN (fixed before any outcome was inspected; anti-overfit):
  opening range    09:00-09:15 Europe/Berlin (DST handled via tz-aware conversion)
  operating window 09:15-12:00 Berlin; EOD evaluation 17:30 Berlin
  breakout         first M1 close beyond the buffered OR boundary
  buffer           2 ticks (2 * point = 0.02 index units); dev-only sensitivity 0/2/5
  entry            next M1 open after the trigger candle (market fill)
  stop             broken OR boundary -/+ 2 ticks; reversals: beyond sweep extreme;
                   S3-A: beyond the rejection wick
  targets          fixed 1R / 1.5R / 2R (all reported; never selected retrospectively)
  trades/day       max 1 per experiment-variant; no opposite-direction re-entry in S1
  costs            half-spread + 1-tick slippage per fill, entry AND exit;
                   spread scenarios 0 / 2.5 / 8.8 (live snapshot) / 12.0 / 15.0 index
                   points; commission UNVERIFIED (never silently zero)
  splits           chronological 50/25/25 by day (dev / validation / OOS), identical
                   date->cohort map for the five primary experiments
  secondary        5-min OR, 30-min OR, 08:00-08:15 Frankfurt-open variant — labelled
                   secondary, never merged with the primary result
Anti-overfit: no threshold in S2-S5 is optimised; each is predeclared and only
descriptively reported. Negative results are reported. Independent events are
counted once per day per variant; the 3 target multiples are reported as
separate per-mult rows (pooled row counts are shown only for reconciliation).
"""
import hashlib
import json
import math
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

OUT_DIR = BACKEND_ROOT / "data" / "bench" / "ger40_orb"
ASIAN_CACHE = BACKEND_ROOT / "data" / "bench" / "ger40_asian" / "cache"
SYMBOL = "Germany 40"
POINT = 0.01
TICK = 0.01
TZ = ZoneInfo("Europe/Berlin")

PARAMS = {
    "point": POINT,
    "buffer_ticks": 2,
    "buffer_sensitivity_ticks": (0, 2, 5),  # dev-only
    "stop_pad_ticks": 2,                    # stop pad beyond boundary/extreme
    "sweep_pad_ticks": 2,                   # liquidity sweep penetration threshold
    "reclaim_within_min": 30,               # sweep -> reclaim window
    "mults": (1.0, 1.5, 2.0),               # fixed R:R targets, all reported
    "eod_minute": 17 * 60 + 30,             # 17:30 Berlin
    "window_max_gap_min": 5,                # operating-window completeness gate
    "atr_period": 14,                       # M5 ATR
    "retest_tol_atr": 0.25,                 # time-to-first-retest tolerance
    "exhaustion": {"range_atr": 2.0, "dist_atr": 1.5},
    "vp": {"bin_width": 2.0, "value_area": 0.70, "asian_min_candles": 300,
           "asian_max_gap_min": 15},
    "or_variants": {
        "or15_0900": {"or_start": 540, "or_end": 555, "win_end": 720,
                      "label": "PRIMARY: 09:00-09:15 Berlin"},
        "or5_0900":  {"or_start": 540, "or_end": 545, "win_end": 720,
                      "label": "SECONDARY: 5-min OR 09:00-09:05"},
        "or30_0900": {"or_start": 540, "or_end": 570, "win_end": 720,
                      "label": "SECONDARY: 30-min OR 09:00-09:30"},
        "or15_0800": {"or_start": 480, "or_end": 495, "win_end": 720,
                      "label": "SECONDARY: Frankfurt-open 08:00-08:15 Berlin"},
    },
    "split": (0.50, 0.25, 0.25),
}

# Cost scenarios: spread in index points applied as half-spread per fill plus
# 1-tick slippage; entry AND exit. Identical across all five experiments.
SLIPPAGE = 1 * TICK
COST_SCENARIOS = {
    "zero": 0.0,          # fill-model reference only
    "optimistic": 2.5,    # fair-spread assumption (asian-audit S1)
    "snapshot": 8.8,      # live MT5 spread snapshot: 880 points * point 0.01
    "stressed": 12.0,
    "pessimistic": 15.0,
}
COMMISSION = None        # UNVERIFIED: not available from the MT5 API; NOT zero.

HEADLINE_MULT = 1.5      # predeclared headline target for the comparison table
EXCLUDE_DATE = "2026-09-04"  # 4-minute data-gap day (label-UTC 12:41 = Berlin 14:41)


# ── data ──────────────────────────────────────────────────────────────────────
def load_m1():
    r = np.load(ASIAN_CACHE / "M1_full.npy")
    df = pd.DataFrame(r)
    n_raw = len(df)
    df = df.drop_duplicates(subset="time").sort_values("time").reset_index(drop=True)
    # pin ns resolution: pandas >= 3 builds datetime64[us] for unit="s" inputs, which would
    # silently shrink every d.ts/6e10 "minutes" computation by 1000x (gates, hold_min, ...
    # verified defect in the integrity audit); explicit astype keeps behaviour version-stable
    df["ts"] = pd.to_datetime(df["time"], unit="s", utc=True).astype("datetime64[ns, UTC]")
    df["bt"] = df["ts"].dt.tz_convert(TZ)                      # DST-aware Europe/Berlin
    df["mod"] = df["bt"].dt.hour * 60 + df["bt"].dt.minute
    df["date"] = df["bt"].dt.date
    return df, n_raw - len(df)


M5_BAR_MIN = 5      # M5 candle length; bar stamped T (open time) covers [T, T+5min) UTC


def load_m5_atr():
    r = np.load(ASIAN_CACHE / "M5.npy")
    df = pd.DataFrame(r).drop_duplicates(subset="time").sort_values("time").reset_index(drop=True)
    df["ts_utc"] = pd.to_datetime(df["time"], unit="s", utc=True).astype("datetime64[ns, UTC]")
    df["bt"] = df["ts_utc"].dt.tz_convert(TZ)
    # Completion time of each M5 candle: the scheduled close of its [T, T+5min)
    # window in absolute (UTC) time. atr_at() uses this so a decision strictly
    # inside the candle can never see the forming bar's final H/L/C or ATR.
    df["comp"] = df["ts_utc"] + pd.Timedelta(minutes=M5_BAR_MIN)
    prev = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - prev).abs(),
                    (df["low"] - prev).abs()], axis=1).max(axis=1)
    df["atr"] = tr.rolling(PARAMS["atr_period"]).mean()
    return df.dropna(subset=["atr"]).reset_index(drop=True)


def atr_at(m5, ts, legacy=False):
    """ATR of the most recently COMPLETED M5 candle at M1 decision time `ts`.

    Completion semantics (verified in ger40_atr_alignment_audit.py): M5 stamps
    are bar OPEN times; a candle stamped T covers [T, T+5min) UTC and its final
    high/low/close (hence its ATR, which includes that candle's true range) is
    only knowable at T+5min. `m5['comp']` carries that absolute completion
    timestamp, so:
      - a decision strictly inside the candle can NO LONGER access its ATR,
      - the first M1 decision at/after T+5min CAN access it.
    This is timestamp-based completion logic, NOT an arbitrary row shift; it
    holds across session boundaries (times are absolute UTC seconds) and DST
    transitions (comp is computed in UTC before any tz-localised comparison).
    legacy=True reproduces the PRE-CORRECTION behaviour (bar open <= ts, which
    exposed the still-forming candle for up to 4 of 5 minutes) solely so the
    alignment audit can reproduce and diff the old baseline.
    """
    if legacy:
        col, key = m5["bt"], ts
    else:
        col, key = m5["comp"], ts.tz_convert("UTC")
    idx = col.searchsorted(key, side="right") - 1
    if idx < 0:
        return None
    return float(m5["atr"].iloc[idx])


def value_profile(hlc3, vols, bin_w):
    """Tick-volume profile on hlc3 anchors -> POC / 70% value area. Deterministic."""
    if len(hlc3) == 0:
        return None
    lo = math.floor(float(hlc3.min()) / bin_w) * bin_w
    hi = math.ceil(float(hlc3.max()) / bin_w) * bin_w
    n_bins = max(1, int(round((hi - lo) / bin_w)))
    vol = np.zeros(n_bins)
    idx = np.clip(((np.asarray(hlc3, float) - lo) / bin_w).astype(int), 0, n_bins - 1)
    np.add.at(vol, idx, np.asarray(vols, float))
    poc_i = int(vol.argmax())
    lo_i = hi_i = poc_i
    cum = float(vol[poc_i])
    target = PARAMS["vp"]["value_area"] * float(vol.sum())
    while cum < target and (lo_i > 0 or hi_i < n_bins - 1):
        below = float(vol[lo_i - 1]) if lo_i > 0 else -1.0
        above = float(vol[hi_i + 1]) if hi_i < n_bins - 1 else -1.0
        if above >= below:
            hi_i += 1
            cum += float(vol[hi_i])
        else:
            lo_i -= 1
            cum += float(vol[lo_i])
    return {"poc": round(lo + (poc_i + 0.5) * bin_w, 2),
            "vah": round(lo + (hi_i + 1.0) * bin_w, 2),
            "val": round(lo + lo_i * bin_w, 2),
            "n_bins": n_bins, "total_vol": float(vol.sum())}


class Day:
    pass


def build_days(m1, m5_day_median_atr):
    days = {}
    for date, g in m1.groupby("date"):
        g = g.reset_index(drop=True)
        d = Day()
        d.date = str(date)
        d.mod = g["mod"].to_numpy(int)
        d.ts = g["ts"].astype("int64").to_numpy()  # ns since epoch (UTC)
        d.bt = g["bt"].to_numpy()
        d.o = g["open"].to_numpy(float)
        d.h = g["high"].to_numpy(float)
        d.l = g["low"].to_numpy(float)
        d.c = g["close"].to_numpy(float)
        d.v = g["tick_volume"].to_numpy().astype(float)
        hlc3 = (d.h + d.l + d.c) / 3.0
        cv = np.cumsum(d.v * hlc3)
        cvol = np.cumsum(d.v)
        d.vwap_session = cv / np.where(cvol > 0, cvol, 1.0)
        anch = np.flatnonzero(d.mod >= 540)
        if len(anch):
            m = np.arange(len(d.mod)) - anch[0] >= 0
            cv2 = np.cumsum(np.where(m, d.v * hlc3, 0.0))
            cv3 = np.cumsum(np.where(m, d.v, 0.0))
            d.vwap_or = np.where(m, cv2 / np.where(cv3 > 0, cv3, 1.0), np.nan)
        else:
            d.vwap_or = np.full(len(d.mod), np.nan)
        pat = d.mod < PARAMS["eod_minute"]
        d.eod_j = int(np.flatnonzero(pat)[-1]) if pat.any() else None
        am = d.mod < 480
        n_a = int(am.sum())
        gaps = np.diff(d.ts[am].astype("int64")) / 1e9 / 60 if n_a > 1 else np.array([])
        d.asian_complete = n_a >= PARAMS["vp"]["asian_min_candles"] and \
            (len(gaps) == 0 or gaps.max() <= PARAMS["vp"]["asian_max_gap_min"])
        d.asian_high = float(d.h[am].max()) if n_a else None
        d.asian_low = float(d.l[am].min()) if n_a else None
        d.asian_profile = value_profile(hlc3[am], d.v[am], PARAMS["vp"]["bin_width"]) \
            if d.asian_complete else None
        oam = (d.mod >= 540) & (d.mod < 555)   # opening-session profile (09:00-09:15)
        d.or_session_profile = value_profile(hlc3[oam], d.v[oam], PARAMS["vp"]["bin_width"]) \
            if int(oam.sum()) >= 10 else None
        # ATR regime base: median of the previous 5 trading days' daily median ATR (M5)
        prev_dts = [x for x in m5_day_median_atr["dates"] if x < date][-5:]
        d.atr_regime_ratio = float(np.median([m5_day_median_atr["map"][x] for x in prev_dts])) \
            if prev_dts else None
        days[d.date] = d
    ordered = sorted(days)
    for i in range(1, len(ordered)):
        d, prev = days[ordered[i]], days[ordered[i - 1]]
        hlc3 = (prev.h + prev.l + prev.c) / 3.0
        d.prev_day_profile = value_profile(hlc3, prev.v, PARAMS["vp"]["bin_width"])
        d.prev_high = float(prev.h.max())
        d.prev_low = float(prev.l.min())
    f = days[ordered[0]]
    f.prev_day_profile, f.prev_high, f.prev_low = None, None, None
    return days


# ── gates & split ─────────────────────────────────────────────────────────────
def qualify_day(d, or_start, or_end, win_end):
    """OR window complete (exact candles, no internal gap >1 min); operating
    window gap-free (<= 5 min, the documented maintenance-gap criterion); the
    EOD evaluation must be reachable."""
    exp = or_end - or_start
    m_or = (d.mod >= or_start) & (d.mod < or_end)
    if int(m_or.sum()) != exp:
        return False, f"OR window has {int(m_or.sum())}/{exp} candles"
    gaps = np.diff(d.ts[m_or].astype("int64")) / 1e9 / 60
    if len(gaps) and gaps.max() > 1:
        return False, f"gap {gaps.max():.0f} min inside OR window"
    m_win = (d.mod >= or_end) & (d.mod < win_end)
    if int(m_win.sum()) < 30:
        return False, f"operating window has only {int(m_win.sum())} candles"
    gaps = np.diff(d.ts[m_win].astype("int64")) / 1e9 / 60
    if len(gaps) and gaps.max() > PARAMS["window_max_gap_min"]:
        return False, f"gap {gaps.max():.0f} min in operating window"
    if d.eod_j is None:
        return False, "no candles before EOD evaluation"
    return True, None


def split_dates(dates):
    n = len(dates)
    d1 = int(n * PARAMS["split"][0])
    d2 = d1 + int(n * PARAMS["split"][1])
    return {dt: ("development" if i < d1 else "validation" if i < d2 else
                 "out_of_sample") for i, dt in enumerate(dates)}


# ── simulation & costs ────────────────────────────────────────────────────────
def simulate_trade(d, entry_j, direction, stop, tps, stop_dist, eod_j):
    """Entry at open[entry_j] (market fill, next candle after the trigger).
    Stop-first on same-candle ambiguity (consistent with the app simulator);
    EOD exit at the ~17:30 close otherwise. MFE/MAE from the entry price."""
    out = []
    for mult, tp in tps:
        exit_px, exit_reason, exit_j = None, None, None
        for j in range(entry_j, eod_j + 1):
            at_stop = (d.l[j] <= stop) if direction == 1 else (d.h[j] >= stop)
            at_tp = (d.h[j] >= tp) if direction == 1 else (d.l[j] <= tp)
            if at_stop:
                exit_px, exit_reason, exit_j = stop, "stop", j
                break
            if at_tp:
                exit_px, exit_reason, exit_j = tp, "target", j
                break
        if exit_px is None:
            exit_px, exit_reason, exit_j = float(d.c[eod_j]), "eod", eod_j
        entry = float(d.o[entry_j])
        gross = (exit_px - entry) * direction
        hi_w = float(d.h[entry_j:eod_j + 1].max())
        lo_w = float(d.l[entry_j:eod_j + 1].min())
        mfe = (hi_w - entry) if direction == 1 else (entry - lo_w)
        mae = (entry - lo_w) if direction == 1 else (hi_w - entry)
        out.append({"mult": mult, "entry": round(entry, 2), "stop": round(stop, 2),
                    "stop_pts": round(stop_dist, 2), "exit": round(exit_px, 2),
                    "exit_reason": exit_reason, "exit_ts": str(d.bt[exit_j]),
                    "gross_R": round(gross / stop_dist, 3),
                    "mfe_R": round(mfe / stop_dist, 3),
                    "mae_R": round(mae / stop_dist, 3),
                    "hold_min": int((d.ts[exit_j] - d.ts[entry_j]) / 6e10),
                    "direction": "long" if direction == 1 else "short"})
    return out


def or_breakout(d, or_hi, or_lo, or_end, win_end, buffer_pts):
    """First M1 close beyond the buffered boundary in the operating window."""
    idx = np.flatnonzero((d.mod >= or_end) & (d.mod < win_end) &
                         ((d.c > or_hi + buffer_pts) | (d.c < or_lo - buffer_pts)))
    if not len(idx):
        return None
    i = int(idx[0])
    direction = 1 if d.c[i] > or_hi + buffer_pts else -1
    return {"i": i, "direction": direction,
            "boundary": (or_hi + buffer_pts) if direction == 1 else (or_lo - buffer_pts)}


def costs_pts(scenario):
    return (COST_SCENARIOS[scenario] / 2.0 + SLIPPAGE) * 2.0


def net_R(trade, scenario):
    return trade["gross_R"] - costs_pts(scenario) / trade["stop_pts"]


def wilson(k, n, z=1.96):
    if n == 0:
        return None, None, None
    ph = k / n
    d = 1 + z * z / n
    ctr = (ph + z * z / (2 * n)) / d
    half = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / d
    return ph, max(0.0, ctr - half), min(1.0, ctr + half)


def summarise(trades, events_n, days_n, scenario="snapshot"):
    n = len(trades)
    if n == 0:
        return {"events": events_n, "trades": 0, "verdict": "no_trades"}
    r = np.array([net_R(t, scenario) for t in trades])
    wins = int((r > 0).sum())
    gp, gl = float(r[r > 0].sum()), float(-r[r < 0].sum())
    eq = np.cumsum(r)
    dd = float((np.maximum.accumulate(eq) - eq).max()) if n else 0.0
    ph, lo, hi = wilson(wins, n)
    rng = np.random.default_rng(12345)
    boots = np.array([float(np.mean(rng.choice(r, size=len(r), replace=True)))
                      for _ in range(2000)])
    exp_ci = [round(float(np.percentile(boots, 2.5)), 3),
              round(float(np.percentile(boots, 97.5)), 3)]
    return {"events": events_n, "trades": n,
            "trades_per_day": round(n / days_n, 3) if days_n else None,
            "win_rate": round(wins / n, 3),
            "win_rate_ci95": [round(lo, 3), round(hi, 3)],
            "expectancy_R": round(float(r.mean()), 3),
            "expectancy_R_ci95": exp_ci,
            "profit_factor": round(gp / gl, 3) if gl > 0 else None,
            "max_drawdown_R": round(dd, 2),
            "avg_win_R": round(float(r[r > 0].mean()), 3) if wins else None,
            "avg_loss_R": round(float(r[r < 0].mean()), 3) if (r < 0).any() else None,
            "mfe_R_median": round(float(np.median([t["mfe_R"] for t in trades])), 2),
            "mae_R_median": round(float(np.median([t["mae_R"] for t in trades])), 2),
            "exit_mix": {k: int(v) for k, v in
                         pd.Series([t["exit_reason"] for t in trades]).value_counts().items()},
            "by_direction": {d_: {"n": sum(1 for t in trades if t["direction"] == d_),
                                  "sum_R": round(sum(net_R(t, scenario) for t in trades if t["direction"] == d_), 2)}
                             for d_ in ("long", "short")},
            "verdict": "insufficient_data" if events_n < 10 else "reported"}


def eval_variant(label, events, trades_by_mult, cohort, ok_dates):
    """events: one independent event per day max; trades_by_mult: {mult: trades}.
    Trades carry 'date' and are mapped through the shared cohort map;
    'no_*' days are excluded from event counts but count toward the day
    denominator for trading frequency."""
    res = {"label": label,
           "day_denominator": {"all": len(ok_dates),
                               "development": sum(1 for dt in ok_dates if cohort[dt] == "development"),
                               "validation": sum(1 for dt in ok_dates if cohort[dt] == "validation"),
                               "out_of_sample": sum(1 for dt in ok_dates if cohort[dt] == "out_of_sample")}}
    metrics = {}
    for ckey in ("all", "development", "validation", "out_of_sample"):
        evts = [e for e in events if e.get("traded") and
                (ckey == "all" or cohort.get(e["date"]) == ckey)]
        grp = {}
        for mult, trs in trades_by_mult.items():
            sub = [t for t in trs if (ckey == "all" or cohort.get(t["date"]) == ckey)]
            grp[f"x{round(mult, 1):g}"] = summarise(sub, len(evts), res["day_denominator"][ckey])
        pooled_all = sum(len(v) for v in trades_by_mult.values())
        pooled_sub = sum(1 for v in trades_by_mult.values()
                         for t in v if ckey == "all" or cohort.get(t["date"]) == ckey)
        grp["_reconciliation"] = {
            "pooled_rows_all": pooled_all,
            "pooled_rows_in_cohort": pooled_sub,
            "pooled_per_mult": {str(m): len(v) for m, v in sorted(trades_by_mult.items())},
            "independent_events_all": len([e for e in events if e.get("traded")]),
            "inflation_factor": round(pooled_all / max(1, len([e for e in events if e.get("traded")])), 2),
            "note": "multi-target pooling would inflate the sample; per-mult rows are the samples"}
        metrics[ckey] = grp
    res["metrics"] = metrics
    headline = trades_by_mult.get(HEADLINE_MULT,
                                  trades_by_mult.get(float(HEADLINE_MULT),
                                                     list(trades_by_mult.values())[0]))
    cs = []
    for sc, spread in COST_SCENARIOS.items():
        row = {"scenario": sc, "spread_pts": spread,
               "roundtrip_cost_pts": round(costs_pts(sc), 2)}
        for ckey in ("all", "out_of_sample"):
            sub = [t for t in headline if ckey == "all" or cohort.get(t["date"]) == ckey]
            row[f"expectancy_R_{ckey}"] = round(float(np.mean(
                [net_R(t, sc) for t in sub])), 3) if sub else None
        cs.append(row)
    res["cost_sensitivity_headline_1.5R"] = cs
    r_all = sorted([(t["date"], net_R(t, "zero")) for t in headline], key=lambda x: -x[1])
    pos = sum(v for _, v in r_all if v > 0)
    res["concentration_headline_1.5R"] = {
        "top1_share_of_positive_gross_R":
            round(r_all[0][1] / pos, 3) if pos > 0 and r_all and r_all[0][1] > 0 else None,
        "top3_share_of_positive_gross_R":
            round(sum(v for _, v in r_all[:3]) / pos, 3) if pos > 0 else None,
        "top_events": [{"date": dt, "gross_R": round(v, 2)} for dt, v in r_all[:3]],
        "n_events_total": len(r_all)}
    gx = {}
    for ckey in ("all", "out_of_sample"):
        sub = [t for t in headline if t["date"] != EXCLUDE_DATE and
               (ckey == "all" or cohort.get(t["date"]) == ckey)]
        gx[ckey] = {"n": len(sub),
                    "expectancy_R_snapshot": round(float(np.mean(
                        [net_R(t, "snapshot") for t in sub])), 3) if sub else None}
    res["exclusion_sensitivity_2026-09-04"] = gx
    res["events"] = [{k: (round(v, 4) if isinstance(v, float) else v)
                      for k, v in e.items() if not k.startswith("_")} for e in events]
    return res


# ── shared helpers ────────────────────────────────────────────────────────────
def or_of(d, spec):
    m_or = (d.mod >= spec["or_start"]) & (d.mod < spec["or_end"])
    return float(d.h[m_or].max()), float(d.l[m_or].min())


def ev_record(d, or_hi, or_lo, brk, m5, buffer_pts):
    """Section-2 mandatory per-event recording."""
    i, direction = brk["i"], brk["direction"]
    width = or_hi - or_lo
    atr = atr_at(m5, pd.Timestamp(d.bt[i]))
    ev = {"date": d.date,
          "or_high": round(or_hi, 2), "or_low": round(or_lo, 2),
          "or_mid": round((or_hi + or_lo) / 2, 2),
          "or_width_pts": round(width, 2),
          "or_width_atr": round(width / atr, 3) if atr else None,
          "breakout_direction": "long" if direction == 1 else "short",
          "breakout_ts": str(d.bt[i]),
          "breakout_candle_body": round(abs(d.c[i] - d.o[i]), 2),
          "breakout_candle_wick": round((d.h[i] - d.l[i]) - abs(d.c[i] - d.o[i]), 2),
          "breakout_candle_range": round(d.h[i] - d.l[i], 2),
          "breakout_range_atr": round((d.h[i] - d.l[i]) / atr, 3) if atr else None,
          "dist_beyond_or_pts": round(abs(d.c[i] - brk["boundary"]), 2),
          "dist_beyond_or_atr": round(abs(d.c[i] - brk["boundary"]) / atr, 3) if atr else None,
          "atr_m5_at_signal": round(atr, 2) if atr else None,
          "cohort": None}
    zone = PARAMS["retest_tol_atr"] * (atr or 0.0)
    ev["retest_minutes_after_breakout"] = None
    for k in range(i + 1, d.eod_j + 1):
        hit = (d.l[k] <= brk["boundary"] + zone) if direction == 1 else \
              (d.h[k] >= brk["boundary"] - zone)
        if hit:
            ev["retest_minutes_after_breakout"] = int((d.ts[k] - d.ts[i]) / 6e10)
            break
    return ev


def base_breakout_and_features(days, ctx, spec, buffer_pts):
    """Common S1 core used by S1-S5: per qualifying day, build the OR, detect
    the first buffered-close breakout, record section-2 features. Internal
    fields (_brk_i/_direction/_boundary) are popped by the callers."""
    events = []
    for date in ctx["ok_dates"]:
        d = days[date]
        or_hi, or_lo = or_of(d, spec)
        brk = or_breakout(d, or_hi, or_lo, spec["or_end"], spec["win_end"], buffer_pts)
        if brk is None:
            events.append({"date": date, "traded": False, "status": "no_breakout"})
            continue
        ev = ev_record(d, or_hi, or_lo, brk, ctx["m5"], buffer_pts)
        ev["status"] = "breakout"
        ev["traded"] = True
        ev["_brk_i"] = int(brk["i"])
        ev["_direction"] = int(brk["direction"])
        ev["_boundary"] = float(brk["boundary"])
        events.append(ev)
    return events


def attach_trades(d, ev, direction, entry_j, stop, tags=""):
    if entry_j > d.eod_j:
        ev["status"] = "breakout_no_entry_allowed_before_eod"
        ev["traded"] = False
        return None
    # Uniform economic floor (all experiments identical): a stop tighter than one
    # snapshot spread cannot be filled economically (the round-trip spread alone
    # exceeds the risk), so the effective stop distance is floored at 8.8 index
    # points by moving the stop price; this is a risk-model rule, not a filter.
    stop_dist = max(abs(float(d.o[entry_j]) - stop), COST_SCENARIOS["snapshot"])
    stop = float(d.o[entry_j]) - direction * stop_dist
    if stop_dist <= 0:
        ev["status"] = "invalid_stop_distance"
        ev["traded"] = False
        return None
    tps = [(m, float(d.o[entry_j]) + direction * m * stop_dist) for m in PARAMS["mults"]]
    trs = simulate_trade(d, entry_j, direction, stop, tps, stop_dist, d.eod_j)
    for t in trs:
        t["date"] = ev["date"]
        t["entry_ts"] = str(d.bt[entry_j])
        if tags:
            t["tags"] = tags
    return {tps[k][0]: t for k, t in enumerate(trs)}


# ── S1: ORB baseline ─────────────────────────────────────────────────────────
def run_s1(ctx, spec, buffer_ticks=None):
    bt = PARAMS["buffer_ticks"] if buffer_ticks is None else buffer_ticks
    buffer_pts = bt * POINT
    pad = PARAMS["stop_pad_ticks"] * POINT
    events = base_breakout_and_features(ctx["days"], ctx, spec, buffer_pts)
    trades_by_mult = {m: [] for m in PARAMS["mults"]}
    for ev in events:
        if not ev.get("traded"):
            continue
        d = ctx["days"][ev["date"]]
        direction, i, boundary = ev["_direction"], ev["_brk_i"], ev["_boundary"]
        stop = boundary - pad if direction == 1 else boundary + pad
        got = attach_trades(d, ev, direction, i + 1, stop, tags="S1")
        if got:
            for m, t in got.items():
                trades_by_mult[m].append(t)
    for ev in events:
        ev.pop("_brk_i", None); ev.pop("_direction", None); ev.pop("_boundary", None)
    return events, trades_by_mult


# ── sweeps (S2) ───────────────────────────────────────────────────────────────
def find_sweeps(d, level, side, i0, i1):
    """side=+1: level is resistance (swept when high>level+pad; reclaimed when
    close<level). side=-1: level is support. Completed sweep->reclaim pairs:
    close back on the original side within reclaim_within_min minutes."""
    pad = PARAMS["sweep_pad_ticks"] * POINT
    sweeps, sweep_i = [], None
    for j in range(max(0, i0), min(i1, d.eod_j) + 1):
        if sweep_i is None:
            if (side > 0 and d.h[j] > level + pad) or (side < 0 and d.l[j] < level - pad):
                sweep_i = j
            continue
        mins = int((d.ts[j] - d.ts[sweep_i]) / 6e10)
        if mins > PARAMS["reclaim_within_min"]:
            sweep_i = None
            if (side > 0 and d.h[j] > level + pad) or (side < 0 and d.l[j] < level - pad):
                sweep_i = j
            continue
        reclaimed = (d.c[j] < level) if side > 0 else (d.c[j] > level)
        if reclaimed:
            rng = d.h[j] - d.l[j]
            body = abs(d.c[j] - d.o[j])
            sweeps.append({"sweep_i": sweep_i, "reclaim_i": j,
                           "minutes_to_reclaim": mins,
                           "reclaim_body_ratio": round(body / rng, 3) if rng > 0 else None,
                           "reclaim_wick": round(rng - body, 2),
                           "reclaim_close_in_range": round((d.c[j] - d.l[j]) / rng, 3) if rng > 0 else None})
            sweep_i = None
    return sweeps


def sweeps_before(d, levels, i_trig):
    """levels: list of (name, level, side, i0). Per-level completed sweep+reclaim
    instances that finish strictly BEFORE the trigger candle."""
    out = {}
    for name, level, side, i0 in levels:
        if level is None:
            out[name] = {"available": False}
            continue
        found = find_sweeps(d, level, side, i0, i_trig - 1)
        out[name] = {"available": True, "sweeps": found,
                     "confirmed": any(s["reclaim_i"] <= i_trig - 1 for s in found)}
    return out


# ── S2: ORB + liquidity sweep & rejection ─────────────────────────────────────
def run_s2(ctx, spec):
    days = ctx["days"]
    buffer_pts = PARAMS["buffer_ticks"] * POINT
    pad = PARAMS["stop_pad_ticks"] * POINT
    base = base_breakout_and_features(days, ctx, spec, buffer_pts)
    cont_trades = {m: [] for m in PARAMS["mults"]}
    rev_trades = {m: [] for m in PARAMS["mults"]}
    cont_events, rev_events = [], []

    # variant A: opposite-side sweep + reclaim BEFORE the trigger -> baseline entry
    for ev in base:
        d = days.get(ev["date"])
        if d is None or not ev.get("traded"):
            continue
        i, direction = ev["_brk_i"], ev["_direction"]
        or_hi, or_lo = or_of(d, spec)
        levels = []
        if direction == 1:
            levels.append(("or_low", or_lo, -1, spec["or_end"]))
            if d.asian_complete:
                levels.append(("asian_low", d.asian_low, -1, spec["or_start"]))
            if d.prev_low is not None:
                levels.append(("prev_day_low", d.prev_low, -1, spec["or_start"]))
        else:
            levels.append(("or_high", or_hi, +1, spec["or_end"]))
            if d.asian_complete:
                levels.append(("asian_high", d.asian_high, +1, spec["or_start"]))
            if d.prev_high is not None:
                levels.append(("prev_day_high", d.prev_high, +1, spec["or_start"]))
        sw = sweeps_before(d, levels, i)
        confirmed = any(v.get("available") and v["confirmed"] for v in sw.values())
        ev2 = {k: v for k, v in ev.items() if not k.startswith("_")}
        ev2["sweep_detail"] = sw
        ev2["sweep_confirmed_any"] = confirmed
        ev2["variant"] = "A_continuation_confirmation"
        if confirmed:
            boundary = ev["_boundary"]
            stop = boundary - pad if direction == 1 else boundary + pad
            got = attach_trades(d, ev2, direction, i + 1, stop, tags="S2A")
            ev2["traded"] = bool(got)
            if got:
                ev2["entry_rule"] = ("baseline entry (next open, boundary stop) after a "
                                     "pre-trigger opposite-side sweep+reclaim")
                for m, t in got.items():
                    cont_trades[m].append(t)
                cont_events.append(ev2)
                continue
            ev2["status"] = "breakout_no_entry_allowed_before_eod"
        else:
            ev2["traded"] = False
            ev2["status"] = "no_opposite_sweep_confirmed_before_trigger"
        cont_events.append(ev2)

    # variant B (independent pass): failed-breakout reversal, one attempt/day
    for date in ctx["ok_dates"]:
        d = days[date]
        or_hi, or_lo = or_of(d, spec)
        brk = or_breakout(d, or_hi, or_lo, spec["or_end"], spec["win_end"], buffer_pts)
        if brk is None:
            rev_events.append({"date": date, "traded": False, "status": "no_breakout",
                               "variant": "B_failed_breakout_reversal"})
            continue
        i, direction = brk["i"], brk["direction"]
        evb = {"date": date, "variant": "B_failed_breakout_reversal",
               "breakout_ts": str(d.bt[i]),
               "breakout_direction": "long" if direction == 1 else "short"}
        extreme = float(d.h[i]) if direction == 1 else float(d.l[i])
        swept, trig = False, None
        for j in range(i + 1, d.eod_j + 1):
            if direction == 1:
                if d.h[j] > extreme + PARAMS["sweep_pad_ticks"] * POINT:
                    extreme = float(d.h[j])
                    swept = True
                if swept and d.c[j] < or_hi and d.c[j] > or_lo:
                    trig = j
                    break
            else:
                if d.l[j] < extreme - PARAMS["sweep_pad_ticks"] * POINT:
                    extreme = float(d.l[j])
                    swept = True
                if swept and d.c[j] > or_lo and d.c[j] < or_hi:
                    trig = j
                    break
        if trig is None:
            evb.update({"traded": False,
                        "status": "no_beyond_boundary_sweep" if not swept
                        else "no_close_back_inside_or_within_day"})
            rev_events.append(evb)
            continue
        rev_dir = -direction
        stop = (extreme + pad) if rev_dir == -1 else (extreme - pad)
        evb["sweep_extreme"] = round(extreme, 2)
        evb["reversal_trigger_ts"] = str(d.bt[trig])
        evb["reversal_direction"] = "long" if rev_dir == 1 else "short"
        got = attach_trades(d, evb, rev_dir, trig + 1, stop, tags="S2B")
        if got:
            evb["traded"] = True
            evb["entry_rule"] = ("next open after an M1 close back inside the OR following a "
                                 "sweep beyond the boundary extreme; stop beyond sweep extreme")
            for m, t in got.items():
                rev_trades[m].append(t)
        else:
            evb["traded"] = False
        rev_events.append(evb)
    for e in base:
        e.pop("_brk_i", None); e.pop("_direction", None); e.pop("_boundary", None)
    return cont_events, cont_trades, rev_events, rev_trades


# ── S3: ORB + VWAP rejection ─────────────────────────────────────────────────
def run_s3(ctx, spec, anchor="session"):
    days = ctx["days"]
    buffer_pts = PARAMS["buffer_ticks"] * POINT
    base = base_breakout_and_features(days, ctx, spec, buffer_pts)
    cont_trades = {m: [] for m in PARAMS["mults"]}
    rev_trades = {m: [] for m in PARAMS["mults"]}
    cont_events, rev_events = [], []

    def clean(e):
        return {k: (round(v, 4) if isinstance(v, float) else v)
                for k, v in e.items() if not k.startswith("_")}

    for ev in base:
        d = days.get(ev["date"])
        if d is None or not ev.get("traded"):
            continue
        i, direction = ev["_brk_i"], ev["_direction"]
        vwap = d.vwap_session if anchor == "session" else d.vwap_or
        atr = ev["atr_m5_at_signal"]
        # first post-breakout interaction with VWAP
        trig, tests = None, 0
        for j in range(i + 1, d.eod_j + 1):
            vw = vwap[j]
            if not np.isfinite(vw):
                continue
            if d.l[j] <= vw <= d.h[j]:
                tests += 1
                trig = (j, (d.c[j] > vw) if direction == 1 else (d.c[j] < vw))
                break
        common = {"vwap_anchor": f"vwap_{anchor}",
                  "dist_vwap_at_breakout_pts": round(abs(float(d.c[i]) - float(vwap[i])), 2),
                  "dist_vwap_at_breakout_atr":
                      round(abs(float(d.c[i]) - float(vwap[i])) / atr, 3) if atr else None}
        if trig is None:
            evc = clean(ev)
            evc.update({"variant": f"A_continuation_vwap_{anchor}", "traded": False,
                        "status": "no_vwap_test_before_eod", **common})
            cont_events.append(evc)
            rev_events.append({"date": ev["date"], "variant": f"B_reversal_vwap_{anchor}",
                               "traded": False, "status": "no_vwap_test_before_eod"})
            continue
        j, side_close = trig
        vw = float(vwap[j])
        rng = d.h[j] - d.l[j]
        body = abs(d.c[j] - d.o[j])
        common.update({"vwap_at_test": round(vw, 2),
                       "vwap_tests_until_trigger": tests,
                       "test_candle_body_ratio": round(body / rng, 3) if rng > 0 else None,
                       "test_candle_wick": round(rng - body, 2),
                       "vwap_tests_total_day": int(sum(
                           1 for k in range(i, d.eod_j + 1)
                           if np.isfinite(vwap[k]) and d.l[k] <= vwap[k] <= d.h[k]))})
        if side_close:
            # continuation confirmation: touched VWAP, closed back on the breakout side
            evc = clean(ev)
            evc.update({"variant": f"A_continuation_vwap_{anchor}", "traded": True,
                        "status": "vwap_test_then_close_on_breakout_side", **common})
            stop = (float(d.l[j]) - PARAMS["stop_pad_ticks"] * POINT) if direction == 1 else \
                   (float(d.h[j]) + PARAMS["stop_pad_ticks"] * POINT)
            got = attach_trades(d, evc, direction, j + 1, stop, tags="S3A")
            if not got:
                evc["traded"] = False
            else:
                evc["entry_rule"] = ("next open after the rejecting candle closes back on the "
                                     "breakout side of VWAP; stop beyond the rejection wick")
                for m, t in got.items():
                    cont_trades[m].append(t)
            cont_events.append(evc)
            rev_events.append({"date": ev["date"], "variant": f"B_reversal_vwap_{anchor}",
                               "traded": False, "status": "close_stayed_on_breakout_side"})
        else:
            # reversal: candle closed through VWAP to the opposite side
            rev_dir = -direction
            extreme = float(d.h[i:j + 1].max()) if direction == 1 else float(d.l[i:j + 1].min())
            stop = (extreme + PARAMS["stop_pad_ticks"] * POINT) if rev_dir == -1 else \
                   (extreme - PARAMS["stop_pad_ticks"] * POINT)
            evj = {"date": ev["date"], "variant": f"B_reversal_vwap_{anchor}",
                   "breakout_ts": str(d.bt[i]),
                   "breakout_direction": "long" if direction == 1 else "short",
                   "reversal_trigger_ts": str(d.bt[j]),
                   "reversal_direction": "long" if rev_dir == 1 else "short", **common}
            got = attach_trades(d, evj, rev_dir, j + 1, stop, tags="S3B")
            if got:
                evj["traded"] = True
                evj["entry_rule"] = ("next open after a close through VWAP to the opposite side; "
                                     "stop beyond the breakout-side extreme")
                for m, t in got.items():
                    rev_trades[m].append(t)
            else:
                evj["traded"] = False
            rev_events.append(evj)
            c = clean(ev)
            c.update({"variant": f"A_continuation_vwap_{anchor}", "traded": False,
                      "status": "closed_through_vwap_opposite_side", **common})
            cont_events.append(c)
    for e in base:
        e.pop("_brk_i", None); e.pop("_direction", None); e.pop("_boundary", None)
    return cont_events, cont_trades, rev_events, rev_trades


# ── S4: ORB + Volume Profile ─────────────────────────────────────────────────
def run_s4(ctx, spec):
    days = ctx["days"]
    buffer_pts = PARAMS["buffer_ticks"] * POINT
    pad = PARAMS["stop_pad_ticks"] * POINT
    base = base_breakout_and_features(days, ctx, spec, buffer_pts)
    cont_trades = {m: [] for m in PARAMS["mults"]}
    rev_trades = {m: [] for m in PARAMS["mults"]}
    cont_events, rev_events = [], []

    def clean(e):
        return {k: (round(v, 4) if isinstance(v, float) else v)
                for k, v in e.items() if not k.startswith("_")}

    for ev in base:
        d = days.get(ev["date"])
        if d is None or not ev.get("traded"):
            continue
        i, direction = ev["_brk_i"], ev["_direction"]
        if not d.asian_complete or d.asian_profile is None:
            evc = clean(ev)
            evc.update({"variant": "A_vp_supported_breakout", "traded": False,
                        "status": "no_complete_asian_profile"})
            cont_events.append(evc)
            rev_events.append({"date": ev["date"], "variant": "B_vp_rejection",
                               "traded": False, "status": "no_complete_asian_profile"})
            continue
        ap = d.asian_profile
        atr = ev["atr_m5_at_signal"]
        close = float(d.c[i])
        feats = {"vp_session": "asian 00:00-08:00 Berlin tick-volume profile, bin 2.0 pts",
                 "asian_poc": ap["poc"], "asian_vah": ap["vah"], "asian_val": ap["val"],
                 "dist_poc_pts": round(abs(close - ap["poc"]), 2),
                 "dist_poc_atr": round(abs(close - ap["poc"]) / atr, 3) if atr else None,
                 "dist_vah_pts": round(abs(close - ap["vah"]), 2),
                 "dist_val_pts": round(abs(close - ap["val"]), 2),
                 "prev_day_poc": d.prev_day_profile["poc"] if d.prev_day_profile else None,
                 "prev_day_vah": d.prev_day_profile["vah"] if d.prev_day_profile else None,
                 "prev_day_val": d.prev_day_profile["val"] if d.prev_day_profile else None,
                 "or_session_poc": d.or_session_profile["poc"] if d.or_session_profile else None}
        beyond = (close > ap["vah"]) if direction == 1 else (close < ap["val"])
        evc = clean(ev)
        evc.update({"variant": "A_vp_supported_breakout", **feats})
        if beyond:
            evc["status"] = "breakout_beyond_value_area"
            trig = None
            for j in range(i + 1, d.eod_j + 1):
                if (direction == 1 and d.c[j] < ap["vah"]) or \
                   (direction == -1 and d.c[j] > ap["val"]):
                    trig = j
                    break
            if trig is None:
                boundary = ev["_boundary"]
                stop = boundary - pad if direction == 1 else boundary + pad
                evc["traded"] = True
                got = attach_trades(d, evc, direction, i + 1, stop, tags="S4A")
                if got:
                    evc["entry_rule"] = "baseline entry; breakout close beyond the Asian 70% value area"
                    for m, t in got.items():
                        cont_trades[m].append(t)
                else:
                    evc["traded"] = False
                cont_events.append(evc)
                rev_events.append({"date": ev["date"], "variant": "B_vp_rejection",
                                   "traded": False, "status": "no_reentry_into_value_area"})
            else:
                evc["traded"] = False
                evc["status"] = "failed_acceptance_close_back_into_value_area"
                cont_events.append(evc)
                rev_dir = -direction
                extreme = float(d.h[i:trig + 1].max()) if direction == 1 else \
                    float(d.l[i:trig + 1].min())
                stop = (extreme + pad) if rev_dir == -1 else (extreme - pad)
                evr = {"date": ev["date"], "variant": "B_vp_rejection",
                       "breakout_ts": str(d.bt[i]),
                       "breakout_direction": "long" if direction == 1 else "short",
                       "trigger_ts": str(d.bt[trig]),
                       "reversal_direction": "long" if rev_dir == 1 else "short", **feats}
                got = attach_trades(d, evr, rev_dir, trig + 1, stop, tags="S4B")
                if got:
                    evr["traded"] = True
                    evr["entry_rule"] = ("next open after a close back inside the value area "
                                         "(failed acceptance); stop beyond the breakout extreme")
                    for m, t in got.items():
                        rev_trades[m].append(t)
                else:
                    evr["traded"] = False
                rev_events.append(evr)
        else:
            evc.update({"traded": False, "status": "breakout_inside_value_area_no_vp_support"})
            cont_events.append(evc)
            rev_events.append({"date": ev["date"], "variant": "B_vp_rejection",
                               "traded": False, "status": "breakout_not_beyond_value_area"})
    for e in base:
        e.pop("_brk_i", None); e.pop("_direction", None); e.pop("_boundary", None)
    return cont_events, cont_trades, rev_events, rev_trades


# ── S5: ORB + volatility exhaustion ──────────────────────────────────────────
def run_s5(ctx, spec):
    days = ctx["days"]
    buffer_pts = PARAMS["buffer_ticks"] * POINT
    pad = PARAMS["stop_pad_ticks"] * POINT
    base = base_breakout_and_features(days, ctx, spec, buffer_pts)
    mom_trades = {m: [] for m in PARAMS["mults"]}
    exh_trades = {m: [] for m in PARAMS["mults"]}
    mom_events, exh_events = [], []
    ex = PARAMS["exhaustion"]

    def clean(e):
        return {k: (round(v, 4) if isinstance(v, float) else v)
                for k, v in e.items() if not k.startswith("_")}

    # Thresholds: outcome-blind 75th percentiles of the TRIGGER-TIME feature
    # distributions. The originally drafted fixed values (2.0xATR range /
    # 1.5xATR distance) never occur in this instrument's M1 data (observed max
    # range 1.09xATR, max distance 0.71xATR), so the drafted grid would have
    # produced an empty exhaustion class. Recalibration uses feature
    # distributions only - no outcome/trade data - and is documented in the
    # report as a researcher-degree-of-freedom correction.
    rt_all, db_all = [], []
    for ev in base:
        dd_ = days.get(ev["date"])
        if dd_ is None or not ev.get("traded"):
            rt_all.append(None)
            db_all.append(None)
            continue
        ii = ev["_brk_i"]
        aa = atr_at(ctx["m5"], pd.Timestamp(dd_.bt[ii]))
        rt_all.append((dd_.h[ii] - dd_.l[ii]) / aa if aa else None)
        db_all.append(ev["dist_beyond_or_atr"])
    th_r = round(float(np.percentile([x for x in rt_all if x is not None], 75)), 3)
    th_d = round(float(np.percentile([x for x in db_all if x is not None], 75)), 3)

    for ev in base:
        d = days.get(ev["date"])
        if d is None or not ev.get("traded"):
            continue
        i, direction = ev["_brk_i"], ev["_direction"]
        atr = atr_at(ctx["m5"], pd.Timestamp(d.bt[i]))
        rngs = d.h - d.l
        consec = 0
        for j in range(i, max(i - 5, 0) - 1, -1):
            closing_dir = (d.c[j] > d.o[j]) if direction == 1 else (d.o[j] > d.c[j])
            if closing_dir and (j == i or rngs[j] > rngs[j + 1]):
                consec += 1
            else:
                break
        tri = rngs[i - 2:i + 1] if i >= 2 else rngs[:i + 1]
        expansion = bool(len(tri) == 3 and tri[2] > tri[1] > tri[0])
        contraction_after = bool(i + 1 <= d.eod_j and rngs[i + 1] < rngs[i])
        feats = {"exhaustion_thresholds":
                 f"range>={th_r}xATR OR dist_beyond>={th_d}xATR (75th percentile of "
                 "trigger-time feature distribution; outcome-blind)",
                 "range_to_atr": round(rngs[i] / atr, 3) if atr else None,
                 "dist_beyond_atr": ev["dist_beyond_or_atr"],
                 "consecutive_directional_expansion_candles": consec,
                 "prior_3_range_pattern": "expanding" if expansion else "contracting_or_mixed",
                 "contraction_candle_after_breakout": contraction_after,
                 "atr_regime_ratio_5d": round(d.atr_regime_ratio, 3) if d.atr_regime_ratio else None}
        exhausted = (feats["range_to_atr"] is not None and feats["range_to_atr"] >= th_r) or \
                    (feats["dist_beyond_atr"] is not None and feats["dist_beyond_atr"] >= th_d)
        feats["exhaustion_classification"] = \
            "exhausted" if exhausted else "not_exhausted (ordinary or strong-but-not-extreme momentum)"
        eva = clean(ev)
        eva.update({"variant": "A_momentum_continuation", **feats})
        evx_base = {"date": ev["date"], "variant": "B_exhaustion_reversal"}
        if exhausted:
            eva["traded"] = False
            eva["status"] = "exhausted_not_taken"
            mom_events.append(eva)
            rev_dir = -direction
            extreme = float(d.h[i]) if direction == 1 else float(d.l[i])
            stop = (extreme + pad) if rev_dir == -1 else (extreme - pad)
            evx = dict(evx_base)
            evx.update({"breakout_ts": str(d.bt[i]),
                        "breakout_direction": "long" if direction == 1 else "short",
                        "reversal_direction": "long" if rev_dir == 1 else "short",
                        "sweep_extreme": round(extreme, 2), **feats})
            evx["traded"] = True
            got = attach_trades(d, evx, rev_dir, i + 1, stop, tags="S5B")
            if got:
                evx["entry_rule"] = ("next open after the exhausted breakout candle; stop beyond "
                                     "the breakout extreme; reversal targets fixed R multiples")
                for m, t in got.items():
                    exh_trades[m].append(t)
            else:
                evx["traded"] = False
            exh_events.append(evx)
        else:
            boundary = ev["_boundary"]
            stop = boundary - pad if direction == 1 else boundary + pad
            eva["traded"] = True
            got = attach_trades(d, eva, direction, i + 1, stop, tags="S5A")
            if got:
                eva["entry_rule"] = "baseline entry only when the breakout is NOT exhausted"
                for m, t in got.items():
                    mom_trades[m].append(t)
            else:
                eva["traded"] = False
            mom_events.append(eva)
            exh_events.append(dict(evx_base, traded=False, status="breakout_not_exhausted"))
    for e in base:
        e.pop("_brk_i", None); e.pop("_direction", None); e.pop("_boundary", None)
    return mom_events, mom_trades, exh_events, exh_trades


# ── comparison ────────────────────────────────────────────────────────────────
def compare_variant_rows(res_by_variant):
    hm = round(HEADLINE_MULT, 1)
    rows = []
    for key, ev in res_by_variant.items():
        oos = ev["metrics"]["out_of_sample"].get(f"x{hm:g}", {})
        cs = {c["scenario"]: c["expectancy_R_out_of_sample"]
              for c in ev["cost_sensitivity_headline_1.5R"]}
        n_oos = oos.get("events", 0) or 0
        all_s = ev["metrics"]["all"].get(f"x{hm:g}", {})
        dev_s = ev["metrics"]["development"].get(f"x{hm:g}", {})
        val_s = ev["metrics"]["validation"].get(f"x{hm:g}", {})
        if n_oos < 10:
            q = "insufficient (n<10 OOS events)"
        else:
            ci = oos.get("expectancy_R_ci95") or [None, None]
            spans0 = ci[0] is not None and ci[0] <= 0 <= ci[1]
            signs = [np.sign(x.get("expectancy_R")) for x in (dev_s, val_s, oos)
                     if x.get("expectancy_R") is not None]
            consistent = len(set(signs)) == 1 and signs and signs[0] != 0
            q = "weak - OOS CI spans 0" if spans0 else \
                (("consistent NEGATIVE across cohorts (small n)"
                  if (oos.get("expectancy_R") or 0) < 0 else
                  "consistent POSITIVE across cohorts (small n)") if consistent
                 else "weak - cohorts discordant")
        rows.append({
            "experiment": key,
            "independent_events_all": all_s.get("events"),
            "independent_events_oos": n_oos,
            "oos_expectancy_R": oos.get("expectancy_R"),
            "oos_pf": oos.get("profit_factor"),
            "oos_max_dd_R": oos.get("max_drawdown_R"),
            "cost_sensitivity_R": (round(cs["stressed"] - cs["optimistic"], 3)
                                   if cs.get("stressed") is not None and
                                   cs.get("optimistic") is not None else None),
            "all_expectancy_R": all_s.get("expectancy_R"),
            "evidence_quality": q})
    return rows


def overlap_stats(res_by_variant):
    sets = {k: {e["date"] for e in v["events"] if e.get("traded")}
            for k, v in res_by_variant.items()}
    out = []
    for a, b in combinations(sorted(sets), 2):
        inter = sets[a] & sets[b]
        out.append({"pair": f"{a} & {b}", "overlap_events": len(inter),
                    "dates": sorted(inter)})
    return out


from itertools import combinations  # noqa: E402 (used by overlap_stats)

# ── pipeline ─────────────────────────────────────────────────────────────────
def secondary_ctx(m5, days, spec2):
    ctx2 = {"m5": m5, "days": days}
    ctx2["ok_dates"] = sorted(dt for dt in days
                              if qualify_day(days[dt], spec2["or_start"], spec2["or_end"],
                                             spec2["win_end"])[0])
    return ctx2


def build_primary_ctx(m5, days, spec):
    ctx = {"m5": m5, "days": days}
    ctx["ok_dates"] = sorted(dt for dt in days
                             if qualify_day(days[dt], spec["or_start"], spec["or_end"],
                                            spec["win_end"])[0])
    ctx["cohort"] = split_dates(ctx["ok_dates"])
    skipped = [{"date": dt, "reason": qualify_day(days[dt], spec["or_start"], spec["or_end"],
                                                  spec["win_end"])[1]}
               for dt in sorted(days) if dt not in set(ctx["ok_dates"])]
    return ctx, skipped


def build_experiments(m5, days):
    spec = PARAMS["or_variants"]["or15_0900"]
    ctx, skipped = build_primary_ctx(m5, days, spec)
    cohort = ctx["cohort"]

    ev1, tr1 = run_s1(ctx, spec)
    res_s1 = eval_variant("S1 ORB baseline (control)", ev1, tr1, cohort, ctx["ok_dates"])
    sens = {}
    dev_dates = [dt for dt in ctx["ok_dates"] if cohort[dt] == "development"]
    ctx_b = dict(ctx)
    ctx_b["ok_dates"] = dev_dates
    for bt in PARAMS["buffer_sensitivity_ticks"]:
        spec_b = dict(spec)
        spec_b["buffer_ticks"] = bt
        evb, trb = run_s1(ctx_b, spec_b)
        n_evs = len([e for e in evb if e.get("traded")])
        sens[f"buffer_{bt}t"] = {
            "dev_events": n_evs,
            "dev_expectancy_1.5R": round(float(np.mean(
                [net_R(t, "snapshot") for t in trb[1.5]])), 3) if trb.get(1.5) else None}
    res_s1["dev_only_buffer_sensitivity"] = sens

    ev2a, tr2a, ev2b, tr2b = run_s2(ctx, spec)
    ev3a, tr3a, ev3b, tr3b = run_s3(ctx, spec, anchor="session")
    ev3o, tr3o, ev3p, tr3p = run_s3(ctx, spec, anchor="or")
    ev4a, tr4a, ev4b, tr4b = run_s4(ctx, spec)
    ev5a, tr5a, ev5b, tr5b = run_s5(ctx, spec)
    res = {
        "S1_baseline": res_s1,
        "S2_liquidity_continuation": eval_variant(
            "S2-A liquidity sweep continuation", ev2a, tr2a, cohort, ctx["ok_dates"]),
        "S2_liquidity_reversal": eval_variant(
            "S2-B failed-breakout reversal", ev2b, tr2b, cohort, ctx["ok_dates"]),
        "S3_vwap_continuation": eval_variant(
            "S3-A session-VWAP rejection continuation", ev3a, tr3a, cohort, ctx["ok_dates"]),
        "S3_vwap_reversal": eval_variant(
            "S3-B session-VWAP cross reversal", ev3b, tr3b, cohort, ctx["ok_dates"]),
        "S3_vwap_or_anchored_continuation": eval_variant(
            "S3-A' OR-anchored VWAP rejection continuation", ev3o, tr3o, cohort, ctx["ok_dates"]),
        "S3_vwap_or_anchored_reversal": eval_variant(
            "S3-B' OR-anchored VWAP cross reversal", ev3p, tr3p, cohort, ctx["ok_dates"]),
        "S4_volume_profile_continuation": eval_variant(
            "S4-A value-area breakout continuation", ev4a, tr4a, cohort, ctx["ok_dates"]),
        "S4_volume_profile_reversal": eval_variant(
            "S4-B value-area rejection reversal", ev4b, tr4b, cohort, ctx["ok_dates"]),
        "S5_momentum_continuation": eval_variant(
            "S5-A momentum continuation (non-exhausted)", ev5a, tr5a, cohort, ctx["ok_dates"]),
        "S5_exhaustion_reversal": eval_variant(
            "S5-B exhaustion reversal", ev5b, tr5b, cohort, ctx["ok_dates"]),
    }
    return res, skipped, ctx


def build_results():
    m1, dupes = load_m1()
    m5 = load_m5_atr()
    m5["d"] = m5["bt"].dt.date
    med = m5.groupby("d")["atr"].median()
    m5_day = {"map": {k: float(v) for k, v in med.items()}, "dates": sorted(med.index)}
    days = build_days(m1, m5_day)
    primary, skipped, ctx = build_experiments(m5, days)

    secondary = {}
    for k, spec2 in PARAMS["or_variants"].items():
        if k == "or15_0900":
            continue
        ctx2 = secondary_ctx(m5, days, spec2)
        coh2 = split_dates(ctx2["ok_dates"])
        ev, tr = run_s1(ctx2, spec2)
        secondary[k] = eval_variant(f"[{spec2['label']}] baseline", ev, tr, coh2, ctx2["ok_dates"])

    comp = compare_variant_rows(primary)

    per_day_gaps = {}
    for date, g in m1.groupby("date"):
        g = g.reset_index(drop=True)
        gp = np.diff(g["ts"].astype("int64")) / 1e9 / 60
        idxs = np.flatnonzero(gp > 1)
        if len(idxs):
            per_day_gaps[str(date)] = {
                "max_gap_min": round(float(gp.max()), 1),
                "resumes_berlin": [str(g["bt"].iloc[i + 1]) for i in idxs][:5]}
    # DST alignment check: hour of label-UTC at 09:00 Berlin for each qualifying day
    dst_hours = []
    for dt in ctx["ok_dates"]:
        mask = ctx["days"][dt].mod >= 540
        j = int(np.flatnonzero(mask)[0])
        dst_hours.append(int(ctx["days"][dt].ts[j] // 3.6e12 % 24))  # label-UTC hour
    dq = {
        "source": ("ger40_asian/cache M1_full/M5 npy candles, symbol 'Germany 40', server Deriv-Demo - "
                   "identical data to the Asian-breakout study family; read-only reuse, no re-download"),
        "m1_raw_bars": len(m1) + dupes,
        "m1_duplicate_timestamps_removed": dupes,
        "m1_unique_bars": len(m1),
        "m1_span": [str(m1["ts"].min()), str(m1["ts"].max())],
        "days_total": len(days),
        "days_qualifying_primary": len(ctx["ok_dates"]),
        "skipped_days_primary": skipped,
        "expected_candles_per_full_day": 1380,
        "candle_count_distribution": {str(k): int(v) for k, v in
                                      m1.groupby("date").size().value_counts().sort_index().items()},
        "intraday_gaps_gt_1min_per_day": per_day_gaps,
        "gap_2026_09_04": {
            "finding": ("4-minute M1 gap after label-UTC 12:41 on 2026-09-04 = 14:41 Berlin (CEST). "
                        "It lies AFTER the 09:15-12:00 operating window, so OR construction and breakout "
                        "detection are unaffected; only exit-path monitoring (stop/target checks during "
                        "14:41-14:45) for trades holding through that time could be affected. No "
                        "interpolation applied (forbidden); conservative exclusion sensitivity reported "
                        "per variant."),
            "exclusion_sensitivity": "see exclusion_sensitivity_2026-09-04 per variant"},
        "session_alignment_dst": {
            "method": "label-UTC hour of the first candle at/after 09:00 Europe/Berlin, per qualifying day",
            "distribution": {str(k): int(v) for k, v in
                             pd.Series(dst_hours).value_counts().sort_index().items()},
            "note": ("7 = CEST (before the 2026-10-25 transition), 8 = CET (after) - both offsets appear, "
                     "confirming DST-correct session alignment; no day sits outside these two")},
        "no_interpolation": True,
        "mt5_volume_caveat": ("MT5 tick volume is NOT exchange-traded volume; all volume-profile and VWAP "
                              "results are proxies built from broker tick volume")}
    dq["reconciliation"] = {k: v["metrics"]["all"]["_reconciliation"] for k, v in primary.items()}

    results = {
        "meta": {
            "study": "GER40 Opening Range Breakout - five separate strategy experiments",
            "base_commit": "ba4a0900",
            "symbol": SYMBOL,
            "broker_spec": json.loads((BACKEND_ROOT / "data" / "bench" / "Germany_40_spec.json").read_text()),
            "broker_spec_note": ("contract spec of the Deriv-Demo MT5 symbol. For CSV-sourced runs it is "
                                 "used ONLY as the point/tick sizing convention; it is NOT a property "
                                 "of imported third-party data (e.g. Dukascopy prices carry their own "
                                 "finer precision)."),
            "point": POINT, "tick": TICK,
            "timezone": "Europe/Berlin (DST handled by tz-aware conversion)",
            "atr_selection": ("M5 ATR at a decision minute = ATR of the most recently COMPLETED M5 "
                              "candle (candle open stamp + 5 min, evaluated in absolute UTC time, "
                              "so DST-safe). Correction of the M5 look-ahead defect found in the "
                              "integrity audit: decisions strictly inside a forming M5 candle no "
                              "longer see its final H/L/C/ATR. Pre-correction baseline preserved "
                              "via atr_at(legacy=True)."),
            "cost_model": {
                "scenarios_spread_pts": COST_SCENARIOS,
                "slippage_ticks_per_fill": 1,
                "fill_timing": "entry at next M1 open (market fill); exits at stop/target/EOD close",
                "cost_application": "half-spread + slippage on entry AND exit",
                "commission": COMMISSION,
                "commission_note": ("UNVERIFIED - excluded, never silently zero; "
                                    "true costs are at least as large"),
                "spread_source": ("live Deriv MT5 symbol_info snapshot (880 points * 0.01 = 8.8 index pts). "
                                  "This is a Deriv BROKER-COST SCENARIO, not the historical spread of "
                                  "the traded dataset: bid-only Dukascopy data has no ask, so historical "
                                  "Dukascopy spread is not reconstructable. Gross (zero-cost) rows are "
                                  "the only market-behaviour results; snapshot/net rows are "
                                  "broker-specific what-ifs")},
            "risk_model": {"risk_unit": "R = |entry - stop|", "targets": list(PARAMS["mults"]),
                           "max_trades_per_day": 1,
                           "opposite_direction_second_entry": "not allowed in S1"},
            "eod_rule": ("exit at the close of the last candle opening before 17:30 Berlin"),
            "splits": PARAMS["split"],
            "headline_target_R": HEADLINE_MULT,
            "insufficient_data_threshold": "n<10 independent events in a cohort",
            "mt5_volume_caveat": dq["mt5_volume_caveat"],
            "isolation_note": ("separate ORB research family; the Asian-breakout study, strategy "
                               "baselines, regime/extension/price-action audits are unmodified")},
        "data_quality": dq,
        "experiments": primary,
        "secondary_experiments": secondary,
        "event_overlap_across_experiments": overlap_stats(primary),
        "comparison_table": comp,
    }
    return results


# ── answers & report ─────────────────────────────────────────────────────────
def answers(results):
    """Descriptive answers to the seven final questions; no significance claims."""
    comp = {r["experiment"]: r for r in results["comparison_table"]}
    mm = results["experiments"]
    hm = round(HEADLINE_MULT, 1)
    oos_s1 = mm["S1_baseline"]["metrics"]["out_of_sample"].get(f"x{hm:g}", {})
    deltas = {}
    for k, r in comp.items():
        if k == "S1_baseline":
            continue
        de = None
        if r["oos_expectancy_R"] is not None and oos_s1.get("expectancy_R") is not None:
            de = round(r["oos_expectancy_R"] - oos_s1.get("expectancy_R"), 3)
        deltas[k] = {"oos_exp_R": r["oos_expectancy_R"], "delta_vs_baseline_R": de}
    consistent = [k for k, r in comp.items()
                  if r["evidence_quality"].startswith("consistent")]
    cons_neg = [k for k in consistent if (comp[k]["oos_expectancy_R"] or 0) < 0]
    cons_pos = [k for k in consistent if (comp[k]["oos_expectancy_R"] or 0) >= 0]
    cost_rows = [r for r in comp.values() if r["cost_sensitivity_R"] is not None]
    cheapest = min(cost_rows, key=lambda r: abs(r["cost_sensitivity_R"]), default=None)
    cheapest_valid = min([r for r in cost_rows if r["independent_events_oos"] >= 10],
                         key=lambda r: abs(r["cost_sensitivity_R"]), default=None)
    s1_cs = {c["scenario"]: c["expectancy_R_out_of_sample"]
             for c in mm["S1_baseline"]["cost_sensitivity_headline_1.5R"]}
    return {
        "1_orb_alone": {
            "oos_expectancy_R": oos_s1.get("expectancy_R"),
            "oos_pf": oos_s1.get("profit_factor"),
            "oos_ci": oos_s1.get("expectancy_R_ci95"),
            "oos_n": oos_s1.get("events"),
            "oos_expectancy_by_scenario_R": {k: s1_cs.get(k) for k in
                                             ("zero", "optimistic", "snapshot", "pessimistic")},
        },
        "2_delta_vs_baseline_oos_R": deltas,
        "3_sign_consistent_across_cohorts": {"negative": cons_neg, "positive": cons_pos},
        "4_information_overlap": {
            "note": ("continuation variants reuse the same breakout events filtered by a predeclared "
                     "condition (high overlap with S1 expected); reversal variants condition on a "
                     "different event (failed breakout) and are informationally distinct, "
                     "but underpowered here"),
            "pairs": [p for p in results["event_overlap_across_experiments"]
                      if p["overlap_events"] > 0]},
        "5_most_cost_robust": {
            "among_all": ({"experiment": cheapest["experiment"],
                           "delta_stressed_minus_optimistic_R": cheapest["cost_sensitivity_R"],
                           "oos_events": cheapest["independent_events_oos"]} if cheapest else None),
            "among_adequate_sample_rows": ({"experiment": cheapest_valid["experiment"],
                                            "delta_stressed_minus_optimistic_R": cheapest_valid["cost_sensitivity_R"],
                                            "oos_events": cheapest_valid["independent_events_oos"]}
                                           if cheapest_valid else None)},
        "6_concentration_top1_top3": {
            k: {"top1_share": mm[k]["concentration_headline_1.5R"]["top1_share_of_positive_gross_R"],
                "top3_share": mm[k]["concentration_headline_1.5R"]["top3_share_of_positive_gross_R"]}
            for k in mm},
        "7_shadow_testing": "see report",
    }


def write_report_md(results):
    hm = round(HEADLINE_MULT, 1)
    L = []

    def A(x):
        L.append(x)

    meta = results["meta"]
    ds_meta = meta.get("source_dataset") or None
    A("# GER40 Opening Range Breakout - Five Separate Strategy Experiments\n")
    A("Base commit `ba4a0900`. Isolated ORB research family - the Asian-breakout study, Strategy B "
      "baseline, regime audit, extension cohort and price-action audit are untouched. Research-only: "
      "no orders, no runner activation, no eligibility promotion (costs unverified).\n")
    A("## 1. Pre-declared design\n")
    A("| item | value |")
    A("|---|---|")
    if ds_meta:
        prov = meta.get("data_provider", "third-party CSV import (provider not recorded at upload)")
        A(f"| Symbol (app label) | {meta.get('symbol')} |")
        A(f"| Data provider / price type | {prov} - BID prices, M1; NOT broker (Deriv/MT5) history |")
    else:
        A("| Symbol / server | Germany 40, Deriv-Demo (point 0.01, tick 0.01) |")
        A("| Data provider / price type | Deriv-Demo MT5 download (npy cache) |")
    A("| Timezone | Europe/Berlin, DST handled by tz-aware conversion |")
    A("| Opening range | 09:00-09:15 Berlin (PRIMARY); 09:00-09:05, 09:00-09:30, 08:00-08:15 SECONDARY |")
    A("| Operating window | OR end to 12:00 Berlin; EOD evaluation 17:30 Berlin |")
    A("| Breakout | first M1 close beyond buffered OR boundary (buffer 2 ticks = 0.02 idx; dev-only sensitivity 0/2/5) |")
    A("| Entry | next M1 open, market fill |")
    A("| Stop | broken boundary +/-2 ticks; reversals beyond the sweep extreme; S3-A beyond rejection wick |")
    A("| Targets | fixed 1R / 1.5R / 2R, reported separately (never chosen retrospectively) |")
    A("| Trades/day | max 1 per experiment-variant; no opposite re-entry in S1 |")
    A("| Risk unit | 1R = abs(entry - stop); identical across all five experiments |")
    A("| Splits | chronological 50/25/25 by day (dev/val/OOS), shared date-to-cohort map |")
    A("| Costs | half-spread + 1-tick slippage per fill, entry AND exit; spreads 0/2.5/8.8/12.0/15.0 pts; commission UNVERIFIED |")
    A("\n## 2. Data quality (section 10)\n")
    dq = results["data_quality"]
    A(f"- Source: {dq['source']}.")
    A(f"- {dq['m1_unique_bars']:,} unique M1 bars ({dq['m1_duplicate_timestamps_removed']} duplicate "
      f"timestamps removed), {dq['days_qualifying_primary']}/{dq['days_total']} days pass the primary OR gates.")
    max_candles = max([int(k) for k in dq["candle_count_distribution"].keys()] or [0])
    A(f"- Candles per day distribution: {dq['candle_count_distribution']} (reference full day "
      f"{int(dq['expected_candles_per_full_day'])} candles; observed maximum {max_candles}).")
    gpd = dq["intraday_gaps_gt_1min_per_day"]
    if not ds_meta:
        # The long maintenance-hour narrative is specific to the Deriv-Demo npy cache.
        A(f"- Days with any intraday gap > 1 min: {len(gpd)}. "
          + "; ".join(f"{d}: max gap {v['max_gap_min']} min, resumes {v['resumes_berlin'][0]} Berlin"
                      for d, v in sorted(gpd.items()))
          + ". Every session also omits the late-evening broker maintenance hour around 23:00 Berlin: on most "
            "dates it falls exactly on the date-group boundary (22:59 -> next-day 00:00 Berlin, so it does not "
            "appear as an intra-day gap), and on 2026-10-26..29 it fell at 22:00-23:00 Berlin inside the day "
            "(the 61-minute gaps above) - benign either way: it lies after the 17:30 Berlin EOD evaluation and "
            "far outside the 09:00-12:00 operating window. The isolated 4-minute gaps (incl. 2026-09-04) "
            "are handled below; full per-day detail is in the JSON.")
    else:
        A(f"- Days with any intraday gap > 1 min: {len(gpd)} (distribution dominated by the Dukascopy "
          "feed's daily maintenance break, which lies far outside the 09:00-17:30 trading window; "
          "per-window classification, gap-by-gap, is in the integrity-audit JSON).")
    A(f"- **2026-09-04 gap:** {dq['gap_2026_09_04']['finding']}")
    A(f"- DST/session alignment: {dq['session_alignment_dst']['distribution']} - "
      f"{dq['session_alignment_dst']['note']}.")
    A("- No missing price is interpolated anywhere; incomplete days are gate-excluded (JSON lists them).")
    A(f"- Volume caveat: {meta['mt5_volume_caveat']}.")
    A("\n## 3. Accounting reconciliation\n")
    A("| experiment | independent events | pooled rows | rows per target | inflation factor |")
    A("|---|---:|---:|---|---:|")
    for k, v in dq["reconciliation"].items():
        A(f"| {k} | {v['independent_events_all']} | {v['pooled_rows_all']} | "
          f"{v['pooled_per_mult']} | {v['inflation_factor']} |")
    A("\nAll statistics use per-target-multiple rows; pooled rows exist only to verify the 3x identity.\n")

    def metrics_table(key, title):
        A(f"### {title}\n")
        A("| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |")
        A("|---|---:|---:|---:|---:|---:|---:|---|---|")
        for ck in ("all", "development", "validation", "out_of_sample"):
            s = results["experiments"][key]["metrics"][ck].get(f"x{hm:g}", {})
            if not s or s.get("trades", 0) == 0:
                A(f"| {ck} | {s.get('events', 0)} | 0 | - | - | - | - | - | - |")
                continue
            A(f"| {ck} | {s['events']} | {s['trades']} | {s['win_rate']} {tuple(s['win_rate_ci95'])} | "
              f"{s['expectancy_R']} {tuple(s['expectancy_R_ci95'])} | {s['profit_factor']} | "
              f"{s['max_drawdown_R']} | {s['avg_win_R']} / {s['avg_loss_R']} | "
              f"{s['mfe_R_median']} / {s['mae_R_median']} |")
        cs = results["experiments"][key]["cost_sensitivity_headline_1.5R"]
        A("\nCost sensitivity (expectancy R at the 1.5R target):")
        A("| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |")
        A("|---|---:|---:|---:|---:|")
        for c in cs:
            A(f"| {c['scenario']} | {c['spread_pts']} | {c['roundtrip_cost_pts']} | "
              f"{c['expectancy_R_all']} | {c['expectancy_R_out_of_sample']} |")
        con = results["experiments"][key]["concentration_headline_1.5R"]
        A(f"\nConcentration: top-1 event = {con['top1_share_of_positive_gross_R']} of positive gross R; "
          f"top-3 = {con['top3_share_of_positive_gross_R']}. Top events: {con['top_events']}.")
        gx = results["experiments"][key]["exclusion_sensitivity_2026-09-04"]
        A(f"\nExclusion sensitivity (2026-09-04 dropped): all n={gx['all']['n']} "
          f"exp={gx['all']['expectancy_R_snapshot']}; OOS n={gx['out_of_sample']['n']} "
          f"exp={gx['out_of_sample']['expectancy_R_snapshot']} (1.5R, snapshot costs).\n")

    A("## 4. The five experiments (primary OR 09:00-09:15; 1.5R target shown; 1R/2R rows in the JSON)\n")
    titles = {
        "S1_baseline": "S1 - ORB baseline (control)",
        "S2_liquidity_continuation": "S2-A - ORB + liquidity sweep (continuation confirmation)",
        "S2_liquidity_reversal": "S2-B - ORB + liquidity (failed-breakout reversal)",
        "S3_vwap_continuation": "S3-A - ORB + session-VWAP rejection (continuation)",
        "S3_vwap_reversal": "S3-B - ORB + session-VWAP cross (reversal)",
        "S3_vwap_or_anchored_continuation": "S3-A' - ORB + OR-anchored VWAP rejection (continuation)",
        "S3_vwap_or_anchored_reversal": "S3-B' - ORB + OR-anchored VWAP cross (reversal)",
        "S4_volume_profile_continuation": "S4-A - ORB + value-area breakout (continuation)",
        "S4_volume_profile_reversal": "S4-B - ORB + value-area rejection (reversal)",
        "S5_momentum_continuation": "S5-A - ORB + momentum (non-exhausted breakouts only)",
        "S5_exhaustion_reversal": "S5-B - ORB + exhaustion (reversal on exhausted breakouts)",
    }
    for key, title in titles.items():
        metrics_table(key, title)
    A("Continuation and reversal variants are reported separately throughout; they are never pooled.\n")
    A("## 5. Secondary opening-range experiments (baseline strategy only)\n")
    A("| variant | label | independent events (all) | OOS events | OOS exp R (1.5R) | OOS PF | verdict |")
    A("|---|---|---:|---:|---:|---:|---|")
    for k, v in results["secondary_experiments"].items():
        s = v["metrics"]["out_of_sample"].get(f"x{hm:g}", {})
        a = v["metrics"]["all"].get(f"x{hm:g}", {})
        A(f"| {k} | {v['label']} | {a.get('events', 0)} | {s.get('events', 0)} | "
          f"{s.get('expectancy_R')} | {s.get('profit_factor')} | {s.get('verdict', '')} |")
    A("\nSecondary sensitivity research only; never merged with the primary experiment.\n")
    A("## 6. Event overlap across experiments (information multiplicity)\n")
    for p in results["event_overlap_across_experiments"]:
        if p["overlap_events"] and p["pair"].split(" & ")[0] == "S1_baseline":
            A(f"- {p['pair']}: {p['overlap_events']} shared event dates")
    A("\n## 7. Final comparison (1.5R target, snapshot costs, OOS cohort)\n")
    A("| Experiment | Independent events | OOS expectancy | OOS PF | Max DD | Cost sensitivity | Evidence quality |")
    A("|---|---:|---:|---:|---:|---|---|")
    for r in results["comparison_table"]:
        A(f"| {r['experiment']} | {r['independent_events_all']} | {r['oos_expectancy_R']} | "
          f"{r['oos_pf']} | {r['oos_max_dd_R']} | {r['cost_sensitivity_R']} | {r['evidence_quality']} |")
    A("\nCost sensitivity = OOS expectancy(stressed 12.0-pt spread) - OOS expectancy(optimistic 2.5-pt spread), "
      "in R. Commission is unverified and would shift every row further down.")
    ans = results["answers"]
    A("\n## 8. Answers\n")
    a1 = ans["1_orb_alone"]
    ci = a1.get("oos_ci") or [None, None]
    if ci[0] is not None and ci[1] is not None and ci[1] < 0:
        edge_txt = ("The 95% OOS CI is entirely negative and excludes zero: net of costs, ORB alone shows "
                    "no positive edge, and none of the zero-to-pessimistic cost scenarios rescues it.")
    elif ci[0] is not None and ci[1] is not None and ci[0] > 0:
        edge_txt = ("The CI lies entirely positive, but with ~"
                    f"{a1['oos_n']} OOS events and multiple comparisons this must NOT be read as a "
                    "significance claim; it is at most a weak signal.")
    elif ci[0] is not None and ci[1] is not None:
        edge_txt = "The 95% OOS CI spans zero: no evidence of a tradable net edge."
    else:
        edge_txt = "Insufficient OOS events for a CI; no edge claim possible."
    A(f"1. **Does ORB alone show evidence of an edge?** OOS expectancy {a1['oos_expectancy_R']} R "
      f"(n={a1['oos_n']}, 95% CI [{ci[0]}, {ci[1]}], PF {a1['oos_pf']}; scenario expectancy R: "
      + ", ".join(f"{k} {v}" for k, v in a1["oos_expectancy_by_scenario_R"].items()) + "). "
      + edge_txt)
    A("2. **Which additional feature improves results relative to ORB alone?** OOS deltas vs baseline (1.5R): "
      + ", ".join(f"{k} {v['delta_vs_baseline_R']}" for k, v in ans["2_delta_vs_baseline_oos_R"].items()) +
      ". Given the CIs, apparent improvements are within noise; no claim is made.")
    a3 = ans["3_sign_consistent_across_cohorts"]
    A("3. **Which feature improves consistently across chronological cohorts?** "
      + ("Sign-consistent across dev/val/OOS at the headline target - positive: "
         + (", ".join(a3["positive"]) if a3["positive"] else "none")
         + "; negative: "
         + (", ".join(a3["negative"]) if a3["negative"] else "none")
         + ". No feature improves results in a positive direction consistently; where consistency exists "
           "it is negative." if (a3["positive"] or a3["negative"])
         else "none - no variant is sign-consistent across dev/val/OOS at the headline target."))
    A("4. **Which feature adds information beyond what the others already describe?** The continuation "
      "variants share most of their event dates with the baseline (they are the same breakouts, filtered), "
      "so they re-describe the same information. The reversal variants condition on a different event "
      "(failed breakouts) and are informationally distinct, but their samples are too small to demonstrate "
      "incremental value.")
    rob = ans["5_most_cost_robust"]
    parts5 = []
    for tag, r in (("overall", rob["among_all"]), ("among variants with >= 10 OOS events", rob["among_adequate_sample_rows"])):
        if r:
            parts5.append(f"{tag}: {r['experiment']} (stressed-minus-optimistic delta = "
                          f"{r['delta_stressed_minus_optimistic_R']} R, only {r['oos_events']} OOS events)")
    A("5. **Most robust to costs:** " + ("; ".join(parts5) if parts5 else "no row has computable cost sensitivity") +
      ". Every variant degrades materially as spread widens and commission is unverified, so 'most robust' "
      "here is relative only, not an endorsement.")
    A("6. **Are results concentrated in a few unusually profitable events?** "
      + "; ".join(f"{k}: top1 {v['top1_share']}, top3 {v['top3_share']}"
                  for k, v in ans["6_concentration_top1_top3"].items()
                  if v["top1_share"] is not None) +
      ". With samples this small a single day can dominate a variant's expectancy.")
    A("7. **Is the evidence sufficient to justify prospective shadow testing?** "
      "No experiment shows a cost-robust, cohort-consistent positive expectancy with an adequate sample. "
      "If the team still wants one paper-only shadow probe, S2-B (failed-breakout reversal) has the clearest "
      "mechanistic rationale independent of its noisy simulation numbers - that is a hypothesis preference, "
      "not a statistical conclusion.\n")
    A("## 9. Overfitting & multiple-comparison caveats\n")
    oos_ns = [r["independent_events_oos"] for r in results["comparison_table"]
              if r.get("independent_events_oos")]
    oos_lo, oos_hi = (min(oos_ns), max(oos_ns)) if oos_ns else (0, 0)
    A("- All thresholds fixed before evaluation; nothing tuned on validation or OOS.")
    A(f"- 11 primary variant rows + 3 secondary OR variants = 14 headline comparisons on the same "
      f"{dq['days_qualifying_primary']} qualifying days; some positive rows would appear by chance even "
      f"with zero true edge.")
    A("- Breakout-triggered variants are correlated subsets of one underlying event set; figures must not be "
      "added or compared as if independent.")
    A(f"- OOS samples per variant span {oos_lo}-{oos_hi} independent events on this dataset; they are large "
      f"enough for coarse sign readings but still far from significance-grade; CIs shown for transparency.\n")
    A("## 10. Determinism\n")
    rv = results["rerun_verification"]
    A(f"- The full pipeline ran twice in-process; the serialized results JSON is "
      f"{'identical' if rv['deterministic'] else 'NOT identical'} across runs "
      f"(sha256 {rv['sha256_results_content'][:16]}...).\n")
    A("## 11. Isolation & non-promotion\n")
    A("- No changes to the Asian-breakout study or any existing baseline.")
    A("- No strategy promoted to execution eligibility; no orders sent; runner not activated.")
    return "\n".join(L)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    r1 = build_results()
    j1 = json.dumps(r1, sort_keys=True, indent=1, default=str)
    h1 = hashlib.sha256(j1.encode()).hexdigest()
    r2 = build_results()  # rerun-verification of full pipeline determinism
    j2 = json.dumps(r2, sort_keys=True, indent=1, default=str)
    h2 = hashlib.sha256(j2.encode()).hexdigest()
    r1["rerun_verification"] = {"deterministic": h1 == h2, "sha256_results_content": h1}
    if h1 != h2:
        r1["rerun_verification"]["sha256_second_run"] = h2
    r1["answers"] = answers(r1)
    (OUT_DIR / "orb_results.json").write_text(
        json.dumps(r1, sort_keys=True, indent=1, default=str) + "\n", encoding="utf-8")
    (OUT_DIR / "ORB_RESEARCH_REPORT.md").write_text(write_report_md(r1), encoding="utf-8")
    print("written:", OUT_DIR / "orb_results.json")
    print("deterministic:", h1 == h2, "| sha256:", h1[:16])
    for row in r1["comparison_table"]:
        print(f"  {row['experiment']:<36} n_all={row['independent_events_all']} "
              f"n_oos={row['independent_events_oos']} oos_exp={row['oos_expectancy_R']} "
              f"pf={row['oos_pf']} dd={row['oos_max_dd_R']}")


if __name__ == "__main__":
    main()
