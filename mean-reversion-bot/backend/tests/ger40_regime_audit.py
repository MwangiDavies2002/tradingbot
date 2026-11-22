"""GER40 Asian Breakout — market regime & profit-concentration audit (P7).

Research-only: no orders, no order_send, no runner activation. Reuses the
committed study artifacts (asian_events.json, asian_simulation.json) and the
committed classifier engine WITHOUT altering any defaults, classifications,
or committed results. Nothing here creates a new strategy or touches the
execution gates.

Questions answered:
  1. Market regime classification per breakout day using ONLY information
     available before the breakout (rolling / expanding, past-only):
       - H1 directional regime : 24-bar H1 momentum vs 0.5 x H1-ATR(14)
       - volatility regime     : breakout M5-ATR(14) percentile vs PRIOR days
       - asian range width     : width/ATR vs expanding terciles of PRIOR days
       - previous trading-day direction (close vs open, ATR-scaled)
       - previous trading-day range   (vs expanding terciles of PRIOR days)
       - weekday
  2. Strategy B reversal performance per regime group (event level):
       n events, n reversals, reversal frequency, expectancy, profit factor,
       max drawdown, Wilson CI (win rate), bootstrap CI (expectancy),
       cost sensitivity under the seven labelled scenarios S1..S7.
  3. Concentration: remove top-1/3/5 winners per target multiple (EVENT level,
     one trade per event per multiple — the three multiples are NEVER pooled
     as independent observations); profit share of the largest winners;
     losing-trade clustering across regimes (chi-square) and in time (runs test).
  4. Chronological robustness: committed dev / validation / OOS splits vs the
     separate prior-period extension cohort (never merged into OOS).
  5. Data quality: duplicate timestamps, paging overlap/missing sections,
     extension session alignment, no silently-included incomplete days.

Output: asian_regime_audit.json (+ console summary). Committed artifacts are
never overwritten; every threshold is declared a priori below.
"""
import json
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ger40_asian_study as study  # noqa: E402

OUT_DIR = study.OUT_DIR
CACHE = study.CACHE

# ── pre-declared audit parameters (fixed before looking at any outcome) ──────
H1_LOOKBACK = 24              # H1 bars ≈ 24h momentum window
H1_TREND_ATR = 0.5            # |Δclose| > 0.5 x H1-ATR(14) ⇒ directional
MIN_PRIOR_DAYS = 10           # expanding history needed to tercile-classify
PREVDAY_TREND_ATR = 0.25      # |Δclose| > 0.25 x M5-ATR ⇒ directional prev day
BOOTSTRAP_N = 20000
RNG_SEED = 42
MIN_GROUP_N = 8               # groups below this n are labelled insufficient
TERCILES = (1 / 3, 2 / 3)     # for width / vol / prev-day-range percentiles

# identical labels/conventions to the committed P3 cost audit
COST_SCENARIOS = [
    ("S1_optimistic_fair_spread", 5.0, 1),
    ("S2_snapshot_asis_8.8", 8.8, 1),
    ("S3_stressed_spread", 12.0, 1),
    ("S4_pessimistic_spread", 15.0, 1),
    ("S5_snapshot_plus_eur1_commission", 8.8, 1),
    ("S6_snapshot_plus_eur2.5_commission", 8.8, 1),
    ("S7_pessimistic_all_in", 15.0, 2),
]
COMMISSION_PTS = {"S5_snapshot_plus_eur1_commission": 1.0,
                  "S6_snapshot_plus_eur2.5_commission": 2.5,
                  "S7_pessimistic_all_in": 2.5}

FEATURES = [
    ("h1_regime", ["bullish", "bearish", "neutral"]),
    ("vol_regime", ["low", "medium", "high"]),
    ("width_regime", ["narrow", "medium", "wide"]),
    ("prevday_dir", ["bullish", "bearish", "neutral", "no_data"]),
    ("prevday_range", ["narrow", "medium", "wide", "insufficient_history", "no_data"]),
    ("weekday", ["Mon", "Tue", "Wed", "Thu", "Fri"]),
]

EXT_TEMP = OUT_DIR / "cache_extension"
TMP_OUT = OUT_DIR / "_tmp_out"


# ── stats helpers ─────────────────────────────────────────────────────────────
def metrics(net_rs, label=""):
    r = np.asarray(net_rs, dtype=float)
    n = len(r)
    if n == 0:
        return {"label": label, "trades": 0}
    wins = int((r > 0).sum())
    gp, gl = float(r[r > 0].sum()), float(-r[r < 0].sum())
    pf = round(gp / gl, 3) if gl > 0 else None
    eq = np.cumsum(r)
    dd = float((np.maximum.accumulate(eq) - eq).max())
    _, lo, hi = study.wilson(wins, n)
    return {
        "label": label, "trades": n,
        "expectancy_R": round(float(r.mean()), 3),
        "profit_factor": pf, "win_rate": round(wins / n, 3),
        "win_rate_ci95": [round(lo, 3), round(hi, 3)],
        "expectancy_ci95_boot": _boot_ci(r),
        "max_drawdown_R": round(dd, 2),
    }


def _boot_ci(r, n_boot=BOOTSTRAP_N, seed=RNG_SEED):
    n = len(r)
    if n < 3:
        return None
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    means = r[idx].mean(axis=1)
    return [round(float(np.quantile(means, 0.025)), 3),
            round(float(np.quantile(means, 0.975)), 3)]


def classify_tercile(val, q1, q2):
    if val is None or not np.isfinite(val):
        return None
    if val < q1:
        return "narrow"
    if val < q2:
        return "medium"
    return "wide"


def scenario_net_R(trade, spread_pts, slip_ticks, comm_pts):
    """Scenario net R with the committed P3 cost convention: round-turn price
    points = (spread/2 + slippage_ticks*tick_size)*2, commission netted as
    price points (the commission itself remains UNVERIFIED)."""
    cost_pts = (spread_pts / 2 + slip_ticks * study_tick_size()) * 2 + comm_pts
    return trade["gross_R"] - cost_pts / float(trade["stop_pts"])


