"""GER40 ORB — M5 ATR completion-time alignment correction & regression audit.

Research-only continuation of the ORB family. Does NOT change strategy rules,
parameters, thresholds, execution assumptions, the imported dataset, the Asian
breakout study, or any existing baseline. Sends no orders; activates no runner.

What the pre-correction pipeline did (defect, from the integrity audit):
    atr_at(m5, ts) selected the last M5 candle whose OPEN stamp <= the decision
    minute. Because a candle stamped T covers [T, T+5min) UTC and is only
    complete at T+5min, every decision strictly inside the candle read a
    STILL-FORMING ATR (its final H/L/C, up to 4 minutes of future data;
    ~79.8% of trading-window minutes; mean ATR error 3.4%).

What this correction does:
    - ger40_orb_research.py now timestamps every M5 candle with its completion
      time (open + 5 min, absolute UTC; DST-safe) and atr_at() selects only
      candles whose completion <= the decision minute. This is timestamp-based
      completion logic, not an arbitrary row shift. atr_at(legacy=True)
      reproduces the pre-correction selection for auditing.
    - The corrected pipeline is rerun here twice (determinism check) from the
      identical candle-store data used by the validated pre-correction run.
    - The pre-correction baseline (stored run + in-process legacy rerun) is
      preserved and used ONLY for comparison.

Outputs (separate versioned directory; original results untouched):
    data/bench/ger40_orb/atr_correction/corrected_results.json        (summary + evidence)
    data/bench/ger40_orb/atr_correction/corrected_orb_results_full.json (full pipeline)
    data/bench/ger40_orb/atr_correction/ATR_ALIGNMENT_REPORT.md
"""
import hashlib
import importlib.util
import json
import sqlite3
import warnings
from datetime import timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

# pandas-internal deprecation noise (Timedelta on the pinned 2.2.3 / numpy combo)
warnings.filterwarnings("ignore", message="The 'generic' unit for NumPy timedelta")

BACKEND = Path(__file__).resolve().parents[1]
STUDY = BACKEND / "tests" / "ger40_orb_research.py"
DB = BACKEND / "data" / "local.db"
GER40_DIR = BACKEND / "data" / "bench" / "ger40_orb"
RUN_ID = "Germany_40_20261122_174838_ef29a0"
BASELINE_JSON = GER40_DIR / "runs" / RUN_ID / "orb_results.json"
OUT_DIR = GER40_DIR / "atr_correction"
SOURCE_CSV = Path(r"C:\Users\win\Downloads\deuidxeur-m1-bid-2024-11-22-2026-11-22.csv")
TZ = ZoneInfo("Europe/Berlin")
NS_MIN = 60 * 1_000_000_000
M5_BAR_MIN = 5

RUN_INFO = {
    "purpose": "M5 ATR look-ahead (completion-time alignment) correction for the "
               "GER40 ORB research",
    "pre_correction_baseline_run": RUN_ID,
    "pre_correction_baseline_artifacts":
        "data/bench/ger40_orb/runs/" + RUN_ID + "/ (left unmodified)",
    "correction_scope": "atr_at() selection semantics only (completed-candle ATR); no "
                        "strategy rule, parameter, threshold, cost or execution "
                        "assumption changed",
}


def jdump(name, obj):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(obj, indent=1, default=str) + "\n",
                                encoding="utf-8")
    print("written:", name)


# ── data (identical path to the validated pre-correction run) ─────────────────
def load_candles():
    con = sqlite3.connect(DB)
    df = pd.read_sql(
        "select ts, open, high, low, close, volume from candles "
        "where symbol='Germany 40' and timeframe=60 order by ts", con)
    con.close()
    tsu = pd.to_datetime(df["ts"]).dt.tz_localize("UTC")
    epoch = pd.Timestamp("1970-01-01", tz="UTC")
    df["ts_utc"] = tsu
    df["epoch"] = (tsu - epoch).dt.total_seconds().astype("int64")
    df["bt"] = tsu.dt.tz_convert(TZ)
    df["mod"] = df["bt"].dt.hour * 60 + df["bt"].dt.minute
    df["date"] = df["bt"].dt.date
    return df


def records_from_csv():
    """Recreate the M1 records exactly the way the route imported the source CSV."""
    src = pd.read_csv(SOURCE_CSV)
    src.columns = ["ts_ms", "open", "high", "low", "close", "volume"]
    return pd.DataFrame({
        "ts": pd.to_datetime(src["ts_ms"], unit="ms", utc=True),
        "open": src["open"].astype(float), "high": src["high"].astype(float),
        "low": src["low"].astype(float), "close": src["close"].astype(float),
        "volume": src["volume"].astype(float)})


def fingerprint_records(recs):
    """Cheap content fingerprint (timestamps + OHLC as raw bytes)."""
    ts_ns = recs["ts"].astype("int64").to_numpy()
    flat = np.concatenate([ts_ns] + [recs[c].to_numpy(float)
                                     for c in ("open", "high", "low", "close")])
    return hashlib.sha256(np.ascontiguousarray(flat).tobytes()).hexdigest()


