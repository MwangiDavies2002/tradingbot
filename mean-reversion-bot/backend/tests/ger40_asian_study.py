"""GER40 Asian Session Range Breakout — historical research engine.

Research-only: fetches candles read-only, no orders, no runner activation,
no strategy-threshold changes. Candidate eligibility stays blocked by the
existing cost-verification gates.

Stages (CLI argument):
  fetch      read-only MT5 candle download + local cache
  calibrate  data-driven broker-server-offset and session validation
  events     Asian-range construction, breakout detection, deterministic
             outcome classification (A retest-continuation / B reversal /
             C no-retest continuation / D inconclusive)
  simulate   strategies A (retest entry) and B (failure reversal) with
             costs, 1R/1.5R/2R targets, chronological dev/val/oos splits
  report     assemble the dashboard JSON (imported later by AnalysisJobs)

Pre-declared defaults (fixed BEFORE looking at outcomes — anti-overfit):
  asian_window      00:00-08:00 Europe/Berlin (documented adjustment if the
                    broker market is closed for part of it)
  observation       09:00-12:00 Berlin breakout window
  horizon           until 17:30 Berlin
  breakout buffer   2 ticks (sensitivity 0 / 2 / 5)
  retest tolerance  0.25 x M5-ATR(14) (sensitivity 0.1 / 0.25 / 0.5)
  continuation tgt  1.0 x M5-ATR beyond the broken boundary
  invalidation      M1 close back inside the Asian range core
  reversal target   the opposite Asian-range boundary
  one event per day (the first valid M1 close outside the range)
Sensitivity grids are evaluated on the DEVELOPMENT sample only; validation
and OOS samples are scored once with the pre-declared defaults. No parameter
is ever selected by highest profit factor.
"""
import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ["SECRET_KEY"] = os.environ.get("SECRET_KEY", "test")
os.environ["ENVIRONMENT"] = os.environ.get("ENVIRONMENT", "development")
os.environ["DEBUG"] = "false"

OUT_DIR = BACKEND_ROOT / "data" / "bench" / "ger40_asian"
CACHE = OUT_DIR / "cache"
SYMBOL = "Germany 40"          # exact MT5 symbol, verified below, never assumed
TZ = ZoneInfo("Europe/Berlin")

PARAMS = {
    "asian_start": 0, "asian_end": 8 * 60,          # minutes of Berlin day
    "obs_start": 9 * 60, "obs_end": 12 * 60,
    "horizon_end": 17 * 60 + 30,
    "buffer_ticks": 2, "retr_tol_atr": 0.25, "cont_target_atr": 1.0,
    "atr_period": 14,
    "min_range_candles": 300, "max_range_gap_min": 15,  # completeness gates
    "costs": {"spread_points": None, "slippage_ticks": 1, "commission": None},
}

WEEKDAY = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


# ── stage: fetch ──────────────────────────────────────────────────────────────
def hours_since(path: Path) -> float:
    if not path.exists():
        return 1e9
    return (time.time() - path.stat().st_mtime) / 3600.0


# P5 addendum (150k ladder): single requests of >90k bars are terminal-capped
# ("Terminal: Invalid params"), but the broker may STORE more than one request
# can return. FALLBACK_LADDER is tried head-first; PAGED_TFS are additionally
# walked backward page-by-page to capture the full stored depth (saved as
# {tf}_full.npy). The committed engine keeps reading {tf}.npy, so the saved
# window — and every committed result — stays bit-reproducible.
FALLBACK_LADDER = [150000, 100000, 90000, 80000, 70000, 60000, 50000, 40000]
PAGED_TFS = ("M1",)
PAGE_SIZE = 90000
PAGE_MAX_TOTAL = 500000          # hard backstop for the paging walk


def merge_rate_pages(pages):
    """Merge overlapping/nearby copy_rates batches into one sorted, deduplicated
    array keyed by bar-open time. Pure and deterministic."""
    if not pages:
        return None
    allr = np.concatenate([np.asarray(p) for p in pages])
    allr = allr[np.argsort(allr["time"], kind="stable")]
    keep = np.empty(len(allr), dtype=bool)
    keep[0] = True
    keep[1:] = allr["time"][1:] != allr["time"][:-1]
    return allr[keep]