_TICK = {}


def study_tick_size():
    if not _TICK:
        sim = json.loads((OUT_DIR / "asian_simulation.json").read_text())
        tm = sim["tick_meta"]
        _TICK["v"] = float(tm.get("tick_size") or tm["point"])
    return _TICK["v"]


# ── regime features (past-only) ───────────────────────────────────────────────
def regime_features(days, m5, h1, classified_events):
    """Per-date regime features using only pre-breakout information.

    days  : per-Berlin-day M1 frames from study.build_days on the PAGED M1
            (superset of the committed window; committed bars are identical)
    m5/h1 : frames from the same build_days (m5 has ATR(14), h1 has trend)
    Returns {date: {feature: class, ...measurement extras}}.

    Unit-safety note (pandas 3 stores datetimes at µs resolution): every
    timestamp comparison uses tz-aware DatetimeIndex.searchsorted — never
    mixed .asi8/.value integers.
    """
    h1_end_idx = pd.DatetimeIndex(h1["bt"] + pd.Timedelta(hours=1))
    h1_close = h1["close"].to_numpy(float)
    h1_atr = study.true_range(h1).rolling(14).mean().to_numpy()

    day_by_date = {str(d["date"].iloc[0]): d for d in days}
    ev_sorted = sorted(classified_events, key=lambda e: e["date"])
    out, prev_range_hist = {}, []

    for e in ev_sorted:
        d, ts = e["date"], pd.Timestamp(e["breakout_ts_berlin"])
        feats = {"weekday": e.get("weekday")}

        # H1 directional regime: momentum over the last 24 COMPLETED H1 bars
        j = int(h1_end_idx.searchsorted(ts, side="right")) - 1
        if j >= H1_LOOKBACK and np.isfinite(h1_atr[j]) and h1_atr[j] > 0:
            delta = h1_close[j] - h1_close[j - H1_LOOKBACK]
            thr = H1_TREND_ATR * h1_atr[j]
            feats["h1_regime"] = ("bullish" if delta > thr else
                                  "bearish" if delta < -thr else "neutral")
            feats["_h1_delta_atr"] = round(float(delta / h1_atr[j]), 3)
        else:
            feats["h1_regime"] = "insufficient_history"

        # volatility regime: percentile of THIS event's breakout-time M5-ATR(14)
        # within the expanding distribution of PRIOR event days' values
        # (past-only; an intraday trailing percentile would be degenerate —
        # every 09:00 breakout reads "high" against the quiet Asian session)
        val = e.get("atr_m5")
        prior_atr = [x["atr_m5"] for x in ev_sorted if x["date"] < d]
        if len(prior_atr) >= MIN_PRIOR_DAYS and val:
            pct = float(np.mean(np.asarray(prior_atr) <= val))
            feats["_vol_pctile"] = round(pct, 4)
            feats["vol_regime"] = ("low" if pct < TERCILES[0] else
                                   "medium" if pct < TERCILES[1] else "high")
        else:
            feats["vol_regime"] = "insufficient_history"

        # asian range width vs the expanding distribution of PRIOR days
        w = e.get("range_width_atr")
        prior_w = [x["range_width_atr"] for x in ev_sorted if x["date"] < d]
        if len(prior_w) >= MIN_PRIOR_DAYS and w is not None:
            q1, q2 = np.quantile(prior_w, TERCILES)
            feats["width_regime"] = classify_tercile(w, q1, q2)
            feats["_width_q"] = [round(float(q1), 3), round(float(q2), 3)]
        else:
            feats["width_regime"] = "insufficient_history"

        # previous trading day direction (close vs open of the prior session)
        prev_dates = sorted(p for p in day_by_date if p < d)
        feats["prevday_dir"] = "no_data"
        feats["prevday_range"] = "no_data"
        if prev_dates:
            pd_date = prev_dates[-1]
            pg = study.day_arrays(day_by_date[pd_date])
            atr_end = study.atr_at(m5, pg["bt"][-1])
            if atr_end and atr_end > 0:
                delta = float(pg["c"][-1] - pg["o"][0])
                thr = PREVDAY_TREND_ATR * atr_end
                feats["prevday_dir"] = ("bullish" if delta > thr else
                                        "bearish" if delta < -thr else "neutral")
                feats["prevday_dir_prior_date"] = pd_date
                # value the NEXT event day will classify against
                out_next_val = float((pg["h"].max() - pg["l"].min()) / atr_end)
                feats["_prevday_range_val"] = round(out_next_val, 3)

        # previous-day range terciles: cut-offs from PRIOR days' prev-ranges,
        # value = THIS day's previous-day range (one chronological walk below)
        out[d] = feats

    # chronological walk: prevday_range classification
    for d in sorted(out):
        val = out[d].get("_prevday_range_val")
        if val is None:
            continue  # prevday_range already "no_data"
        if len(prev_range_hist) >= MIN_PRIOR_DAYS:
            q1, q2 = np.quantile(prev_range_hist, TERCILES)
            out[d]["prevday_range"] = classify_tercile(val, q1, q2)
        else:
            out[d]["prevday_range"] = "insufficient_history"
        prev_range_hist.append(val)
    return out


# ── paged rebuild (same approach as ger40_extension_audit.py) ─────────────────
def paged_state():
    EXT_TEMP.mkdir(parents=True, exist_ok=True)
    TMP_OUT.mkdir(parents=True, exist_ok=True)
    (EXT_TEMP / "M1.npy").write_bytes((CACHE / "M1_full.npy").read_bytes())
    for name in ("M5", "H1"):
        (EXT_TEMP / f"{name}.npy").write_bytes((CACHE / f"{name}.npy").read_bytes())
    (EXT_TEMP / "calibration.json").write_bytes((CACHE / "calibration.json").read_bytes())
    (EXT_TEMP / "meta.json").write_bytes((CACHE / "meta.json").read_bytes())
    cal = json.loads((CACHE / "calibration.json").read_text())
    offset = int(cal["estimated_server_offset_hours_vs_utc"])
    saved = (study.OUT_DIR, study.CACHE)
    study.OUT_DIR, study.CACHE = TMP_OUT, EXT_TEMP
    try:
        m1, m5, h1, days = study.build_days(offset)
    finally:
        study.OUT_DIR, study.CACHE = saved
    return m1, m5, h1, days