def m5_resample(recs):
    """M5 frame exactly as the validated run built it (epoch-second `time` table),
    plus a completion stamp (open + 5 min, absolute UTC)."""
    recs = recs.rename(columns={"ts": "time"}) if "ts" in recs.columns else recs
    d = recs.copy()
    d = d.drop_duplicates(subset="time").sort_values("time").reset_index(drop=True)
    g = d.groupby(d["time"] // 300 * 300, sort=True).agg(
        open=("open", "first"), high=("high", "max"), low=("low", "min"),
        close=("close", "last"), tick_volume=("tick_volume", "sum"), n_sub=("close", "size"),
    ).reset_index().rename(columns={"time": "time"})
    prev = g["close"].shift(1)
    tr = pd.concat([g["high"] - g["low"], (g["high"] - prev).abs(),
                    (g["low"] - prev).abs()], axis=1).max(axis=1)
    g["atr"] = tr.rolling(14).mean()
    g["ts_utc"] = pd.to_datetime(g["time"], unit="s", utc=True).astype("datetime64[ns, UTC]")
    g["bt"] = g["ts_utc"].dt.tz_convert(TZ)
    g["comp"] = g["ts_utc"] + pd.Timedelta(minutes=M5_BAR_MIN)   # completion, absolute UTC
    return g.dropna(subset=["atr"]).reset_index(drop=True)


# ── pipeline harness ──────────────────────────────────────────────────────────
def build_harness():
    """study module with loaders patched to the candle store exactly like the
    validated pre-correction run (integrity audit: bit-exact reproduction)."""
    recs = load_candles()
    records = [(int(r.ts_utc.replace(tzinfo=timezone.utc).timestamp()),
                float(r.open), float(r.high), float(r.low), float(r.close), float(r.volume))
               for r in recs.itertuples()]

    def m1_loader():
        d = pd.DataFrame(records, columns=["time", "open", "high", "low", "close",
                                           "tick_volume"])
        d = d.drop_duplicates(subset="time").sort_values("time").reset_index(drop=True)
        d["ts"] = pd.to_datetime(d["time"], unit="s", utc=True).astype("datetime64[ns, UTC]")
        d["bt"] = d["ts"].dt.tz_convert(TZ)
        d["mod"] = d["bt"].dt.hour * 60 + d["bt"].dt.minute
        d["date"] = d["bt"].dt.date
        return d, 0

    def m5_loader():
        return m5_resample(pd.DataFrame(records, columns=["time", "open", "high", "low",
                                                          "close", "tick_volume"]))

    spec_ = importlib.util.spec_from_file_location("ger40_orb_alignment_study", STUDY)
    study = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(study)
    study.EXCLUDE_DATE = None                       # identical to baseline route run
    study.SYMBOL = "Germany 40"
    study.load_m1 = m1_loader
    study.load_m5_atr = m5_loader
    return study


def run_pipeline(study, legacy):
    if not legacy:
        return study.build_results(), "corrected (completed-candle ATR)"
    corrected = study.__dict__["atr_at"]

    def legacy_atr(m5, ts, legacy_flag=True):       # noqa: ARG001 (kept 2-arg callers)
        return corrected(m5, ts, legacy=True)

    study.atr_at = legacy_atr
    try:
        return study.build_results(), "legacy pre-correction (forming-candle ATR)"
    finally:
        study.atr_at = corrected


# ── metric trees and diffs ────────────────────────────────────────────────────
METRIC_FIELDS = ("events", "trades", "win_rate", "win_rate_ci95", "expectancy_R",
                 "expectancy_R_ci95", "profit_factor", "max_drawdown_R",
                 "avg_win_R", "avg_loss_R", "mfe_R_median", "mae_R_median")


def metric_tree(res):
    out = {}
    for fam, prefix in (("experiments", "exp"), ("secondary_experiments", "sec")):
        for k, v in res.get(fam, {}).items():
            for ck, grp in v["metrics"].items():
                for mk, m in grp.items():
                    if mk == "_reconciliation":
                        continue
                    out[f"{prefix}::{k}::{ck}::{mk}"] = {f: m.get(f) for f in METRIC_FIELDS}
            out[f"{prefix}::{k}::cost_sensitivity"] = v.get("cost_sensitivity_headline_1.5R")
            if k == "S1_baseline":
                out[f"{prefix}::{k}::buffer_sensitivity"] = v.get("dev_only_buffer_sensitivity")
    out["comparison_table"] = res["comparison_table"]
    return out


def diff_metric_trees(base, corr):
    diffs = {}
    for key in sorted(set(base) | set(corr)):
        if key not in base:
            diffs[key] = {"change": "added", "after": corr[key]}
        elif key not in corr:
            diffs[key] = {"change": "removed", "before": base[key]}
        elif base[key] != corr[key]:
            diffs[key] = {"change": "changed", "before": base[key], "after": corr[key]}
    return diffs


ATR_FEATURES = {"atr_m5_at_signal", "or_width_atr", "breakout_range_atr",
                "dist_beyond_or_atr", "retest_minutes_after_breakout",
                "dist_vwap_at_breakout_atr", "dist_poc_atr", "range_to_atr",
                "dist_beyond_atr", "exhaustion_classification", "exhaustion_thresholds",
                "atr_regime_ratio_5d"}


def diff_events(base_events, corr_events):
    bm = {e["date"]: e for e in base_events}
    cm = {e["date"]: e for e in corr_events}
    field_changes = {d: sorted(k for k in set(bm[d]) | set(cm[d])
                               if bm[d].get(k) != cm[d].get(k))
                     for d in set(bm) & set(cm)}
    all_fields = sorted({f for fs in field_changes.values() for f in fs})
    return {
        "added_event_dates": sorted(set(cm) - set(bm)),
        "removed_event_dates": sorted(set(bm) - set(cm)),
        "traded_flip_dates": {d: {"before": bool(bm[d].get("traded")),
                                  "after": bool(cm[d].get("traded"))}
                              for d in set(bm) & set(cm)
                              if bool(bm[d].get("traded")) != bool(cm[d].get("traded"))},
        "n_events_before": len(bm), "n_events_after": len(cm),
        "changed_fields_over_common_dates":
            {f: [d for d, fs in field_changes.items() if f in fs] for f in all_fields},
        "non_atr_field_changes": {
            f: {d: [bm[d].get(f), cm[d].get(f)]
                for d, fs in field_changes.items() if f in fs and f not in ATR_FEATURES}
            for f in all_fields if f not in ATR_FEATURES},
    }