def fetch(refresh=False):
    """Skip the MT5 download entirely when all caches are < 24h old.
    Pass --refresh to force a re-download (MT5 flaky: initialize/symbol_select
    retry loops + ladder, budget 15 min)."""
    import MetaTrader5 as mt5
    CACHE.mkdir(parents=True, exist_ok=True)
    labels = ["M1", "M5", "H1"]
    fresh = all((CACHE / f"{l}.npy").exists() and hours_since(CACHE / f"{l}.npy") < 24
                for l in labels)
    if fresh and not refresh:
        print("fetch: cached bars are fresh (<24h), skipping MT5 download "
              "(use --refresh to force)")
        return
    tf_map = {"M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5, "H1": mt5.TIMEFRAME_H1}
    deadline = time.time() + 15 * 60
    server = None
    depth_meta = {}
    for attempt in range(10):
        if mt5.initialize():
            break
        time.sleep(3)
    try:
        for attempt in range(6):
            if mt5.symbol_select(SYMBOL, True):
                break
            time.sleep(3)
        else:
            raise SystemExit(f"cannot select {SYMBOL}")
        names = sorted({s.name for s in (mt5.symbols_get(group="*Germany*") or [])})
        print("exact broker symbol(s):", names)
        assert SYMBOL in names, f"{SYMBOL} not exposed verbatim by this broker"
        account = mt5.account_info()
        server = account.server
        for label, tf in tf_map.items():
            out = CACHE / f"{label}.npy"
            best = None
            ladder = FALLBACK_LADDER  # head 150000: picks up any broker-side depth growth
            for count in ladder:
                if time.time() > deadline:
                    break
                r = mt5.copy_rates_from_pos(SYMBOL, tf, 0, count)
                if r is not None and len(r):
                    best = r
                    break
                time.sleep(3)
            if best is None:
                raise SystemExit(f"{label} download failed")
            np.save(out, best)
            print(f"{label}: saved {len(best)} bars "
                  f"({datetime.fromtimestamp(best['time'][0], timezone.utc):%Y-%m-%d %H:%M} .. "
                  f"{datetime.fromtimestamp(best['time'][-1], timezone.utc):%Y-%m-%d %H:%M} label-UTC)")
            if label in PAGED_TFS:
                # walk backward page-by-page for the full stored depth
                pages, sp, page_errs = [best], len(best), []
                while sp < PAGE_MAX_TOTAL:
                    r = mt5.copy_rates_from_pos(SYMBOL, tf, sp, PAGE_SIZE)
                    if r is None or len(r) == 0:
                        if r is None:
                            page_errs.append({"start_pos": sp, "error": str(mt5.last_error())})
                        break
                    pages.append(r)
                    sp += len(r)
                    if len(r) < PAGE_SIZE:
                        break
                    time.sleep(1)
                full = merge_rate_pages(pages)
                depth_meta[label] = {
                    "ladder_result_bars": int(len(best)),
                    "paged_unique_bars": int(len(full)),
                    "paged_first_utc": datetime.fromtimestamp(
                        full["time"][0], timezone.utc).isoformat() if len(full) else None,
                    "paged_last_utc": datetime.fromtimestamp(
                        full["time"][-1], timezone.utc).isoformat() if len(full) else None,
                    "extras_bars_vs_ladder": int(len(full) - len(best)),
                    "terminal_page_errors": page_errs,
                }
                if len(full) > len(best):
                    np.save(CACHE / f"{label}_full.npy", full)
                    print(f"{label}_full (paged): saved {len(full)} bars "
                          f"({datetime.fromtimestamp(full['time'][0], timezone.utc):%Y-%m-%d %H:%M} .. "
                          f"{datetime.fromtimestamp(full['time'][-1], timezone.utc):%Y-%m-%d %H:%M} label-UTC)")
                else:
                    print(f"{label}_full (paged): no deeper bars than the ladder result")
    finally:
        time.sleep(1)
        mt5.shutdown()
    (CACHE / "meta.json").write_text(json.dumps({
        "symbol_names": [SYMBOL], "server": server,
        "depth_extension": {"ladder_head": FALLBACK_LADDER[0], "paged_timeframes": list(PAGED_TFS),
                            "per_timeframe": depth_meta},
        "fetched_at": datetime.now(timezone.utc).isoformat()}))


# ── stage: calibrate ─────────────────────────────────────────────────────────
def load(label) -> pd.DataFrame:
    r = np.load(CACHE / f"{label}.npy")
    df = pd.DataFrame(r)
    df["ts"] = pd.to_datetime(df["time"], unit="s", utc=True)  # label-UTC
    df = df.drop_duplicates(subset="time").sort_values("time").reset_index(drop=True)
    return df


def calibrate():
    m1 = load("M1")
    # hourly activity profile of label-UTC time → locate the cash-open burst
    m1["hour"] = m1["ts"].dt.hour
    prof = m1.groupby("hour").agg(candles=("time", "count"),
                                  median_range=("high", lambda s: float(np.median(m1.loc[s.index, "high"] - m1.loc[s.index, "low"]))))
    prof["median_range"] = m1.assign(rng=m1["high"] - m1["low"]).groupby("hour")["rng"].median()
    print(prof.to_string())
    # Score candidate server offsets: the German cash open (09:00 Berlin) must
    # land on the burst hour. Tie-break prefers offset 0 (simplest/UTC), then
    # the smallest absolute offset.
    best_offset, best_score = None, -1.0
    for o in (-2, -1, 0, 1, 2):
        hour = (8 + o) % 24
        score = float(prof.loc[hour, "median_range"]) if hour in prof.index else 0.0
        if score > best_score + 1e-9 or (abs(score - best_score) <= 1e-9 and abs(o) < abs(best_offset)):
            best_offset, best_score = o, score
    est_offset_h = best_offset
    burst = 8 + est_offset_h
    print(f"cash-open burst anchored at label-UTC {burst}:00 "
          f"-> estimated server offset {est_offset_h:+d}h vs UTC")
    open_hour_est = prof[prof["candles"] > 0].index.min()
    # offset as label-UTC minus true UTC
    meta = {"estimated_server_offset_hours_vs_utc": est_offset_h,
            "burst_hour_label_utc": int(burst),
            "earliest_active_hour_label_utc": int(open_hour_est),
            "method": "median M1 minute range by label-UTC hour; German cash open 09:00 "
                      "Europe/Berlin is the anchor; remaining uncertainty ±30-60 min",
            "note": "Deriv historical convention check only; holiday calendar remains unverified"}
    (CACHE / "calibration.json").write_text(json.dumps(meta, indent=2))
    return meta


def berlin(m1: pd.DataFrame, offset_h: int) -> pd.Series:
    """True-UTC timestamp derived from label-UTC minus server offset, then Berlin wall time."""
    true_utc = m1["ts"] - pd.Timedelta(hours=offset_h)
    return true_utc.dt.tz_convert(TZ)


def build_days(offset_h):
    m1 = load("M1")
    m5 = load("M5")
    h1 = load("H1")
    m1["bt"] = berlin(m1, offset_h)
    m5["bt"] = berlin(m5, offset_h)
    h1["bt"] = berlin(h1, offset_h)
    m5["atr"] = true_range(m5).rolling(PARAMS["atr_period"]).mean()
    m1["date"] = m1["bt"].dt.date
    h1["trend"] = np.sign(h1["close"] - h1["open"])
    days = []
    for day, g in m1.groupby("date"):
        g = g.copy().sort_values("bt").reset_index(drop=True)
        # one-time numpy precompute per day (reused by every stage / variant)
        g.attrs["np"] = {
            "mod": minute_of_day(g["bt"]).to_numpy(),
            "bt": g["bt"].to_numpy(),           # object array of pd.Timestamp
            "o": g["open"].to_numpy(float), "h": g["high"].to_numpy(float),
            "l": g["low"].to_numpy(float), "c": g["close"].to_numpy(float),
            "v": g["tick_volume"].to_numpy(float),
        }
        days.append(g)
    return m1, m5, h1, days


def true_range(df):
    prev = df["close"].shift(1)
    return pd.concat([df["high"] - df["low"], (df["high"] - prev).abs(),
                      (df["low"] - prev).abs()], axis=1).max(axis=1)


def minute_of_day(bt_series):
    return bt_series.dt.hour * 60 + bt_series.dt.minute


# ── stage: events ─────────────────────────────────────────────────────────────
def atr_at(m5, ts):
    idx = m5["bt"].searchsorted(ts, side="right") - 1
    if idx < 0:
        return None
    a = m5["atr"].iloc[idx]
    return float(a) if np.isfinite(a) else None


def h1_trend_at(h1, ts):
    idx = h1["bt"].searchsorted(ts, side="right") - 1
    if idx < 0:
        return 0
    return int(h1["trend"].iloc[idx])


def day_arrays(g):
    """Per-day numpy arrays (cached on the frame by build_days)."""
    arrs = g.attrs.get("np")
    if arrs is None:
        arrs = {"mod": minute_of_day(g["bt"]).to_numpy(), "bt": g["bt"].to_numpy(),
                "o": g["open"].to_numpy(float), "h": g["high"].to_numpy(float),
                "l": g["low"].to_numpy(float), "c": g["close"].to_numpy(float),
                "v": g["tick_volume"].to_numpy(float)}
        g.attrs["np"] = arrs
    return arrs


def detect_events(days, m5, h1, offset_h, buffer_ticks=None, retr_tol_atr=None,
                  asian_window=None, obs_window=None):
    p = PARAMS
    buffer_ticks = p["buffer_ticks"] if buffer_ticks is None else buffer_ticks
    retr_tol_atr = p["retr_tol_atr"] if retr_tol_atr is None else retr_tol_atr
    a_start, a_end = (p["asian_start"], p["asian_end"]) if asian_window is None else asian_window
    o_start, o_end = (p["obs_start"], p["obs_end"]) if obs_window is None else obs_window
    min_h = datetime.now().astimezone(TZ).utcoffset()  # keep TZ referenced
    events = []
    skipped = []
    for g in days:
        arrs = day_arrays(g)
        mod, bt = arrs["mod"], arrs["bt"]
        h_arr, l_arr, c_arr = arrs["h"], arrs["l"], arrs["c"]
        a_mask = (mod >= a_start) & (mod < a_end)
        a_n = int(a_mask.sum())
        if a_n < p["min_range_candles"]:
            skipped.append({"date": str(g["date"].iloc[0]), "reason":
                            f"asian window has {a_n} candles < {p['min_range_candles']}"})
            continue
        a_bt64 = np.array([t.value for t in bt[a_mask]], dtype="int64")
        gaps = np.diff(a_bt64 // 10**9) / 60
        if len(gaps) and gaps.max() > p["max_range_gap_min"]:
            skipped.append({"date": str(g["date"].iloc[0]),
                            "reason": f"gap of {gaps.max():.0f} min inside asian window"})
            continue
        hi = float(h_arr[a_mask].max())
        lo = float(l_arr[a_mask].min())
        mid = (hi + lo) / 2
        width = hi - lo
        atr = atr_at(m5, bt[np.flatnonzero(a_mask)[-1]])
        if not atr or atr <= 0:
            skipped.append({"date": str(g["date"].iloc[0]), "reason": "no M5 ATR yet"})
            continue
        point = 0.01  # verified live from MT5 symbol_info: point = trade_tick_size = 0.01
        obs_idx = np.flatnonzero((mod >= o_start) & (mod < o_end))
        hit = np.flatnonzero((c_arr[obs_idx] > hi + buffer_ticks * point) |
                             (c_arr[obs_idx] < lo - buffer_ticks * point))
        brk_i = int(obs_idx[hit[0]]) if len(hit) else None
        events.append(_event_row(arrs, g, brk_i, hi, lo, mid, width, atr, a_n,
                                 buffer_ticks, retr_tol_atr, h1, point))
    events = [e for e in events if e]
    return events, skipped


def day_restricted_stats(full_events, date_set, label):
    return event_stats([e for e in full_events if e["date"] in date_set], label)


def _event_row(arrs, g, brk_i, hi, lo, mid, width, atr, a_n, buffer_ticks, retr_tol_atr,
               h1, point):
    mod, bt = arrs["mod"], arrs["bt"]
    h_arr, l_arr, c_arr, o_arr, v_arr = arrs["h"], arrs["l"], arrs["c"], arrs["o"], arrs["v"]
    p = PARAMS
    base = {"date": str(g["date"].iloc[0]), "asian_high": hi, "asian_low": lo,
            "asian_mid": mid, "range_width": width, "range_width_atr": width / atr,
            "asian_candles": int(a_n),
            "weekday": WEEKDAY[pd.Timestamp(g["date"].iloc[0]).weekday()], "atr_m5": atr}
    if brk_i is None:
        base.update(outcome="no_breakout", explanation="no M1 close beyond the buffered range "
                    "during the observation window", sample=True)
        return base
    c = float(c_arr[brk_i])
    direction = 1 if c > hi + buffer_ticks * point else -1
    boundary = (hi + buffer_ticks * point) if direction == 1 else (lo - buffer_ticks * point)
    body = abs(c - float(o_arr[brk_i]))
    candle_range = float(h_arr[brk_i] - l_arr[brk_i])
    tol = retr_tol_atr * atr
    target = boundary + direction * p["cont_target_atr"] * atr
    invalid = hi if direction == 1 else lo  # close back inside the range core
    rev_target = lo if direction == 1 else hi  # opposite boundary
    if brk_i > 0:
        ph_, pl_ = h_arr[:brk_i], l_arr[:brk_i]
        prior_tests = int((((ph_ >= hi - tol) & (pl_ <= hi + tol)) |
                           ((ph_ >= lo - tol) & (pl_ <= lo + tol))).sum())
    else:
        prior_tests = 0
    vmed = float(np.median(v_arr[max(0, brk_i - 20):brk_i])) if brk_i > 0 else None
    vol_exp = bool(v_arr[brk_i] > 1.5 * vmed) if vmed else None
    base.update({
        "breakout_direction": "long" if direction == 1 else "short",
        "breakout_ts_label_utc": str(g["ts"].iloc[brk_i]),
        "breakout_ts_berlin": str(bt[brk_i]),
        "breakout_price": round(c, 2), "boundary": round(boundary, 1),
        "distance_beyond_range": round(abs(c - (hi if direction == 1 else lo)), 2),
        "dist_beyond_atr": round(abs(c - (hi if direction == 1 else lo)) / atr, 3),
        "body_pts": round(body, 2), "candle_range_pts": round(candle_range, 2),
        "body_ratio": round(body / candle_range, 3) if candle_range else None,
        "body_atr": round(body / atr, 3),
        "dist_mid_pts": round(abs(c - mid), 1),
        "volume_expansion": vol_exp,
        "h1_trend": h1_trend_at(h1, bt[brk_i]),
        "with_h1_trend": bool(direction == h1_trend_at(h1, bt[brk_i])),
        "prior_boundary_tests": prior_tests,
        "target": round(target, 1), "invalidation_close": invalid,
        "reversal_target": round(rev_target, 1), "retest_tol_pts": round(tol, 2),
    })
    # walk forward from the breakout candle to the horizon
    j = brk_i + 1
    retest_j, failed_j, resolved = None, None, None
    mfe, mae = c, c
    while j < len(mod) and mod[j] < p["horizon_end"]:
        h2, l2, c2 = h_arr[j], l_arr[j], c_arr[j]
        mfe = max(mfe, h2) if direction == 1 else min(mfe, l2)
        mae = min(mae, l2) if direction == 1 else max(mae, h2)
        if retest_j is None:
            in_zone = (l2 <= boundary + tol) if direction == 1 else (h2 >= boundary - tol)
            if in_zone:
                retest_j = j
        closed_inside = (c2 < invalid) if direction == 1 else (c2 > invalid)
        if failed_j is None and closed_inside:
            failed_j = j
        hit_target = (h2 >= target) if direction == 1 else (l2 <= target)
        hit_reversal = (l2 <= rev_target) if direction == 1 else (h2 >= rev_target)
        if failed_j is None:
            if hit_target and retest_j is not None:
                resolved = ("A_retest_continuation", j)
                break
            if hit_target and retest_j is None:
                resolved = ("C_no_retest_continuation", j)
                break
        else:
            if hit_reversal:
                resolved = ("B_reversal", j)
                break
            if hit_target and retest_j is not None and retest_j < failed_j:
                pass  # retest then failure then target -> ambiguous, keep walking; D at horizon
        j += 1
    if resolved is None:
        o_j = j - 1 if j > 0 else brk_i
        if failed_j is not None:
            resolved = ("D_inconclusive", o_j)
            base["explanation"] = "failed breakout observed but reversal target not reached within horizon"
        elif retest_j is not None:
            resolved = ("D_inconclusive", o_j)
            base["explanation"] = "retest observed but neither target nor invalidation resolved within horizon"
        else:
            resolved = ("D_inconclusive", o_j)
            base["explanation"] = "neither retest, failure, nor target within horizon"
    outcome, o_j = resolved
    # Ambiguity guard: retest AND failure both seen -> if failure precedes the retest the
    # continuation reading is ambiguous; unresolved paths end as D at the horizon.
    if outcome == "A_retest_continuation" and failed_j is not None and retest_j > failed_j:
        outcome, o_j = "D_inconclusive", o_j
        base["explanation"] = "retest and failure order ambiguous"
    # §5: every classification carries a timestamped explanation + decisive measurements
    if "explanation" not in base:
        if outcome == "A_retest_continuation":
            base["explanation"] = (
                f"M1 close beyond buffered boundary at {bt[brk_i]}; boundary touched within "
                f"retest tolerance {round(tol, 2)} pts at {bt[retest_j]} with no M1 close back "
                f"inside the range core ({invalid}); continuation target {round(target, 1)} "
                f"reached at {bt[o_j]} (resolution {round((bt[o_j] - bt[brk_i]).total_seconds() / 60, 1)} min)")
        elif outcome == "B_reversal":
            base["explanation"] = (
                f"M1 close beyond buffered boundary at {bt[brk_i]}; breakout failed when an M1 "
                f"candle closed back inside the range at {bt[failed_j]}; opposite boundary "
                f"{round(rev_target, 1)} reached at {bt[o_j]} before the continuation target")
        elif outcome == "C_no_retest_continuation":
            base["explanation"] = (
                f"M1 close beyond buffered boundary at {bt[brk_i]}; continuation target "
                f"{round(target, 1)} reached at {bt[o_j]} before any touch of the retest zone "
                f"(tolerance {round(tol, 2)} pts) — no retest occurred; classified separately, not a reversal")
    mfe_pts = (mfe - boundary) if direction == 1 else (boundary - mfe)
    mae_pts = (mae - boundary) if direction == 1 else (boundary - mae)
    base.update({
        "outcome": outcome,
        "outcome_ts": str(bt[o_j]),
        "retest_ts": str(bt[retest_j]) if retest_j is not None else None,
        "failed_ts": str(bt[failed_j]) if failed_j is not None else None,
        "retest_minutes": None if retest_j is None else round(
            (bt[retest_j] - bt[brk_i]).total_seconds() / 60, 1),
        "resolution_minutes": round((bt[o_j] - bt[brk_i]).total_seconds() / 60, 1),
        "mfe_pts": round(float(mfe_pts), 1), "mae_pts": round(float(mae_pts), 1),
        "mfe_atr": round(float(mfe_pts) / atr, 2), "mae_atr": round(float(mae_pts) / atr, 2),
    })
    return base


def wilson(k, n, z=1.96):
    if n == 0:
        return (None, None, None)
    ph = k / n
    d = 1 + z * z / n
    ctr = (ph + z * z / (2 * n)) / d
    half = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / d
    return ph, max(0, ctr - half), min(1, ctr + half)


def event_stats(events, label):
    from collections import Counter
    brk = [e for e in events if e.get("outcome", "").startswith(("A_", "B_", "C_", "D_"))]
    n = len(brk)
    cnt = Counter(e["outcome"] for e in brk)
    row = {"sample": label, "events": n,
           "counts": dict(cnt)}
    for key, out in (("continuation_retest", "A_retest_continuation"),
                     ("reversal", "B_reversal"),
                     ("no_retest", "C_no_retest_continuation"),
                     ("inconclusive", "D_inconclusive")):
        ph, lo, hi = wilson(cnt.get(out, 0), n)
        row[key] = {"pct": None if ph is None else round(ph * 100, 1),
                    "ci95": None if ph is None else [round(lo * 100, 1), round(hi * 100, 1)],
                    "k": cnt.get(out, 0), "n": n}
    return row


def conditional(events, feature, groups):
    res = []
    from collections import Counter
    brk = [e for e in events if e.get("outcome", "").startswith(("A_", "B_", "C_", "D_"))]
    for name, pred in groups:
        sub = [e for e in brk if pred(e)]
        c = Counter(e["outcome"] for e in sub)
        n = len(sub)
        if n < 5:
            res.append({"feature": feature, "group": name, "n": n, "note": "insufficient sample"})
            continue
        ph, lo, hi = wilson(c.get("A_retest_continuation", 0), n)
        phb, lob, hib = wilson(c.get("B_reversal", 0), n)
        res.append({"feature": feature, "group": name, "n": n,
                    "continuation_pct": round(ph * 100, 1),
                    "continuation_ci": [round(lo * 100, 1), round(hi * 100, 1)],
                    "reversal_pct": round(phb * 100, 1),
                    "reversal_ci": [round(lob * 100, 1), round(hib * 100, 1)]})
    return res


# ── stage: simulate ───────────────────────────────────────────────────────────
def simulate(days, m5, spread_price, slippage_price, point, buffer_ticks=None,
             retr_tol_atr=None, obs_window=None, rules=None, feat=None):
    """Two separate strategies, one trade per day max, entry at next-bar open.
    Costs: half-spread + slippage in PRICE units per fill (entry + exit).
    rules (entry-rule variants, all documentable and structural):
      h1_filter: require breakout WITH H1 trend
      vol_filter: require no volume expansion day
      width_atr_max: require asian range width/ATR <= this
      stop_mode: 'boundary' (A: 2*point inside boundary) | 'structural'
                 (A: beyond retest-zone swing extreme; B: beyond the Asian range far side)
      direction: 'both' | 'long' | 'short'
      mults: tp multiples tested
    Returns trades per strategy; R units where 1R = stop distance in price units."""
    p = PARAMS
    rules = rules or {}
    dir_rule = rules.get("direction", "both")
    mults = rules.get("mults", (1.0, 1.5, 2.0))
    stop_mode = rules.get("stop_mode", "boundary")
    buffer_ticks = p["buffer_ticks"] if buffer_ticks is None else buffer_ticks
    retr_tol_atr = p["retr_tol_atr"] if retr_tol_atr is None else retr_tol_atr
    o_start, o_end = (p["obs_start"], p["obs_end"]) if obs_window is None else obs_window
    trades = {"A_retest": [], "B_reversal": []}
    for g in days:
        arrs = day_arrays(g)
        mod, bt = arrs["mod"], arrs["bt"]
        h_arr, l_arr, c_arr, o_arr = arrs["h"], arrs["l"], arrs["c"], arrs["o"]
        date_key = str(g["date"].iloc[0])
        f = (feat or {}).get(date_key, {})
        if rules.get("h1_filter") and f.get("h1_trend") in (None, 0):
            continue
        if rules.get("vol_filter") and f.get("volume_expansion") is not False:
            continue
        if "width_atr_max" in rules:
            wa = f.get("range_width_atr")
            if wa is None or wa > rules["width_atr_max"]:
                continue
        a_mask = (mod >= p["asian_start"]) & (mod < p["asian_end"])
        if a_mask.sum() < p["min_range_candles"]:
            continue
        hi = float(h_arr[a_mask].max())
        lo = float(l_arr[a_mask].min())
        atr = atr_at(m5, bt[np.flatnonzero(a_mask)[-1]])
        if not atr or atr <= 0:
            continue
        obs_idx = np.flatnonzero((mod >= o_start) & (mod < o_end))
        hit = np.flatnonzero((c_arr[obs_idx] > hi + buffer_ticks * point) |
                             (c_arr[obs_idx] < lo - buffer_ticks * point))
        if not len(hit):
            continue
        ps = int(obs_idx[hit[0]])
        # horizon-truncated path as positional indices (last candle with mod < horizon_end)
        past = np.flatnonzero(mod[ps:] >= p["horizon_end"])
        ps_end = ps + int(past[0]) - 1 if len(past) else len(mod) - 1
        if ps_end >= len(mod): ps_end = len(mod) - 1
        direction = 1 if c_arr[ps] > hi + buffer_ticks * point else -1
        if dir_rule == "long" and direction != 1:
            continue
        if dir_rule == "short" and direction != -1:
            continue
        boundary = (hi + buffer_ticks * point) if direction == 1 else (lo - buffer_ticks * point)
        retest_seen = False
        path_low, path_high = float("inf"), float("-inf")
        for k in range(ps + 1, ps_end + 1):
            path_low = min(path_low, l_arr[k]); path_high = max(path_high, h_arr[k])
            if not retest_seen:
                in_zone = (l_arr[k] <= boundary + retr_tol_atr * atr) if direction == 1 \
                    else (h_arr[k] >= boundary - retr_tol_atr * atr)
                closed_inside = (c_arr[k] < hi) if direction == 1 else (c_arr[k] > lo)
                if closed_inside:
                    break
                if in_zone and k + 1 <= ps_end:
                    renewed = (c_arr[k + 1] > boundary) if direction == 1 else (c_arr[k + 1] < boundary)
                    if renewed and k + 2 <= ps_end:
                        if stop_mode == "structural":
                            stop = path_low - 2 * point if direction == 1 else path_high + 2 * point
                        else:
                            stop = boundary - direction * 2 * point
                        entry = float(o_arr[k + 2])
                        stop_dist = abs(entry - stop)
                        if stop_dist <= 0:
                            break
                        for mult in mults:
                            tp = entry + direction * mult * stop_dist
                            trades["A_retest"].append(_run_trade(
                                h_arr, l_arr, c_arr, bt, k + 2, ps_end, entry, tp, direction,
                                stop, stop_dist, mult, spread_price, slippage_price,
                                str(bt[k])))
                        retest_seen = True
                        break
            # (reversal handled in the failure branch below)
        # strategy B: find a failed breakout close back inside after an out-close
        outside_seen = False
        for k in range(ps + 1, ps_end + 1):
            c = c_arr[k]
            out = (c > hi + buffer_ticks * point) if direction == 1 else (c < lo - buffer_ticks * point)
            if out:
                outside_seen = True
                continue
            if outside_seen:
                closed_inside = (c < hi and c > lo)
                if closed_inside and k + 2 <= ps_end:
                    rev_dir = -direction
                    if dir_rule == "long" and rev_dir != 1:
                        break
                    if dir_rule == "short" and rev_dir != -1:
                        break
                    entry = float(o_arr[k + 2])  # bar after confirming close inside
                    if stop_mode == "structural":
                        # reversal stop: beyond the far side of the Asian range (tighter, structural)
                        stop = (lo - 2 * point) if rev_dir == 1 else (hi + 2 * point)
                    else:
                        extreme = float(h_arr[ps:ps_end + 1].max()) if direction == 1 \
                            else float(l_arr[ps:ps_end + 1].min())
                        stop = extreme + direction * point  # beyond the breakout extreme
                    stop_dist = abs(entry - stop)
                    if stop_dist > 0:
                        for mult in mults:
                            tp = entry - direction * mult * stop_dist  # opposite direction
                            trades["B_reversal"].append(_run_trade(
                                h_arr, l_arr, c_arr, bt, k + 2, ps_end, entry, tp, rev_dir,
                                stop, stop_dist, mult, spread_price, slippage_price,
                                str(bt[k])))
                    break
    return trades


def _run_trade(h_arr, l_arr, c_arr, bt, start, end, entry, tp, direction, stop,
               stop_dist, mult, spread_price, slippage_price, entry_ts):
    # All costs in PRICE units: half-spread + slippage on entry AND exit.
    costs = (spread_price / 2 + slippage_price) * 2
    exit_px, exit_reason, exit_j = None, None, None
    for j in range(start, min(end, len(c_arr)) + 1):
        at_stop = (l_arr[j] <= stop) if direction == 1 else (h_arr[j] >= stop)
        at_tp = (h_arr[j] >= tp) if direction == 1 else (l_arr[j] <= tp)
        if at_stop:  # stop first on ambiguity (consistent with the app simulator)
            exit_px, exit_reason, exit_j = stop, "stop", j
            break
        if at_tp:
            exit_px, exit_reason, exit_j = tp, "target", j
            break
    if exit_px is None:
        ej = min(end, len(c_arr) - 1)
        exit_px, exit_reason, exit_j = float(c_arr[ej]), "horizon_close", ej
    gross = (exit_px - entry) * direction
    net = gross - costs
    return {"entry_ts": entry_ts, "exit_ts": str(bt[exit_j]),
            "direction": "long" if direction == 1 else "short",
            "entry": round(entry, 2), "exit": round(exit_px, 2), "exit_reason": exit_reason,
            "tp_mult": mult, "gross_R": round(gross / stop_dist, 3), "net_R": round(net / stop_dist, 3),
            "stop_pts": round(stop_dist, 1), "costs_pts": round(costs, 2)}


def trade_metrics(trades, label, strategy):
    n = len(trades)
    if not n:
        return {"sample": label, "strategy": strategy, "trades": 0}
    r = np.array([t["net_R"] for t in trades])
    wins = (r > 0).sum()
    gp, gl = r[r > 0].sum(), -r[r < 0].sum()
    pf = round(gp / gl, 3) if gl > 0 else None
    eq = np.cumsum(r)
    dd = float((np.maximum.accumulate(eq) - eq).max())
    return {"sample": label, "strategy": strategy, "trades": n,
            "expectancy_R": round(float(r.mean()), 3),
            "profit_factor": pf, "win_rate": round(float(wins) / n, 3),
            "max_drawdown_R": round(dd, 2), "avg_R": round(float(r.mean()), 3),
            "total_cost_pts": round(sum(t["costs_pts"] for t in trades), 1),
            "by_direction": {d: {"n": sum(1 for t in trades if t['direction'] == d),
                                 "sum_R": round(sum(t['net_R'] for t in trades if t['direction'] == d), 2)}
                             for d in ("long", "short")}}


# ── orchestration ─────────────────────────────────────────────────────────────
def split_days(days):
    n = len(days)
    d1, d2 = int(n * 0.5), int(n * 0.75)
    return {"development": days[:d1], "validation": days[d1:d2], "out_of_sample": days[d2:]}


def events_stage():
    cal = json.loads((CACHE / "calibration.json").read_text())
    offset = cal["estimated_server_offset_hours_vs_utc"]
    m1, m5, h1, days = build_days(offset)
    evidence = {"symbol": SYMBOL, "server": json.loads((CACHE / 'meta.json').read_text())["server"],
                "m1_bars": len(m1), "days": len(days), "calibration": cal,
                "discrepancies": []}
    # Asian-window reality check vs the pre-declared 00:00-08:00
    m5_atr_last = None  # keep linters calm
    mod = minute_of_day(m1["bt"])
    cov = []
    for dayk, g in m1.groupby(m1["bt"].dt.date):
        gg = g[(minute_of_day(g["bt"]) >= 0) & (minute_of_day(g["bt"]) < 480)]
        cov.append(len(gg))
    med_cov = float(np.median(cov))
    if med_cov < 400:
        evidence["discrepancies"].append(
            f"pre-declared Asian window 00:00-08:00 Berlin has a median of {med_cov:.0f} M1 candles "
            "— market appears closed for part of it; report only, defaults unchanged unless verified")
    full, skipped = detect_events(days, m5, h1, offset)
    evidence["skipped_days"] = skipped
    splits = split_days(days)
    results = {"overall": event_stats(full, "all_days"),
               "development": day_restricted_stats(full, {d["date"].iloc[0].isoformat() for d in splits["development"]}, "development"),
               "validation": day_restricted_stats(full, {d["date"].iloc[0].isoformat() for d in splits["validation"]}, "validation"),
               "out_of_sample": day_restricted_stats(full, {d["date"].iloc[0].isoformat() for d in splits["out_of_sample"]}, "out_of_sample"),
               "sensitivity": {}, "conditionals": []}
    days_by_date = {d["date"].iloc[0].isoformat(): d for d in days}
    for buf in (0, 2, 5):
        for tol in (0.1, 0.25, 0.5):
            ev_d, _ = detect_events([days_by_date[k] for k in sorted(days_by_date)][:int(len(days) * 0.5)],
                                    m5, h1, offset, buffer_ticks=buf, retr_tol_atr=tol)
            st = event_stats(ev_d, f"dev buf={buf} tol={tol}")
            results["sensitivity"][f"buf{buf}_tol{tol}"] = {k: st[k] for k in
                                                            ("continuation_retest", "reversal", "no_retest", "inconclusive", "events")}
    m5_atr_last = float(m5["atr"].dropna().iloc[-1])
    terc = np.quantile([e["range_width_atr"] for e in full if "breakout_direction" in e] or [0], [1 / 3, 2 / 3])
    results["conditionals"] += conditional(full, "range_width_vs_atr", [
        ("narrow", lambda e: "range_width_atr" in e and e["range_width_atr"] < terc[0]),
        ("mid", lambda e: "range_width_atr" in e and terc[0] <= e["range_width_atr"] < terc[1]),
        ("wide", lambda e: "range_width_atr" in e and e["range_width_atr"] >= terc[1])])
    results["conditionals"] += conditional(full, "breakout_direction", [
        ("long", lambda e: e.get("breakout_direction") == "long"),
        ("short", lambda e: e.get("breakout_direction") == "short")])
    results["conditionals"] += conditional(full, "with_h1_trend", [
        ("with_trend", lambda e: e.get("with_h1_trend") is True),
        ("against_trend", lambda e: e.get("with_h1_trend") is False and e.get("h1_trend", 0) != 0)])
    results["conditionals"] += conditional(full, "volume_expansion", [
        ("expansion", lambda e: e.get("volume_expansion") is True),
        ("no_expansion", lambda e: e.get("volume_expansion") is False)])
    results["conditionals"] += conditional(full, "prior_boundary_tests", [
        ("0_tests", lambda e: e.get("prior_boundary_tests", 0) == 0),
        ("1-2_tests", lambda e: 1 <= e.get("prior_boundary_tests", 0) <= 2),
        ("3plus_tests", lambda e: e.get("prior_boundary_tests", 0) >= 3)])
    results["conditionals"] += conditional(full, "weekday", [
        (d, lambda e, d=d: e.get("weekday") == d) for d in ("Mon", "Tue", "Wed", "Thu", "Fri")])
    # ── remaining §6 features: body ratio, body vs ATR, distance beyond range, vol regime
    brk_evs = [e for e in full if e.get("outcome", "").startswith(("A_", "B_", "C_", "D_"))]
    if brk_evs:
        for feat_key, feat_label in (("body_ratio", "breakout_body_to_range"),
                                     ("body_atr", "breakout_body_vs_atr"),
                                     ("dist_beyond_atr", "distance_beyond_range_vs_atr"),
                                     ("atr_m5", "volatility_regime_atr")):
            vals = sorted(e[feat_key] for e in brk_evs if e.get(feat_key) is not None)
            if len(vals) < 9:
                continue
            t1_, t2_ = np.quantile(vals, [1 / 3, 2 / 3])
            results["conditionals"] += conditional(full, feat_label, [
                ("low", lambda e, a=t1_: e.get(feat_key) is not None and e[feat_key] < a),
                ("mid", lambda e, a=t1_, b=t2_: e.get(feat_key) is not None and a <= e[feat_key] < b),
                ("high", lambda e, b=t2_: e.get(feat_key) is not None and e[feat_key] >= b)])
    # persistence/timing summaries (§6: average movement and times, with sample sizes)
    def defmed(seq):
        return round(float(np.median(seq)), 2) if len(seq) else None
    timing = {}
    for out in ("A_retest_continuation", "B_reversal", "C_no_retest_continuation", "D_inconclusive"):
        sub = [e for e in brk_evs if e.get("outcome") == out]
        timing[out] = {
            "n": len(sub),
            "median_retest_min": defmed([e["retest_minutes"] for e in sub if e.get("retest_minutes") is not None]),
            "median_resolution_min": defmed([e["resolution_minutes"] for e in sub if e.get("resolution_minutes") is not None]),
            "median_mfe_atr": defmed([e.get("mfe_atr") for e in sub if e.get("mfe_atr") is not None]),
            "maximum_mfe_atr": max([e.get("mfe_atr") for e in sub if e.get("mfe_atr") is not None], default=None),
            "median_mae_atr": defmed([e.get("mae_atr") for e in sub if e.get("mae_atr") is not None]),
            "maximum_mae_atr": min([e.get("mae_atr") for e in sub if e.get("mae_atr") is not None], default=None),
            "median_mfe_pts": defmed([e.get("mfe_pts") for e in sub if e.get("mfe_pts") is not None]),
            "maximum_mae_pts": min([e.get("mae_pts") for e in sub if e.get("mae_pts") is not None], default=None),
            "median_range_width_atr": defmed([e.get("range_width_atr") for e in sub if e.get("range_width_atr") is not None]),
        }
    results["timing_and_excursion"] = timing
    # representative sample days for charting (one A, one B, one C when available)
    picks = {}
    for out in ("A_retest_continuation", "B_reversal", "C_no_retest_continuation"):
        day = next((e["date"] for e in full if e.get("outcome") == out), None)
        if day:
            g = days_by_date[day]
            picks[out] = {"date": day,
                          "ohlc": g[["ts", "bt", "open", "high", "low", "close", "tick_volume"]]
                                 .assign(bt=lambda x: x["bt"].astype(str)).to_dict("records"),
                          "event": next(e for e in full if e.get("outcome") == out and e["date"] == day)}
    evidence["stats"] = results
    evidence["events"] = full
    evidence["sample_days"] = picks
    (OUT_DIR / "asian_events.json").write_text(json.dumps(evidence, indent=1, default=str)[:20_000_000])
    print(json.dumps(results["overall"], indent=1))
    print("dev-only sensitivity:", json.dumps(results["sensitivity"], indent=1)[:1500])
    print("events:", sum(1 for e in full if e.get("outcome", '').startswith(('A_', 'B_', 'C_'))),
          "skipped days:", len(skipped))


def simulate_stage():
    cal = json.loads((CACHE / "calibration.json").read_text())
    offset = cal["estimated_server_offset_hours_vs_utc"]
    # Broker cost SNAPSHOT (live at fetch time; HISTORICAL SPREAD REMAINS UNVERIFIED).
    # Verified live: point = tick_size = 0.01 (index points), spread field ~880
    # -> true spread = 880 * 0.01 = 8.8 index points. Contract 1.0, profit ccy EUR.
    import MetaTrader5 as mt5
    for attempt in range(6):
        if mt5.initialize(): break
        time.sleep(3)
    try:
        got = False
        for attempt in range(5):
            if mt5.symbol_select(SYMBOL, True): got = True; break
            time.sleep(2)
        if not got:
            raise SystemExit("symbol not selectable for cost snapshot")
        info = mt5.symbol_info(SYMBOL)
        if info is None:
            raise SystemExit("symbol_info unavailable for cost snapshot")
        point = float(info.point)
        tick_size = float(info.trade_tick_size or point)
        spread_field = int(info.spread)
        tick_meta = {"point": point, "spread_field": spread_field,
                     "spread_price_pts": spread_field * point,
                     "tick_size": tick_size,
                     "tick_value": info.trade_tick_value,
                     "tick_value_currency": info.currency_profit,
                     "digits": info.digits, "contract_size": float(info.trade_contract_size),
                     "currency_profit": info.currency_profit}
    finally:
        time.sleep(1); mt5.shutdown()
    spread_price = float(tick_meta["spread_price_pts"])
    slippage_price = PARAMS["costs"]["slippage_ticks"] * tick_size
    m1, m5, h1, days = build_days(offset)
    evidence = json.loads((OUT_DIR / "asian_events.json").read_text())
    result = {"symbol": SYMBOL, "tick_meta": tick_meta,
              "cost_assumptions": {"spread_price_pts": spread_price,
                                   "spread_source": "MT5 symbol_info live snapshot (NOT historical; unverified)",
                                   "slippage_price_per_fill": slippage_price,
                                   "slippage_ticks": PARAMS["costs"]["slippage_ticks"],
                                   "slippage_source": "user-supplied stress scenario, not measured",
                                   "commission": None,
                                   "commission_source": "NOT AVAILABLE from MT5 API - UNVERIFIED; true costs are at least as large",
                                   "tick_value_currency": tick_meta["currency_profit"],
                                   "account_currency_note": "profit currency EUR vs USD account: conversion unverified",
                                   "cost_unverified": True, "eligible_for_execution": False}}
    event_dates = {e["date"] for e in evidence["events"]}
    splits = split_days([d for d in days if d["date"].iloc[0].isoformat() in event_dates] or days)
    trades = {"A_retest": [], "B_reversal": []}
    for name, sd in splits.items():
        t = simulate(sd, m5, spread_price, slippage_price, point)
        trades["A_retest"] += t["A_retest"]
        trades["B_reversal"] += t["B_reversal"]
        for s in ("A_retest", "B_reversal"):
            result[f"{s}_{name}"] = trade_metrics(t[s], name, s)
    for s in ("A_retest", "B_reversal"):
        for m in (1.0, 1.5, 2.0):
            sub = [t for t in trades[s] if t["tp_mult"] == m]
            result[f"{s}_x{m}"] = trade_metrics(sub, "all", s)
        result[f"{s}_equity"] = np.cumsum([t["net_R"] for t in trades[s]]).round(3).tolist()
        result[f"{s}_trades"] = trades[s]
    (OUT_DIR / "asian_simulation.json").write_text(json.dumps(result, indent=1, default=str))
    for key in result:
        if isinstance(result[key], dict) and "trades" in result[key]:
            print(key, json.dumps(result[key]))


def report_stage():
    """Assemble dashboard JSON and import it into the Saved-analyses store."""
    evidence = json.loads((OUT_DIR / "asian_events.json").read_text(encoding="utf-8"))
    sim = json.loads((OUT_DIR / "asian_simulation.json").read_text(encoding="utf-8"))
    refine = None
    if (OUT_DIR / "asian_refine.json").exists():
        refine = json.loads((OUT_DIR / "asian_refine.json").read_text(encoding="utf-8"))
    assets = {}
    assets[SYMBOL] = {
        "status": "complete", "timeframe": "M1", "asset_class": "index",
        "demo_candidate": False, "eligible_for_execution": False,
        "cost_unverified": True, "costs_confirmed": False, "slippage_confirmed": False,
        "no_trade_reasons": [
            "Costs unverified: commission unknown, historical spread not reconstructable",
            "Research event study: not an execution-eligible candidate",
            "Sample size limited to ~65 trading days of M1 history"],
        "asian_study": {"evidence": evidence["stats"], "events": evidence["events"],
                        "sample_days": evidence["sample_days"],
                        "skipped_days": evidence["skipped_days"],
                        "calibration": evidence["calibration"],
                        "simulation": {k: v for k, v in sim.items()
                                       if not k.endswith("_trades") and not k.endswith("_equity")},
                        "equity_curves": {s: sim[f"{s}_equity"] for s in ("A_retest", "B_reversal")},
                        "entry_refinement": {"dev_variants": refine["dev"] if refine else None,
                                             "chosen": refine.get("chosen") if refine else None,
                                             "validation": refine.get("validation") if refine else None,
                                             "out_of_sample": refine.get("out_of_sample") if refine else None}},
    }
    report = {"assets": assets, "relationships": None, "candidates": [],
              "decision_summary": {"total_assets": 1, "demo_candidates": 0, "no_trade": 1,
                                   "failed": 0, "overall_decision": "no_trade"}}
    data_input = {"source": "import", "bench": True, "bench_run": "ger40_asian_study",
                  "assets": [{"symbol": SYMBOL, "timeframe": "M1", "candles": evidence["m1_bars"], "profile": {}}]}
    run_id = f"asian-study-{SYMBOL}-M1"
    from app.quant.jobs import AnalysisJobs
    store = AnalysisJobs()
    handle = store.process_lock()
    try:
        created = pd.Timestamp("now", tz="UTC").timestamp()
        with store.db() as db:
            db.execute(
                "INSERT OR REPLACE INTO analyses (id, created, updated, status, stage, progress, input, report, artifacts, cancel) "
                "VALUES (?, ?, ?, 'complete', 'asian session research', 1.0, ?, ?, NULL, 0)",
                (run_id, created, created, json.dumps(data_input), json.dumps(report)))
        print("saved run:", run_id)
    finally:
        handle.close()


# ── stage: refine (entry-rule iteration, development-only tuning) ─────────────
def refine_stage():
    """Iterate ENTRY RULES on the DEVELOPMENT split only. Validation is evaluated
    once for the selected rules; out-of-sample is read once at the very end.
    Qualification thresholds are NOT touched; costs stay unverified."""
    cal = json.loads((CACHE / "calibration.json").read_text())
    offset = cal["estimated_server_offset_hours_vs_utc"]
    sim = json.loads((OUT_DIR / "asian_simulation.json").read_text(encoding="utf-8"))
    tm = sim["tick_meta"]
    point = float(tm["point"])
    spread_price = float(tm["spread_price_pts"])
    slippage_price = PARAMS["costs"]["slippage_ticks"] * float(tm["tick_size"])
    m1, m5, h1, days = build_days(offset)
    feat = {e["date"]: e for e in json.loads((OUT_DIR / "asian_events.json").read_text())["events"]}
    dev_dates = [str(d["date"].iloc[0]) for d in split_days(days)["development"]]
    dev_w = sorted(float(feat[d]["range_width_atr"]) for d in dev_dates if d in feat)
    t33 = dev_w[len(dev_w) // 3] if dev_w else None  # width tercile cropped from DEV days only

    variants = {}
    for s, base in (("A", {}), ("B", {})):
        sm = "boundary"
        if s == "A":
            sm = "boundary"
        variants[f"{s}0_baseline"] = (s, dict(stop_mode=sm))
    variants["A1_h1_trend"] = ("A", {"h1_filter": True})
    variants["A2_no_vol_exp"] = ("A", {"vol_filter": True})
    variants["A3_narrow_width"] = ("A", {"width_atr_max": t33})
    variants["A4_structural_stop"] = ("A", {"stop_mode": "structural"})
    variants["A5_h1_struct"] = ("A", {"h1_filter": True, "stop_mode": "structural"})
    variants["B1_long_only"] = ("B", {"direction": "long"})
    variants["B2_2R_only"] = ("B", {"mults": (2.0,)})
    variants["B3_structural"] = ("B", {"stop_mode": "structural"})
    variants["B4_long_2R"] = ("B", {"direction": "long", "mults": (2.0,)})

    logged = PARAMS.copy()
    logged["refinement_protocol"] = ("dev-only iteration; validation single pass; "
                                     "OOS read once; thresholds untouched")
    event_dates = {e["date"] for e in feat.values()}
    days_f = [d for d in days if str(d["date"].iloc[0]) in event_dates]
    splits = split_days(days_f)
    out = {"protocol": logged["refinement_protocol"], "dev_width_tercile": t33,
           "base_costs": {"spread_price_pts": spread_price, "slippage_price": slippage_price,
                          "commission": None, "commission_verified": False,
                          "historical_spread_verified": False}, "dev": {}, "chosen": None}
    for name, (s, rules) in variants.items():
        t = simulate(splits["development"], m5, spread_price, slippage_price, point,
                     rules=rules, feat=feat)
        m = trade_metrics(t[("A_retest" if s == "A" else "B_reversal")], "development", name)
        out["dev"][name] = m
        print(f"DEV {name:20s} {json.dumps(m)}")
    # selection: highest dev expectancy with >= 8 dev trades, structural reason documented
    cands = [(v["expectancy_R"], n) for n, v in out["dev"].items() if v.get("trades", 0) >= 8]
    if cands:
        best = max(cands)[1]
        s, rules = variants[best]
        out["chosen"] = {"name": best, "strategy": s, "rules": rules,
                         "note": "highest development expectancy with >=8 trades"}
        v = simulate(splits["validation"], m5, spread_price, slippage_price, point,
                     rules=rules, feat=feat)
        o = simulate(splits["out_of_sample"], m5, spread_price, slippage_price, point,
                     rules=rules, feat=feat)
        out["validation"] = trade_metrics(v[("A_retest" if s == "A" else "B_reversal")], "validation", best)
        out["out_of_sample"] = trade_metrics(o[("A_retest" if s == "A" else "B_reversal")], "out_of_sample", best)
        out["validation_equity"] = np.cumsum([t["net_R"] for t in v[("A_retest" if s == "A" else "B_reversal")]]).round(3).tolist()
        out["oos_equity"] = np.cumsum([t["net_R"] for t in o[("A_retest" if s == "A" else "B_reversal")]]).round(3).tolist()
        print("chosen:", best, "val:", json.dumps(out["validation"]))
        print("chosen OOS:", json.dumps(out["out_of_sample"]))
    (OUT_DIR / "asian_refine.json").write_text(json.dumps(out, indent=1, default=str))
    print("refine stage done")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["fetch", "calibrate", "events", "simulate", "refine", "report", "all"])
    ap.add_argument("--refresh", action="store_true",
                    help="force a fresh MT5 download even if the cache is <24h old")
    args = ap.parse_args()
    if args.stage in ("fetch", "all"):
        fetch(refresh=args.refresh)
    if args.stage in ("calibrate", "all"):
        calibrate()
    if args.stage in ("events", "all"):
        events_stage()
    if args.stage in ("simulate", "all"):
        simulate_stage()
    if args.stage in ("refine", "all"):
        refine_stage()
    if args.stage in ("report", "all"):
        report_stage()