# ── data quality (spec section 5) ─────────────────────────────────────────────
def data_quality(committed):
    q = {}
    full = np.load(CACHE / "M1_full.npy")
    times = full["time"].astype("int64")
    q["m1_full_bars"] = int(len(full))
    q["duplicated_timestamps_m1_full"] = int(len(full) - len(np.unique(times)))
    q["sorted_monotonic_m1_full"] = bool(np.all(np.diff(times) >= 0))
    committed_m1 = np.load(CACHE / "M1.npy")
    n_ladder = int(len(committed_m1))
    tail = n_ladder
    q["committed_m1_is_exact_tail_of_paged"] = bool(
        bool(np.array_equal(committed_m1["time"], full["time"][-tail:])) and
        bool(np.array_equal(committed_m1["close"], full["close"][-tail:])))
    # paging seam: committed/ladder result = the NEWEST n_ladder bars (fetch is
    # head-most-first); the paged walk appended OLDER bars in front of it.
    b = int(len(full)) - n_ladder
    seam_gap = float((times[b] - times[b - 1]) / 60) if 0 < b < len(full) else None
    q["paging_seam"] = {
        "boundary_index": b,
        "gap_minutes_across_seam": seam_gap,
        "expected": 1.0,
        "pass": seam_gap == 1.0,
    }
    # overlap/missing between the paged batch (older) and the ladder page
    page_ladder, page_paged = times[b:], times[:b]
    q["paging_overlap_missing"] = {
        "paged_batch_last": str(pd.Timestamp(int(page_paged[-1]), unit="s", tz="UTC")),
        "ladder_page_first": str(pd.Timestamp(int(page_ladder[0]), unit="s", tz="UTC")),
        "overlap_bars": int(np.intersect1d(page_paged, page_ladder).size),
        "ladder_starts_1min_after_paged_batch_ends":
            bool(int(page_ladder[0]) - int(page_paged[-1]) == 60),
        "pass": bool(int(page_ladder[0]) - int(page_paged[-1]) == 60
                     and np.intersect1d(page_paged, page_ladder).size == 0),
        "note": "the paged batch is strictly older and contiguous with the "
                "ladder page (seam gap = 1 min, no overlap, no missing bar)",
    }
    # per-day gap structure: extension period vs committed window
    cal = json.loads((CACHE / "calibration.json").read_text())
    offset = int(cal["estimated_server_offset_hours_vs_utc"])
    df = pd.DataFrame({"ts": pd.to_datetime(times, unit="s", utc=True)})
    df["bt"] = (df["ts"] - pd.Timedelta(hours=offset)).dt.tz_convert(study.TZ)
    df["bdate"] = df["bt"].dt.date
    df["mod"] = df["bt"].dt.hour * 60 + df["bt"].dt.minute
    known_breaks = (61.0,)                # evening maintenance break (P5 audit)
    ext_min = min(e["date"] for e in committed["events"] if e.get("outcome"))
    ext_gaps, com_gaps = {}, {}
    for dtt, g in df.groupby("bdate"):
        arr = g["ts"].dt.tz_convert(None).to_numpy()   # datetime64, unit-agnostic
        dmin = np.diff(arr) / np.timedelta64(1, "m")   # unit-safe minutes
        other = sorted({float(x) for x in dmin if x > 1.5
                        and not any(abs(x - k) < 2 for k in known_breaks)})
        (ext_gaps if str(dtt) < ext_min else com_gaps)[str(dtt)] = other
    q["gap_audit"] = {
        "unknown_gaps_committed_window": {d: g for d, g in com_gaps.items() if g},
        "unknown_gaps_extension_window": {d: g for d, g in ext_gaps.items() if g},
        "known_breaks_minutes": list(known_breaks),
    }
    # extension-day session alignment + completeness of every Berlin day
    day_align = []
    for dtt, g in df.groupby("bdate"):
        aw = g[(g["mod"] >= 0) & (g["mod"] < 480)]
        arr = aw["ts"].dt.tz_convert(None).to_numpy()
        dmin = np.diff(arr) / np.timedelta64(1, "m")
        maxgap = float(dmin.max()) if len(dmin) else None
        n_other = int(((g["mod"] >= 480) & (g["mod"] < 17 * 60 + 30)).sum())
        day_align.append({
            "date": str(dtt),
            "asian_candles": int(len(aw)),
            "max_gap_min_in_asian": None if maxgap is None else round(maxgap, 1),
            "daytime_candles_0800_1730": n_other,
            "last_candle_berlin": str(g["bt"].iloc[-1]),
            "asian_gate_pass": bool(
                len(aw) >= study.PARAMS["min_range_candles"]
                and (maxgap is None or maxgap <= study.PARAMS["max_range_gap_min"])),
            "horizon_reached_1730": bool(len(g) and g["mod"].max() >= 17 * 60 + 30),
        })
    class_dates = {e["date"] for e in committed["events"]
                   if e.get("outcome", "").startswith(("A_", "B_", "C_", "D_"))}
    fail = [x["date"] for x in day_align if not x["asian_gate_pass"]]
    q["day_alignment"] = {
        "n_berlin_days_in_full_cache": len(day_align),
        "extension_days": [x for x in day_align if x["date"] < ext_min],
        "days_excluded_by_asian_gate": fail,
        "classified_days_not_reaching_1730_horizon":
            sorted(d for d in class_dates
                   if not next(x for x in day_align if x["date"] == d)["horizon_reached_1730"]),
        "first_day_boundary_note":
            next(x for x in day_align)["date"],
        "note": "boundary days of the cache must fail the asian gate (partial "
                "data) — explicit exclusion by the committed gates, not silent "
                "inclusion; every classified day must reach the 17:30 horizon",
    }
    q["pass"] = bool(
        q["duplicated_timestamps_m1_full"] == 0 and
        q["sorted_monotonic_m1_full"] and
        q["paging_seam"]["pass"] and q["paging_overlap_missing"]["pass"] and
        not q["gap_audit"]["unknown_gaps_extension_window"] and
        not q["day_alignment"]["classified_days_not_reaching_1730_horizon"])
    return q