def s5_classification_map(res):
    out = {}
    for k in ("S5_momentum_continuation", "S5_exhaustion_reversal"):
        for e in res["experiments"].get(k, {}).get("events", []):
            cls = e.get("exhaustion_classification") or e.get("status")
            out.setdefault(e["date"], {})[k] = cls
    return out


def headline_table(base, corr):
    rows = []
    for fam, prefix in (("experiments", "exp"), ("secondary_experiments", "sec")):
        for k in sorted(set(base.get(fam, {})) | set(corr.get(fam, {}))):
            b = base.get(fam, {}).get(k)
            c = corr.get(fam, {}).get(k)
            row = {"experiment": k, "family": prefix}
            for ck in ("all", "development", "validation", "out_of_sample"):
                for mk in ("x1", "x1.5", "x2"):
                    mb = (b or {}).get("metrics", {}).get(ck, {}).get(mk, {})
                    mc = (c or {}).get("metrics", {}).get(ck, {}).get(mk, {})
                    for f in ("trades", "expectancy_R", "profit_factor", "max_drawdown_R"):
                        vb, vc = mb.get(f), mc.get(f)
                        row[f"{ck}.{mk}.{f}"] = [vb, vc,
                                                 (None if vb is None or vc is None
                                                  else round(vc - vb, 3))]
            csb = {r["scenario"]: r["expectancy_R_out_of_sample"]
                   for r in (b or {}).get("cost_sensitivity_headline_1.5R", [])}
            csc = {r["scenario"]: r["expectancy_R_out_of_sample"]
                   for r in (c or {}).get("cost_sensitivity_headline_1.5R", [])}
            row["cost_sensitivity_oos"] = {
                s: [csb.get(s), csc.get(s),
                    (None if csb.get(s) is None or csc.get(s) is None
                     else round(csc[s] - csb[s], 3))]
                for s in sorted(set(csb) | set(csc))}
            nb = (b or {}).get("metrics", {}).get("out_of_sample", {}).get("x1.5", {})
            nc = (c or {}).get("metrics", {}).get("out_of_sample", {}).get("x1.5", {})
            eb, ec = nb.get("expectancy_R"), nc.get("expectancy_R")
            row["oos_direction"] = ("unchanged" if eb is None or ec is None or eb == ec
                                    else ("favoured_by_correction" if ec > eb
                                          else "disadvantaged_by_correction"))
            rows.append(row)
    return rows


# ── section 1: completion semantics verified on the real data ─────────────────
def decision_indexes(days, ok_dates, lo_bel=540, hi_bel=1050):
    """Decision minutes inside the trading window, as absolute ns and their Day."""
    for dt in ok_dates:
        d = days[dt]
        idxs = np.flatnonzero((d.mod >= lo_bel) & (d.mod <= hi_bel))
        yield dt, d, idxs, d.ts[idxs]


def m5_slot_ns_minutes(stamps_ns):
    """5-minute slot index for epoch-ns stamps."""
    return stamps_ns // (M5_BAR_MIN * NS_MIN)


def verify_semantics(m5, m1_records, ok_dates, days):
    checks = {
        "m5_rows": int(len(m5)),
        "stamps_on_300s_grid":
            bool((m5["ts_utc"].astype("int64") % (M5_BAR_MIN * NS_MIN) == 0).all()),
        "stamps_unique": bool(m5["ts_utc"].is_unique),
        "stamps_sorted": bool(m5["ts_utc"].is_monotonic_increasing),
    }
    # Open-time (not close-time) semantics evidence: for every qualifying day the
    # FIRST M5 stamp equals the FIRST M1 minute of the session. Under close-time
    # stamping the first stamp would sit 4 minutes after the session start.
    first_m5 = m5.copy()
    first_m5["d"] = first_m5["bt"].dt.date
    fs = first_m5.groupby("d")["ts_utc"].min()
    mism = []
    for dt, d, _, _ in decision_indexes(days, ok_dates):
        j0 = 0
        if dt in fs.index and fs[dt] != pd.Timestamp(int(d.ts[j0]), tz="UTC"):
            mism.append(str(dt))
    checks["session_first_m5_stamp_equals_first_m1_minute"] = len(mism) == 0
    checks["session_first_stamp_mismatch_days"] = mism[:10]
    checks["interpretation"] = ("M5 stamp T is the bar OPEN time; the bar covers "
                                "[T, T+5min) UTC and is complete at T+5min (absolute)")
    # completion mapping is absolute-time correct (DST-safe by construction)
    checks["completion_minus_open_5min_all_bars"] = bool(
        ((m5["comp"].astype("int64") - m5["ts_utc"].astype("int64"))
         == M5_BAR_MIN * NS_MIN).all())

    comp_ns = m5["comp"].astype("int64").to_numpy()
    open_ns = m5["ts_utc"].astype("int64").to_numpy()
    n_dec = n_no_completed = 0
    n_change = n_legacy_forming = 0
    violation_days = []
    sel_all = []
    for dt, d, idxs, dec_ns in decision_indexes(days, ok_dates):
        sel = np.searchsorted(comp_ns, dec_ns, side="right") - 1
        if (sel < 0).any():
            n_no_completed += int((sel < 0).sum())
            violation_days.append(str(dt))
        okm = sel >= 0
        n_dec += len(dec_ns)
        # legacy (pre-correction) selection: last bar with open <= ts
        leg = np.searchsorted(open_ns, dec_ns, side="right") - 1
        n_change += int((sel[okm] != leg[okm]).sum())
        n_legacy_forming += int(((dec_ns[okm] - open_ns[leg[okm]]) < M5_BAR_MIN * NS_MIN
                                 - 1).sum())
        sel_all.append(sel[okm])
    sel_all = np.concatenate(sel_all) if sel_all else np.array([], dtype=int)
    checks["decision_minutes_checked_trading_window"] = n_dec
    checks["decision_minutes_selecting_incomplete_bar_after_fix"] = n_no_completed
    checks["violation_days"] = violation_days[:10]
    checks["decision_minutes_reselecting_vs_legacy"] = n_change
    checks["decision_minutes_reselecting_fraction"] = round(n_change / max(1, n_dec), 4)
    checks["decision_minutes_legacy_selected_forming_bar"] = n_legacy_forming
    # partial M5 bars among selections = data truncation caveat, NOT look-ahead
    slots = m5_slot_ns_minutes(open_ns)
    slot_counts = m1_records.groupby(
        m5_slot_ns_minutes(m1_records["ts"].astype("int64").to_numpy())).size()
    sub = slot_counts.reindex(slots[sel_all]).fillna(0).to_numpy()
    checks["atr_selections_total"] = int(len(sel_all))
    checks["atr_selections_from_partial_m5_bars"] = int((sub < 5).sum())
    checks["partial_bar_note"] = ("partial M5 bars have <5 underlying M1 bars (session "
                                  "edge/maintenance gap); used only AFTER nominal "
                                  "completion, so a truncation caveat, not a look-ahead")
    return checks


# ── section 2: regression tests ───────────────────────────────────────────────
def synth_atr_frame():
    base = pd.Timestamp("2025-03-28 08:00:00", tz="UTC")   # Friday 09:00 Berlin (CET)
    df = pd.DataFrame({"ts_utc": [base, base + pd.Timedelta(minutes=5),
                                  base + pd.Timedelta(minutes=10)]})
    df["bt"] = df["ts_utc"].dt.tz_convert(TZ)
    df["comp"] = df["ts_utc"] + pd.Timedelta(minutes=5)
    df["atr"] = [11.0, 12.0, 13.0]
    return df


def synthetic_tests(study):
    m5 = synth_atr_frame()
    res = []

    def t(name, val, expect, note=None):
        entry = {"name": name, "passed": val == expect, "got": val, "expected": expect}
        if note:
            entry["note"] = note
        res.append(entry)

    # candle 3 (last) opens 08:10 UTC and completes 08:15 UTC.
    t("atr_at_start_of_m5_candle_selects_prior_completed",
      study.atr_at(m5, pd.Timestamp("2025-03-28 08:10:00", tz="UTC")), 12.0,
      "decision at stamp T of a candle -> prior COMPLETED candle")
    t("atr_at_mid_formation_selects_prior_completed",
      study.atr_at(m5, pd.Timestamp("2025-03-28 08:12:00", tz="UTC")), 12.0,
      "decision strictly inside a candle -> prior completed")
    t("atr_at_immediately_before_completion_selects_prior",
      study.atr_at(m5, pd.Timestamp("2025-03-28 08:14:59", tz="UTC")), 12.0,
      "still inside the candle (completes 08:15) -> prior completed")
    t("atr_at_completion_minute_selects_the_candle",
      study.atr_at(m5, pd.Timestamp("2025-03-28 08:15:00", tz="UTC")), 13.0,
      "first eligible decision AFTER completion sees the candle's final ATR")
    t("atr_at_after_completion_phase_stable",
      study.atr_at(m5, pd.Timestamp("2025-03-28 08:16:00", tz="UTC")), 13.0)
    t("legacy_selection_mid_formation_read_forming_atr",
      study.atr_at(m5, pd.Timestamp("2025-03-28 08:12:00", tz="UTC"), legacy=True), 13.0,
      "pre-correction behaviour (the documented defect): forming candle exposed")
    # session boundary: a decision in the next session still selects the last
    # COMPLETED candle of the previous session (absolute time), never a forming one
    t("atr_across_session_boundary_selects_last_completed",
      study.atr_at(m5, pd.Timestamp("2025-03-28 08:30:00", tz="UTC")), 13.0)
    # DST/tz: the same instant expressed in Berlin (CET) or UTC must give the
    # same bar; completion is compared in absolute time, not wall-clock
    t("dst_same_instant_different_tz_selects_same_bar",
      study.atr_at(m5, pd.Timestamp("2025-03-28 09:05:00", tz=TZ)), 11.0,
      "09:05 Berlin CET == 08:05 UTC == completion of the 08:00-08:05 candle; the "
      "last COMPLETED candle is the 08:00 one (ATR 11), the 08:10 candle only "
      "opened; identical to the UTC expression of the same instant")
    # purity: atr_at must not mutate the frame
    before = m5.copy(deep=True)
    study.atr_at(m5, pd.Timestamp("2025-03-28 08:16:00", tz="UTC"))
    res.append({"name": "atr_at_does_not_mutate_m5_frame",
                "passed": bool(m5.equals(before))})
    return res