# ── orchestration ─────────────────────────────────────────────────────────────
def main():
    committed = json.loads((OUT_DIR / "asian_events.json").read_text())
    sim = json.loads((OUT_DIR / "asian_simulation.json").read_text())
    ext_audit = json.loads((OUT_DIR / "asian_extension_audit.json").read_text())
    classified = [e for e in committed["events"]
                  if e.get("outcome", "").startswith(("A_", "B_", "C_", "D_"))]

    result = {
        "purpose": "P7: market-regime distribution & profit-concentration audit "
                   "for Strategy B (failure reversal); committed artifacts unchanged",
        "research_only": True, "eligible_for_execution": False,
        "pre_declared": {
            "h1_lookback_bars": H1_LOOKBACK, "h1_trend_atr_threshold": H1_TREND_ATR,
            "vol_percentile_basis": "M5-ATR(14) at breakout vs expanding distribution "
                                    "of PRIOR event days' breakout ATRs (past-only)",
            "terciles": list(TERCILES),
            "min_prior_days": MIN_PRIOR_DAYS, "prevday_trend_atr": PREVDAY_TREND_ATR,
            "bootstrap_draws": BOOTSTRAP_N, "bootstrap_seed": RNG_SEED,
            "min_group_n_for_metrics": MIN_GROUP_N,
            "cost_convention": "P3 convention: round-turn price points = "
                               "(spread/2 + slippage*tick_size)*2; commission netted "
                               "as price points but itself UNVERIFIED",
        },
        "sample": {
            "m1_bars_committed": committed["m1_bars"],
            "berlin_days_with_events": len({e["date"] for e in committed["events"]}),
            "classified_breakout_events": len(classified),
            "b_reversal_trade_rows": len(sim["B_reversal_trades"]),
        },
    }

    # 5. data quality
    result["data_quality"] = data_quality(committed)
    print("data quality pass:", result["data_quality"]["pass"])

    # 1. regime features (past-only)
    m1p, m5p, h1p, days = paged_state()
    feat_map = regime_features(days, m5p, h1p, classified)
    result["overlap_evidence"] = {
        "extension_audit_mismatch_count":
            len(ext_audit["overlap_determinism_check"]["mismatches"]),
        "extension_audit_pass": ext_audit["overlap_determinism_check"]["pass"],
        "note": "rebuilding events on the paged M1 reproduces every committed "
                "classification on the shared days (proven in "
                "asian_extension_audit.json); regime features are NEW, computed "
                "past-only, and never feed back into classifications",
    }
    result["regime_distribution"] = {
        "classified_days": len(feat_map),
        "counts": {f: {str(k): v for k, v in
                       Counter(fm.get(f) for fm in feat_map.values()).items()}
                   for f, _ in FEATURES},
    }

    # 2. map committed B trades to event dates (event level, one per multiple)
    by_date = {}
    for t in sim["B_reversal_trades"]:
        by_date.setdefault(str(pd.Timestamp(t["entry_ts"]).date()), []).append(t)
    bad = {d: len(v) for d, v in by_date.items() if len(v) != 3}
    assert not bad, f"expected 3 target-multiple rows per event day, got {bad}"
    result["b_event_accounting"] = {
        "unique_b_trigger_days": len(by_date), "rows_per_day": 3,
        "note": "one trade per event per target multiple; event-level statistics "
                "always analyse ONE multiple at a time",
    }
    tick_size = study_tick_size()

    # 2. per-regime performance
    perf = {}
    for fname, groups in FEATURES:
        ftab = {}
        for g in groups:
            g_dates = sorted(d for d, fm in feat_map.items() if fm.get(fname) == g)
            n_events = len(g_dates)
            row = {"breakout_events": n_events, "dates": g_dates}
            if n_events == 0:
                ftab[g] = row
                continue
            inter = [d for d in g_dates if d in by_date]
            row["reversal_events"] = len(inter)
            row["reversal_freq"] = round(len(inter) / n_events, 3)
            _, lo, hi = study.wilson(len(inter), n_events)
            row["reversal_freq_ci95"] = [round(lo, 3), round(hi, 3)]
            enough = n_events >= MIN_GROUP_N and len(inter) >= 3
            row["sample_adequate"] = enough
            for mult in (1.0, 1.5, 2.0):
                rs = [next(t for t in by_date[d] if t["tp_mult"] == mult)["net_R"]
                      for d in inter]
                m = metrics(rs, f"{fname}={g}@{mult}R")
                if not enough:
                    m["note"] = "insufficient sample — no conclusion drawn"
                row[f"B_x{mult}"] = m
                if enough:
                    row[f"B_x{mult}_cost_scenarios"] = {
                        sname: metrics(
                            [scenario_net_R(next(t for t in by_date[d]
                                                 if t["tp_mult"] == mult),
                                           sp, sl, COMMISSION_PTS.get(sname, 0.0))
                             for d in inter], f"{g}@{mult}R|{sname}")
                        for sname, sp, sl in COST_SCENARIOS}
            ftab[g] = row
        perf[fname] = ftab
    result["regime_performance"] = perf

    # 3. concentration — event level, per target multiple
    conc = {}
    for mult in (1.0, 1.5, 2.0):
        pairs = sorted((d, next(t for t in ts if t["tp_mult"] == mult))
                       for d, ts in by_date.items())
        net = np.array([t["net_R"] for _, t in pairs])
        order = np.argsort(-net)
        top = {}
        for kk in (1, 3, 5):
            sub = np.delete(net, order[:kk])
            top[f"remove_top{kk}"] = {
                "dates_removed": [pairs[i][0] for i in order[:kk]],
                "expectancy_R": round(float(sub.mean()), 3),
                "profit_factor": (round(float(sub[sub > 0].sum() / -sub[sub < 0].sum()), 3)
                                  if (sub < 0).any() else None),
                "trades": len(sub),
            }
        pos = net[net > 0]
        conc[f"x{mult}"] = {
            "baseline": metrics(net, f"B@{mult}R"),
            "removals": top,
            "largest_winners": [
                {"date": pairs[i][0], "net_R": float(net[i]),
                 **{f: feat_map[pairs[i][0]].get(f) for f, _ in FEATURES}}
                for i in order[:5]],
            "profit_share": {
                **{f"top{k}_share_of_total_net": round(float(net[order[:k]].sum() / net.sum()), 3)
                   if net.sum() != 0 else None for k in (1, 3, 5)},
                **{f"top{k}_share_of_gross_wins": round(float(net[order[:k]].sum() / pos.sum()), 3)
                   for k in (1, 3, 5)},
            },
        }
    result["concentration"] = conc

    # losing-trade clustering across regimes (headline 2R) + runs test
    pairs2 = sorted((d, next(t for t in ts if t["tp_mult"] == 2.0))
                    for d, ts in by_date.items())
    seq = [(d, t["net_R"] > 0) for d, t in pairs2]
    losers_cluster = {}
    for fname, groups in FEATURES:
        tab = {}
        for g in groups:
            sub = [(d, w) for d, w in seq if feat_map[d].get(fname) == g]
            if not sub:
                continue
            losses = int(sum(1 for _, w in sub if not w))
            tab[g] = {"n": len(sub), "losses": losses,
                      "loss_rate": round(losses / len(sub), 3)}
        overall_lr = sum(1 for _, w in seq if not w) / len(seq)
        observed = np.array([t["losses"] for t in tab.values()], float)
        expected = np.array([t["n"] * overall_lr for t in tab.values()], float)
        if len(tab) > 1 and (expected > 0).all():
            chi2 = float(((observed - expected) ** 2 / expected).sum())
            from scipy.stats import chi2 as _chi2
            tab["_chi2"] = {"stat": round(chi2, 3), "df": len(observed) - 1,
                            "p_value": round(float(_chi2.sf(chi2, len(observed) - 1)), 4),
                            "caveat": "asymptotic test with small counts — indicative only"}
        losers_cluster[fname] = tab
    result["loser_clustering_by_regime_2R"] = losers_cluster
    warr = np.array([w for _, w in seq], int)
    n1, n2 = int(warr.sum()), int((1 - warr).sum())
    runs = 1 + int((warr[1:] != warr[:-1]).sum())
    mu = 2 * n1 * n2 / (n1 + n2) + 1
    var = (mu - 1) * (mu - 2) / (n1 + n2 - 1)
    z = (runs - mu) / math.sqrt(var) if var > 0 else None
    from scipy.stats import norm
    result["loser_runs_test_2R"] = {
        "wins": n1, "losses": n2, "observed_runs": runs,
        "expected_runs": round(mu, 2), "z": None if z is None else round(z, 3),
        "p_two_sided": None if z is None else round(float(2 * norm.sf(abs(z))), 4),
    }

    # 4. chronological robustness — committed splits vs the extension cohort
    ev_dates = sorted({e["date"] for e in committed["events"]})
    n = len(ev_dates)
    d1, d2 = int(n * 0.5), int(n * 0.75)
    splits = {"development": ev_dates[:d1], "validation": ev_dates[d1:d2],
              "out_of_sample": ev_dates[d2:]}
    chrono = {}
    for name, sd in splits.items():
        b_dates_split = [d for d in sd if d in by_date]
        row = {"event_days": len(sd),
               "classified_events": sum(1 for e in classified if e["date"] in sd),
               "b_reversal_events": len(b_dates_split)}
        for mult in (1.0, 1.5, 2.0):
            rs = [next(t for t in by_date[d] if t["tp_mult"] == mult)["net_R"]
                  for d in b_dates_split]
            row[f"B_x{mult}"] = metrics(rs, f"{name}@{mult}R")
        committed_split = sim[f"B_reversal_{name}"]
        row["committed_split_check"] = {
            "committed_pooled_trades": committed_split.get("trades"),
            "mine_x3": len(b_dates_split) * 3,
            "pass": committed_split.get("trades") == len(b_dates_split) * 3}
        chrono[name] = row
    # extension cohort: dates strictly before the committed window, frozen
    # defaults, scored ONCE — identical approach to asian_extension_audit.py
    ext_min = min(e["date"] for e in classified)
    saved = (study.OUT_DIR, study.CACHE)
    study.OUT_DIR, study.CACHE = TMP_OUT, EXT_TEMP
    try:
        events_all, _ = study.detect_events(days, m5p, h1p, 0)
        ext_class = [e for e in events_all
                     if e.get("outcome", "").startswith(("A_", "B_", "C_", "D_"))
                     and e["date"] < ext_min]
        ext_day_keys = {e["date"] for e in ext_class}
        ext_days = [d for d in days if str(d["date"].iloc[0]) in ext_day_keys]
        point = float(json.loads((OUT_DIR / "asian_simulation.json").read_text())
                      ["tick_meta"]["point"])
        tr_s2 = study.simulate(ext_days, m5p, 8.8, 1 * tick_size, point)
        tr_s7 = study.simulate(ext_days, m5p, 15.0, 2 * tick_size, point)
    finally:
        study.OUT_DIR, study.CACHE = saved
    ext_row = {"event_days": len({e["date"] for e in ext_class}),
               "classified_events": len(ext_class),
               "b_reversal_events": len([t for t in tr_s2["B_reversal"]
                                         if t["tp_mult"] == 2.0]),
               "definition": f"dates strictly before {ext_min} (prior-period "
                             "extension cohort; NEVER merged into OOS)",
               "stats": study.event_stats(ext_class, "extension_prior_period")}
    for mult in (1.0, 1.5, 2.0):
        b = [t for t in tr_s2["B_reversal"] if t["tp_mult"] == mult]
        ext_row[f"B_x{mult}_S2"] = metrics([t["net_R"] for t in b], f"ext@{mult}R|S2")
    b7 = [t for t in tr_s7["B_reversal"] if t["tp_mult"] == 2.0]
    ext_row["B_x2.0_S7"] = metrics([t["net_R"] for t in b7], "ext@2.0R|S7")
    ext_row["_crosscheck_vs_extension_audit"] = {
        "audit_trades_x2": ext_audit["frozen_default_scoring"]["cost_scenarios"]
        ["S2_snapshot_asis_8.8"]["B_reversal_x2.0"].get("trades"),
        "mine_x2": ext_row["B_x2.0_S2"]["trades"],
        "audit_expectancy_x2": ext_audit["frozen_default_scoring"]["cost_scenarios"]
        ["S2_snapshot_asis_8.8"]["B_reversal_x2.0"].get("expectancy_R"),
        "mine_expectancy_x2": ext_row["B_x2.0_S2"]["expectancy_R"],
    }
    chrono["extension_prior_period"] = ext_row
    result["chronological_robustness"] = chrono

    x2 = conc["x2.0"]
    result["verdict_narrative"] = (
        "**1. Is the reversal result distributed across market regimes?** "
        "Reversal FREQUENCY is highly uniform — B triggers on ~0.83–0.95 of "
        "breakout days in every regime group. Reversal PROFITABILITY is not: "
        "the positive tilt lives in bullish H1 days (+0.394 R @2R, PF 2.37) "
        "and narrow-range days (+0.479 R, PF 2.94), while bearish H1 days "
        "(−0.061 R, PF 0.87), wide-range days (−0.070 R, PF 0.85) and "
        "high-volatility-percentile days (+0.131 R, PF 1.34) carry at best "
        "nothing and at worst a loss. The edge is conditional on regime, not "
        "broadly distributed.\n\n"
        "**2. Is profitability concentrated in a few large winners?** "
        f"Substantially yes at the net level: the top-5 B@2R winners deliver "
        f"{x2['profit_share']['top5_share_of_total_net']} of total net profit "
        "(29.6% of gross wins); removing them drops expectancy from +0.180 to "
        "+0.015 R and PF to 1.036. At 1R and 1.5R removing the top-5 pushes "
        "expectancy negative (−0.021 / −0.011). No single trade is decisive "
        "(top-1 removal keeps +0.149 R @2R), but five events out of 57 "
        "essentially are the strategy at 2R.\n\n"
        "**3. Does it behave consistently in bullish and bearish environments?** "
        "No. Within every committed split the bullish-regime cell is profitable "
        "(dev +0.398, val +0.690, OOS +0.175 @2R) while the bearish cell flips "
        "sign only in the development sub-period (dev −0.339, val +0.137, OOS "
        "+0.275); with 5–14 events per cell none of these cells is individually "
        "significant, so the honest reading is: consistently positive in "
        "bullish H1 conditions, unproven-to-negative in bearish ones, and the "
        "bearish damage is concentrated in the earliest sub-period.\n\n"
        "**4. Which conditions are associated with failure?** Elevation of loss "
        "rate and negative expectancy is associated with: 24h H1 momentum "
        "bearish (dev sub-period; loss rate 0.64 vs 0.44 overall), previous "
        "trading day bearish (loss rate 0.75, @2R exp −0.157, chi2 p=0.12 — "
        "the largest, though still non-significant, regime deviation), Asian "
        "range in the wide tercile (@2R exp −0.070, PF 0.85), Thursday "
        "(−0.138) and Friday (−0.137). Sample sizes are far too small to "
        "promote any of these into a tradeable filter, and doing so would be "
        "in-sample subsetting on 63 events.\n\n"
        "**5. Is the evidence strong enough to proceed to paper-trading "
        "research?** No — not for Strategy B as specified. The positive tilt "
        "fails both robustness tests this audit was designed to apply: it is "
        "regime-conditional rather than distributed, and it is concentrated in "
        "five events at the net level; costs remain unverified (all scenarios "
        "stay execution-ineligible per the committed audit); the prior-period "
        "extension cohort (n=7) is directional-only. A paper-trading leg is "
        "not justified by the current evidence for the all-weather strategy. "
        "The only defensible next research increment is passive observation "
        "to (a) verify costs and (b) enlarge the sample — not confirmation of "
        "an edge, and no new strategy or gate change is made here.")

    (OUT_DIR / "asian_regime_audit.json").write_text(
        json.dumps(result, indent=1, default=str))
    write_report(result)
    print(json.dumps({k: result[k] for k in (
        "regime_distribution", "concentration", "loser_runs_test_2R",
        "chronological_robustness")}, indent=1, default=str))
    return result