def data_driven_tests(study, m5, days, ok_dates):
    res = []
    comp_ns = m5["comp"].astype("int64").to_numpy()
    open_ns = m5["ts_utc"].astype("int64").to_numpy()
    atr_arr = m5["atr"].to_numpy(float)

    # (a) every trading-window decision minute selects a COMPLETED candle
    bad, changed, n_dec = [], 0, 0
    for dt, d, _, dec_ns in decision_indexes(days, ok_dates):
        sel = np.searchsorted(comp_ns, dec_ns, side="right") - 1
        if (sel < 0).any() or (comp_ns[sel] > dec_ns).any():
            bad.append(str(dt))
            continue
        n_dec += len(dec_ns)
        leg = np.searchsorted(open_ns, dec_ns, side="right") - 1
        changed += int((sel != leg).sum())
    res.append({"name": "all_decision_minutes_select_completed_m5_candle",
                "passed": len(bad) == 0, "detail": {"violating_days": bad[:10]}})
    res.append({"name": "decision_minutes_whose_selection_changed_vs_legacy",
                "passed": True,
                "detail": {"count": changed, "fraction_of_decision_minutes":
                           round(changed / max(1, n_dec), 4)}})

    # (b) first eligible minute after completion sees the candle; one minute
    # earlier it cannot
    k = 1000                                        # arbitrary interior candle
    ts_comp = comp_ns[k]
    val_exact = study.atr_at(m5, pd.Timestamp(int(ts_comp), tz="UTC"))
    res.append({"name": "first_post_completion_minute_accesses_candle",
                "passed": val_exact == float(atr_arr[k]),
                "detail": {"at_utc": str(pd.Timestamp(int(ts_comp), tz="UTC")),
                           "got": val_exact, "expected": float(atr_arr[k])}})
    val_before = study.atr_at(m5, pd.Timestamp(ts_comp - NS_MIN, tz="UTC"))
    res.append({"name": "minute_before_completion_cannot_access_candle",
                "passed": val_before != float(atr_arr[k]),
                "detail": {"at_utc": str(pd.Timestamp(ts_comp - NS_MIN, tz="UTC")),
                           "got": val_before, "forming_candle_atr_withheld":
                           float(atr_arr[k])}})

    # (c) DST transitions: first qualifying day after each 2025 change
    for label, day_from in (("CEST_start_2025-03-30", "2025-03-31"),
                            ("CET_start_2025-10-26", "2025-10-27")):
        dt = next(x for x in ok_dates if str(x) >= day_from)
        d = days[dt]
        kx = int(np.flatnonzero(d.mod >= 540)[0])
        sel = int(np.searchsorted(comp_ns, int(d.ts[kx]), side="right") - 1)
        nxt_ok = sel + 1 < len(comp_ns)
        okk = comp_ns[sel] <= int(d.ts[kx]) and (
            not nxt_ok or int(d.ts[kx]) <= comp_ns[sel + 1])
        res.append({"name": f"dst_{label}_first_decision_uses_completed_atr",
                    "passed": bool(okk),
                    "detail": {"decision_utc": str(pd.Timestamp(int(d.ts[kx]), tz="UTC")),
                               "bar_stamp_utc": str(m5["ts_utc"].iloc[sel]),
                               "bar_comp_utc": str(m5["comp"].iloc[sel])}})

    # (d) session boundary on real data: first decision minute of the day
    dt = ok_dates[1]
    d = days[dt]
    kx = int(np.flatnonzero(d.mod >= 540)[0])
    sel = int(np.searchsorted(comp_ns, int(d.ts[kx]), side="right") - 1)
    res.append({"name": "session_boundary_first_decision_selects_completed_bar",
                "passed": comp_ns[sel] <= int(d.ts[kx]),
                "detail": {"day": str(dt), "decision_utc":
                           str(pd.Timestamp(int(d.ts[kx]), tz="UTC").tz_convert("UTC")),
                           "selected_bar_comp_utc": str(m5["comp"].iloc[sel])}})
    return res


def dst_wallclock_test(study, m5, days, ok_dates):
    """Berlin wall-clock 09:00 exists once per trading day; its absolute instant
    shifts by 1 h across the DST change — the completed-ATR rule must follow
    absolute time on both sides."""
    out = []
    for day_from, label in (("2025-03-24", "week_before_cest"),
                            ("2025-04-01", "week_after_cest")):
        dt = next(x for x in ok_dates if str(x) >= day_from)
        d = days[dt]
        kx = int(np.flatnonzero(d.mod >= 540)[0])
        dec_utc = pd.Timestamp(int(d.ts[kx]), tz="UTC")
        val = study.atr_at(m5, dec_utc.tz_convert(TZ))     # decision in Berlin tz
        val_utc = study.atr_at(m5, dec_utc)                # same instant in UTC
        out.append({"name": f"dst_absolute_time_{label}", "day": str(dt),
                    "decision_utc_hour": dec_utc.hour,
                    "same_across_tz_expression": val == val_utc, "passed": val == val_utc})
    return out


# ── section 5: unaffected-calculation verification ────────────────────────────
ABS_PRESERVE = ["or_high", "or_low", "or_mid", "or_width_pts", "breakout_ts",
                "breakout_direction", "breakout_candle_body", "breakout_candle_wick",
                "breakout_candle_range", "dist_beyond_or_pts", "vwap_anchor",
                "dist_vwap_at_breakout_pts", "vwap_at_test", "test_candle_body_ratio",
                "test_candle_wick", "asian_poc", "asian_vah", "asian_val",
                "or_session_poc", "prev_day_poc", "prev_day_vah", "prev_day_val",
                "dist_poc_pts", "dist_vah_pts", "dist_val_pts", "sweep_extreme",
                "sweep_confirmed_any", "sweep_detail", "reversal_direction"]


def verify_unaffected(base, corr, s5_flip_dates):
    out = {}
    dq_b, dq_c = base["data_quality"], corr["data_quality"]
    out["cohort_boundaries_unchanged"] = {
        "days_total": [dq_b["days_total"], dq_c["days_total"]],
        "days_qualifying_primary": [dq_b["days_qualifying_primary"],
                                    dq_c["days_qualifying_primary"]],
        "skipped_days_primary_equal":
            dq_b["skipped_days_primary"] == dq_c["skipped_days_primary"],
        "m1_unique_bars_unchanged":
            dq_b["m1_unique_bars"] == dq_c["m1_unique_bars"],
        "m1_span_unchanged": dq_b["m1_span"] == dq_c["m1_span"],
        "candle_count_distribution_unchanged":
            dq_b["candle_count_distribution"] == dq_c["candle_count_distribution"],
    }
    vpair = {}
    for fam in ("experiments", "secondary_experiments"):
        for k in sorted(set(base.get(fam, {})) | set(corr.get(fam, {}))):
            b = base.get(fam, {}).get(k, {}).get("events", [])
            c = corr.get(fam, {}).get(k, {}).get("events", [])
            bm = {e["date"]: e for e in b}
            cm = {e["date"]: e for e in c}
            diffs = {}
            for dd in sorted(set(bm) & set(cm)):
                if str(dd) in s5_flip_dates and k.startswith("S5"):
                    continue          # eligibility flips remove/collapse the stub event
                for f in ABS_PRESERVE:
                    if bm[dd].get(f) != cm[dd].get(f):
                        diffs.setdefault(f, []).append(dd)
            if diffs:
                vpair[f"{fam}.{k}"] = diffs
    out["vwav_volume_profile_or_sweep_absolute_fields_unchanged"] = {
        "checked_fields": ABS_PRESERVE, "violating_variants": vpair,
        "passed": len(vpair) == 0,
        "exempted_dates": sorted(s5_flip_dates),
        "exemption_note": "S5 stub events on classification-flip dates are a "
                          "consequence of the corrected eligibility, not an "
                          "unrelated field change",
        "note": "absolute VWAP / volume-profile / OR / sweep fields on common events "
                "are bit-identical; only ATR-scaled features can differ"}
    out["provenance_unchanged"] = {
        "m1_source": "candle store 'Germany 40'/timeframe 60 — identical to the "
                     "validated pre-correction run",
        "source_csv": SOURCE_CSV.name,
        "meta_symbol": [base["meta"]["symbol"], corr["meta"]["symbol"]],
        "meta_cost_model_unchanged": base["meta"]["cost_model"] == corr["meta"]["cost_model"],
        "meta_risk_model_unchanged":
            base["meta"]["risk_model"] == corr["meta"]["risk_model"],
        "meta_splits_unchanged": base["meta"]["splits"] == corr["meta"]["splits"],
    }
    return out


def verify_m1_unchanged(recs):
    out = {"store_rows": int(len(recs))}
    try:
        csv_rec = records_from_csv()
        csv_rec = csv_rec[["ts", "open", "high", "low", "close"]] \
            .sort_values("ts").reset_index(drop=True)
        store = recs[["ts_utc", "open", "high", "low", "close"]] \
            .rename(columns={"ts_utc": "ts"}).sort_values("ts").reset_index(drop=True)
        csv_rec = csv_rec.sort_values("ts").reset_index(drop=True)
        out["csv_rows_unique"] = int(len(csv_rec))
        out["fingerprints_equal"] = (fingerprint_records(csv_rec)
                                     == fingerprint_records(store))
        out["store_fingerprint"] = fingerprint_records(store)
    except FileNotFoundError:
        out["fingerprints_equal"] = None
        out["store_fingerprint"] = fingerprint_records(recs[["ts_utc", "open", "high",
                                                             "low", "close"]]
            .rename(columns={"ts_utc": "ts"}))
        out["note"] = "source CSV unavailable; store fingerprint recorded for the record"
    return out