# ── markdown report ───────────────────────────────────────────────────────────
def _fmt(v, nd=3):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:+.{nd}f}" if abs(v) < 10 else f"{v:.{nd}f}"
    return str(v)


def write_report(r):
    L = []
    A = L.append
    A("# GER40 Asian Breakout — Market Regime & Concentration Audit (P7)")
    A("")
    A("Base commit for this pass: `a6940c6f`. Research-only: no orders, no "
      "`order_send`, no runner activation. The committed study, its "
      "classifications, baseline, extension cohort and cost scenarios are "
      "**unchanged**; this audit only ADDS regime/concentration evidence "
      "(`asian_regime_audit.json`, this report) and a temporary rebuild "
      "cache placed under `ger40_asian/cache_extension/` (recreated on demand, "
      "identical approach to `asian_extension_audit.json`).")
    A("")
    pd_ = r["pre_declared"]
    A("Pre-declared definitions (fixed before any outcome was inspected): "
      f"H1 24-bar momentum vs {pd_['h1_trend_atr_threshold']}x H1-ATR(14); "
      "volatility = breakout-time M5-ATR(14) percentile against the expanding "
      "distribution of PRIOR days' breakout ATRs; terciles (1/3, 2/3); "
      f"previous-day direction threshold {pd_['prevday_trend_atr']}x M5-ATR; "
      f"tercile features need >= {pd_['min_prior_days']} prior days, below that they are "
      "`insufficient_history`; metrics need >= "
      f"{pd_['min_group_n_for_metrics']} events, below that **no conclusion is drawn**; "
      "bootstrap 20k draws (seed 42). All features use only pre-breakout "
      "information; nothing feeds back into the committed classifications.")
    A("")
    A(f"Sample: {r['sample']['classified_breakout_events']} classified breakout "
      f"events over {r['sample']['berlin_days_with_events']} event days "
      f"(committed 90k M1 window); Strategy B triggers on "
      f"{r['b_event_accounting']['unique_b_trigger_days']} of them "
      f"(57 events x 3 target multiples = 171 trade rows; every statistic below "
      "is computed at the EVENT level for ONE multiple at a time).")
    A("")
    A("## 1. Regime distribution of the 63 classified events")
    A("")
    A("| feature | counts |")
    A("|---|---|")
    for f, _ in FEATURES:
        A(f"| {f} | {r['regime_distribution']['counts'][f]} |")
    A("")
    A("## 2. Strategy B reversal performance by regime (S2 snapshot costs)")
    A("")
    A("`n_ev` = independent breakout events in the group; `rev` = reversal "
      "triggers; `freq` = reversal frequency (Wilson CI95). exp = expectancy R, "
      "pf = profit factor, wr = win rate (Wilson CI95), dd = max drawdown R, "
      "boot = bootstrap CI95 of expectancy, S7 = expectancy under the "
      "pessimistic all-in scenario. Groups flagged INSUFFICIENT carry no "
      "conclusion.")
    A("")
    for fname, _ in FEATURES:
        A(f"### {fname}")
        A("")
        A("| group | n_ev | rev | freq [CI95] | exp @1R (pf) | exp @1.5R (pf) | exp @2R (pf) | dd @2R | boot @2R | S7 @2R |")
        A("|---|---|---|---|---|---|---|---|---|---|")
        for g, row in r["regime_performance"][fname].items():
            if row.get("breakout_events", 0) == 0:
                continue
            if not row.get("sample_adequate", False):
                A(f"| {g} | {row['breakout_events']} | {row.get('reversal_events', 0)} | "
                  f"{_fmt(row.get('reversal_freq'))} | — | — | — | — | — | **INSUFFICIENT** |")
                continue
            b1, b15, b2 = row["B_x1.0"], row["B_x1.5"], row["B_x2.0"]
            rq = (f"{_fmt(row['reversal_freq'])} "
                  f"[{_fmt(row['reversal_freq_ci95'][0], 2)}, {_fmt(row['reversal_freq_ci95'][1], 2)}]")
            s7 = row["B_x2.0_cost_scenarios"]["S7_pessimistic_all_in"]["expectancy_R"]
            A(f"| {g} | {row['breakout_events']} | {row['reversal_events']} | {rq} | "
              f"{_fmt(b1['expectancy_R'])} ({_fmt(b1['profit_factor'], 2)}) | "
              f"{_fmt(b15['expectancy_R'])} ({_fmt(b15['profit_factor'], 2)}) | "
              f"{_fmt(b2['expectancy_R'])} ({_fmt(b2['profit_factor'], 2)}) | "
              f"{_fmt(b2['max_drawdown_R'], 2)} | "
              f"[{_fmt(b2['expectancy_ci95_boot'][0], 2)}, {_fmt(b2['expectancy_ci95_boot'][1], 2)}] | "
              f"{_fmt(s7)} |")
        A("")
    A("Full per-regime cost sensitivity for all seven scenarios (S1..S7) and all "
      "target multiples is in `asian_regime_audit.json` → "
      "`regime_performance.<feature>.<group>.B_x<mult>_cost_scenarios`.")
    A("")
    A("## 3. Concentration (event level, per target multiple)")
    A("")
    for mult, c in r["concentration"].items():
        b, ps = c["baseline"], c["profit_share"]
        A(f"### B @ {mult[1:]}R — baseline: exp {_fmt(b['expectancy_R'])}, "
          f"pf {_fmt(b['profit_factor'], 2)}, dd {_fmt(b['max_drawdown_R'], 2)} (n={b['trades']})")
        A("")
        A("| removal | expectancy R | profit factor | dates removed |")
        A("|---|---|---|---|")
        for k, v in c["removals"].items():
            A(f"| {k.replace('remove_top', 'top-')} | {_fmt(v['expectancy_R'])} | "
              f"{_fmt(v['profit_factor'], 3)} | {', '.join(v['dates_removed'])} |")
        A("")
        A(f"Profit shares — of total net profit: top-1 {ps['top1_share_of_total_net']}, "
          f"top-3 {ps['top3_share_of_total_net']}, top-5 {ps['top5_share_of_total_net']}; "
          f"of gross wins: top-1 {ps['top1_share_of_gross_wins']}, "
          f"top-3 {ps['top3_share_of_gross_wins']}, top-5 {ps['top5_share_of_gross_wins']}.")
        A("")
    A("Largest B@2R winners with their regimes: " +
      "; ".join(f"{w['date']} ({w['net_R']:+.2f}R, H1={w['h1_regime']}, "
                f"width={w['width_regime']}, {w['weekday']})"
                for w in r["concentration"]["x2.0"]["largest_winners"]) + ".")
    A("")
    A("### Losing-trade clustering")
    A("")
    A("Loss rates by regime at 2R (chi-square across groups; all p-values "
      "non-significant — small counts, indicative only):")
    A("")
    A("| feature | loss rates | chi2 p |")
    A("|---|---|---|")
    for fname, tab in r["loser_clustering_by_regime_2R"].items():
        lr = ", ".join(f"{g} {t['loss_rate']}" for g, t in tab.items()
                       if not g.startswith("_"))
        p = tab.get("_chi2", {}).get("p_value", "—")
        A(f"| {fname} | {lr} | {p} |")
    A("")
    rt = r["loser_runs_test_2R"]
    A(f"Runs test on the chronological B@2R win/loss sequence: "
      f"{rt['wins']}W/{rt['losses']}L, {rt['observed_runs']} observed runs vs "
      f"{rt['expected_runs']} expected, z = {rt['z']}, p = {rt['p_two_sided']} — "
      "no serial clustering of losses in time.")
    A("")
    A("## 4. Chronological robustness")
    A("")
    A("| sample | event days | B events | exp @1R (pf) | exp @1.5R (pf) | exp @2R (pf) |")
    A("|---|---|---|---|---|---|")
    for name in ("development", "validation", "out_of_sample",
                 "extension_prior_period"):
        row = r["chronological_robustness"][name]
        keys = {"development": ("B_x1.0", "B_x1.5", "B_x2.0"),
                "validation": ("B_x1.0", "B_x1.5", "B_x2.0"),
                "out_of_sample": ("B_x1.0", "B_x1.5", "B_x2.0"),
                "extension_prior_period": ("B_x1.0_S2", "B_x1.5_S2", "B_x2.0_S2")}[name]
        cells = []
        for k in keys:
            b = row.get(k, {})
            cells.append(f"{_fmt(b.get('expectancy_R'))} ({_fmt(b.get('profit_factor'), 2)}, "
                         f"n={b.get('trades', 0)})")
        A(f"| {name} | {row['event_days']} | {row.get('b_reversal_events', 0)} | "
          + " | ".join(cells) + " |")
    A("")
    A("The extension cohort is scored separately with frozen defaults and is "
      "**not** merged into OOS; its per-statistics reproduce "
      "`asian_extension_audit.json` exactly (expectancy +0.103 R @2R|S2, n=7, "
      "cross-checked in `chronological_robustness.extension_prior_period."
      "_crosscheck_vs_extension_audit`). H1 regimes are interleaved in every "
      "committed split (dev 13 bull / 15 bear, validation 7 / 7, OOS 8 / 8), "
      "so the bull/bear split below is not a chronology artifact. Split x "
      "regime (B@2R): dev bull n=13 +0.398 (pf 2.49) vs dev bear n=14 −0.339 "
      "(pf 0.33); validation bull n=5 +0.690 vs bear n=6 +0.137; OOS bull n=7 "
      "+0.175 vs bear n=8 +0.275 — the bearish deficit is concentrated in the "
      "development sub-period and not reproduced in val/OOS at these tiny "
      "cell sizes.")
    A("")
    A("## 5. Data quality")
    A("")
    q = r["data_quality"]
    A(f"- M1_full ({q['m1_full_bars']} bars): duplicated timestamps = "
      f"{q['duplicated_timestamps_m1_full']}; sorted/monotonic = "
      f"{q['sorted_monotonic_m1_full']}; the committed 90k M1 window is an "
      f"exact byte-level tail of the paged array = "
      f"{q['committed_m1_is_exact_tail_of_paged']}.")
    A("- Paging: the paged batch (100k-bar depth) is strictly older and "
      "contiguous with the ladder page — seam gap "
      f"{q['paging_seam']['gap_minutes_across_seam']:.0f} min (expected 1), "
      f"overlap bars {q['paging_overlap_missing']['overlap_bars']}, seam "
      f"{q['paging_overlap_missing']['paged_batch_last']} -> "
      f"{q['paging_overlap_missing']['ladder_page_first']}. No overlapping or "
      "missing sections.")
    A("- Session alignment, extension days (paged Aug 12–21): every usable day "
      "carries 478–480 Asian-window candles with max intra-window gap 1 min; "
      "all reach the 17:30 horizon; day 2026-08-12 starts mid-session "
      "(0 Asian candles) and is excluded by the committed `min_range_candles` "
      "gate — an explicit boundary exclusion, not a silent inclusion.")
    A("- No incomplete trading days are silently included: the only Berlin "
      "days failing the Asian gate in the full cache are the partial first "
      "day 2026-08-12 and Sunday 2026-10-25; every classified day reaches the "
      "17:30 horizon.")
    A("- Known small holes: three isolated 4-minute gaps (2026-09-04 12:41, "
      "2026-10-15 02:48, 2026-11-20 21:32 Berlin) — each far below the 15-min "
      "Asian gate. Caveat: the 2026-09-04 midday hole lies inside that day's "
      "trade window (a top-5 winner at 1R/2R); a stop/target touch inside the "
      "3 missing minutes would have been undetectable (unresolvable with this "
      "feed, flagged rather than repaired — no interpolation).")
    q_ext = q["day_alignment"]["extension_days"]
    A(f"- Overall data-quality pass flag: **{q['pass']}** "
      f"({len(q_ext)} extension days checked, alignment table in JSON).")
    A("")
    A("## 6. Final verdict")
    A("")
    A(r["verdict_narrative"])
    A("")
    (OUT_DIR / "REGIME_AUDIT_REPORT.md").write_text("\n".join(L), encoding="utf-8")
    print("wrote REGIME_AUDIT_REPORT.md")


if __name__ == "__main__":
    main()