# ── main ──────────────────────────────────────────────────────────────────────
def main():
    print("loading candle store ...")
    recs = load_candles()
    study = build_harness()

    m5 = study.load_m5_atr()
    m5["d"] = m5["bt"].dt.date
    med = m5.groupby("d")["atr"].median()
    m5_day = {"map": {k: float(v) for k, v in med.items()}, "dates": sorted(med.index)}
    m1, _ = study.load_m1()
    days = study.build_days(m1, m5_day)
    spec = study.PARAMS["or_variants"]["or15_0900"]
    ok_dates = sorted(dt for dt in days
                      if study.qualify_day(days[dt], spec["or_start"], spec["or_end"],
                                           spec["win_end"])[0])
    print(f"days={len(days)} qualifying={len(ok_dates)} m5_rows={len(m5)}")

    print("semantics verification ...")
    semantics = verify_semantics(m5, m1, ok_dates, days)
    print("regression tests (synthetic + data-driven) ...")
    tests = (synthetic_tests(study) + dst_wallclock_test(study, m5, days, ok_dates)
             + data_driven_tests(study, m5, days, ok_dates))

    print("in-process legacy (pre-correction) run ...")
    base, base_mode = run_pipeline(study, legacy=True)
    print("corrected run x2 (determinism) ...")
    corr1, corr_mode = run_pipeline(study, legacy=False)
    corr2, _ = run_pipeline(study, legacy=False)
    h1 = hashlib.sha256(json.dumps(corr1, sort_keys=True, default=str).encode()).hexdigest()
    h2 = hashlib.sha256(json.dumps(corr2, sort_keys=True, default=str).encode()).hexdigest()
    det = {"deterministic": h1 == h2, "sha256_corrected_run": h1}

    stored = json.loads(BASELINE_JSON.read_text(encoding="utf-8"))
    btree, stree = metric_tree(base), metric_tree(stored)
    base_mismatch = {key: [stree[key], btree.get(key)] for key in stree
                     if btree.get(key) != stree.get(key)}
    ctree = metric_tree(corr1)
    metric_diffs = diff_metric_trees(btree, ctree)

    ev_diffs = {}
    for fam in ("experiments", "secondary_experiments"):
        for k in sorted(set(base.get(fam, {})) | set(corr1.get(fam, {}))):
            ed = diff_events(base.get(fam, {}).get(k, {}).get("events", []),
                             corr1.get(fam, {}).get(k, {}).get("events", []))
            if (ed["added_event_dates"] or ed["removed_event_dates"]
                    or ed["traded_flip_dates"] or ed["changed_fields_over_common_dates"]):
                ev_diffs[f"{fam}.{k}"] = ed
    s5b, s5c = s5_classification_map(base), s5_classification_map(corr1)
    flips = sorted({d for d in set(s5b) | set(s5c) if s5b.get(d) != s5c.get(d)})

    uneff = verify_unaffected(base, corr1, set(flips))
    m1unch = verify_m1_unchanged(recs)
    top = headline_table(base, corr1)
    mat = [r["experiment"] for r in top
           if r["out_of_sample.x1.5.expectancy_R"][2] is not None
           and abs(r["out_of_sample.x1.5.expectancy_R"][2]) >= 0.05]

    fl = {d: [s5b.get(d), s5c.get(d)] for d in flips}
    summary = {
        "run_info": RUN_INFO,
        "correction": {
            "before": "atr_at selected the last M5 candle with open <= decision minute "
                      "(forming candle exposed for up to 4 of 5 minutes)",
            "after": "atr_at selects the last M5 candle with completion (= open + 5 min, "
                     "absolute UTC) <= decision minute; atr_at(legacy=True) reproduces "
                     "the pre-correction selection for auditing",
        },
        "semantics_verification": semantics,
        "regression_tests": {"n": len(tests),
                             "all_passed": all(t["passed"] for t in tests),
                             "tests": tests},
        "baseline_reproduction": {
            "mode": base_mode, "metrics_keys_compared": len(stree),
            "bit_exact_vs_stored_run": len(base_mismatch) == 0,
            "mismatches": dict(list(base_mismatch.items())[:20]),
        },
        "determinism": det,
        "corrected_run_mode": corr_mode,
        "before_after_metrics": {"n_diffs": len(metric_diffs), "diffs": metric_diffs},
        "before_after_events": ev_diffs,
        "s5_classification_flips": {"n_dates": len(flips), "dates": flips, "detail": fl},
        "before_after_headline_table": top,
        "unaffected_verification": uneff,
        "raw_m1_unchanged": m1unch,
        "verdict": {
            "materially_changed": bool(mat),
            "materiality_rule": "|delta OOS expectancy_R| >= 0.05 on the 1.5R target",
            "variants_with_material_oos_shift": mat,
        },
    }
    jdump("corrected_results.json", summary)

    corr1 = dict(corr1)
    corr1["correction_audit"] = {
        "run_info": RUN_INFO,
        "determinism": det,
        "regression_tests_all_passed": summary["regression_tests"]["all_passed"],
        "baseline_bit_exact_reproduced": len(base_mismatch) == 0,
        "n_metric_diffs_vs_baseline": len(metric_diffs),
        "n_s5_classification_flip_dates": len(flips),
        "verdict": summary["verdict"],
    }
    (OUT_DIR / "corrected_orb_results_full.json").write_text(
        json.dumps(corr1, sort_keys=True, indent=1, default=str) + "\n", encoding="utf-8")
    print("corrected full results written")
    write_report(summary, top, s5b, s5c, flips, ok_dates, det, base_mismatch, stree, tests,
                 semantics, uneff, m1unch, mat)

    for t in tests:
        if not t["passed"]:
            print("TEST FAIL:", t)
    print("deterministic:", det["deterministic"],
          "| baseline bit-exact:", len(base_mismatch) == 0,
          "| metric diffs:", len(metric_diffs),
          "| s5 flips:", len(flips), "| material:", mat)


def write_report(summary, top, s5b, s5c, flips, ok_dates, det, base_mismatch, stree, tests,
                 semantics, uneff, m1unch, mat):
    lines = ["# M5 ATR Alignment Report — GER40 ORB (research only)", "",
             f"- Baseline (pre-correction, preserved): `{RUN_ID}` in "
             f"`data/bench/ger40_orb/runs/` — left unmodified",
             "- Corrected outputs (this directory): `corrected_results.json` "
             "(summary + evidence, committed); `corrected_orb_results_full.json` "
             "(full corrected pipeline result, kept on disk — regenerable "
             "bit-exact deterministically by running this audit script)",
             f"- Correction: **{summary['correction']['after']}**",
             "- No strategy rule, parameter, threshold, cost model or execution "
             "assumption changed; original results untouched.", ""]
    lines += ["## 1. Completion semantics (verified, not assumed)", "",
              f"- M5 stamps on the exact 300-s epoch grid: "
              f"**{semantics['stamps_on_300s_grid']}**; unique: "
              f"**{semantics['stamps_unique']}**; sorted: **{semantics['stamps_sorted']}**",
              f"- Session-first M5 stamp equals session-first M1 minute for every "
              f"qualifying day: **{semantics['session_first_m5_stamp_equals_first_m1_minute']}** "
              "=> stamps are bar OPEN times; a bar stamped T covers [T, T+5min) UTC "
              "and is complete only at T+5min",
              f"- comp == open + 5 min in absolute UTC for all "
              f"{semantics['m5_rows']:,} bars: "
              f"**{semantics['completion_minus_open_5min_all_bars']}** (DST-safe: "
              "computed in UTC before any tz-localised comparison)",
              f"- Decision minutes checked (09:00-17:30 Berlin, all "
              f"{len(ok_dates)} qualifying days): **{semantics['decision_minutes_checked_trading_window']:,}**",
              f"- Minutes whose ATR selection changed vs the legacy (look-ahead) "
              f"selection: **{semantics['decision_minutes_reselecting_vs_legacy']:,}** "
              f"({semantics['decision_minutes_reselecting_fraction']:.1%} of decision "
              "minutes — exactly the formerly exposed minutes); of these, the legacy "
              "selection read a forming bar on "
              f"**{semantics['decision_minutes_legacy_selected_forming_bar']:,}** minutes",
              f"- Decision minutes selecting an INCOMPLETE candle after the fix: "
              f"**{semantics['decision_minutes_selecting_incomplete_bar_after_fix']}**",
              f"- ATR selections served from partial M5 bars (<5 M1 sub-bars; data "
              f"truncation caveat, never look-ahead): "
              f"**{semantics['atr_selections_from_partial_m5_bars']:,}** of "
              f"{semantics['atr_selections_total']:,}", ""]
    lines += ["## 2. Regression tests", "", "| # | test | result |", "|---|---|---|"]
    for i, t in enumerate(tests, 1):
        lines.append(f"| {i} | {t['name']} | {'PASS' if t['passed'] else '**FAIL**'} |")
    n_pass = sum(t["passed"] for t in tests)
    lines += ["", f"**{n_pass}/{len(tests)} tests passed.**", ""]
    lines += ["## 3. Baseline preservation & reproduction", "",
              "- Stored pre-correction run untouched on disk.",
              f"- In-process legacy rerun (same candle-store data path, legacy atr_at) "
              f"reproduces all **{len(stree)}** compared metric keys bit-exact vs the "
              f"stored run: **{len(base_mismatch) == 0}**.",
              "- Therefore every before/after difference below is attributable to the "
              "ATR completion alignment alone.", ""]
    lines += ["## 4. Before/after comparison", "",
              "| experiment | OOS 1.5R exp R before → after | OOS 1.5R PF before → after | "
              "OOS 1.5R maxDD before → after | trades all/x1.5 before → after | direction |",
              "|---|---|---|---|---|---|"]

    def cell(v):
        if v is None or v[0] is None or v[1] is None:
            return "n/a"
        s = f"{v[0]} → {v[1]}"
        return s + (f" (**Δ{v[2]:+g}**)" if v[2] else "")

    for row in top:
        lines.append(
            f"| {row['experiment']} | {cell(row['out_of_sample.x1.5.expectancy_R'])} | "
            f"{cell(row['out_of_sample.x1.5.profit_factor'])} | "
            f"{cell(row['out_of_sample.x1.5.max_drawdown_R'])} | "
            f"{cell(row['all.x1.5.trades'])} | {row['oos_direction']} |")
    lines += ["", "Cost-scenario OOS expectancy (headline 1.5R), before → after:"]
    for row in top:
        changed = {s: v for s, v in row["cost_sensitivity_oos"].items()
                   if v[2] is not None and v[2] != 0}
        if changed:
            lines.append(f"- {row['experiment']}: "
                         + "; ".join(f"{s} {v[0]} → {v[1]} (Δ{v[2]:+g})"
                                     for s, v in changed.items()))
    lines += ["", "## 5. S5 volatility-exhaustion classification", "",
              f"- Event dates whose S5 classification or trading eligibility flipped: "
              f"**{len(flips)}** of {len(s5b)} event dates"]
    for d in flips:
        lines.append(f"  - {d}: {s5b.get(d)} → {s5c.get(d)}")
    lines += ["", "## 6. Unaffected calculations", "",
              f"- Raw M1 candles unchanged (store vs source-CSV fingerprint equal): "
              f"**{m1unch.get('fingerprints_equal')}** "
              f"({m1unch.get('store_rows', 0):,} rows)",
              f"- Day gating / cohort boundaries unchanged: "
              f"**{(uneff['cohort_boundaries_unchanged']['days_qualifying_primary'][0] == uneff['cohort_boundaries_unchanged']['days_qualifying_primary'][1]) and uneff['cohort_boundaries_unchanged']['skipped_days_primary_equal']}** "
              f"({uneff['cohort_boundaries_unchanged']['days_qualifying_primary'][0]} qualifying days)",
              f"- Absolute VWAP / volume-profile / sweep fields bit-identical on common "
              f"events: **{uneff['vwav_volume_profile_or_sweep_absolute_fields_unchanged']['passed']}**",
              f"- Meta cost/risk/split definitions unchanged: "
              f"**{uneff['provenance_unchanged']['meta_cost_model_unchanged']}** / "
              f"**{uneff['provenance_unchanged']['meta_risk_model_unchanged']}** / "
              f"**{uneff['provenance_unchanged']['meta_splits_unchanged']}**",
              f"- Provenance: {uneff['provenance_unchanged']['m1_source']}", ""]
    lines += ["## 7. Determinism", "",
              f"- Corrected pipeline ran twice in-process; serialized results identical: "
              f"**{det['deterministic']}** (sha256 {det['sha256_corrected_run'][:16]}…)", ""]
    lines += ["## 8. Verdict", "",
              f"- Materially changed by the correction (|ΔOOS 1.5R expectancy| ≥ 0.05 R): "
              f"**{mat if mat else 'none'}**",
              "- Full evidence: `corrected_results.json` "
              "(`before_after_metrics`, `before_after_events`, "
              "`s5_classification_flips`, `regression_tests`).", ""]
    (OUT_DIR / "ATR_ALIGNMENT_REPORT.md").write_text("\n".join(lines) + "\n",
                                                     encoding="utf-8")
    print("written: ATR_ALIGNMENT_REPORT.md")


if __name__ == "__main__":
    main()
