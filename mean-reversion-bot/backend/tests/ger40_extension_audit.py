"""GER40 Asian Breakout Study — extension-cohort audit (P5 addendum, 150k ladder).

Research-only: no orders, no order_send, no runner activation. Reuses the
committed study engine (backend/tests/ger40_asian_study.py) WITHOUT altering
its defaults, classifications, or committed result artifacts.

What this stage does:
  1. Records the MT5 depth probe that motivated the fetch change (150k ladder
     head + paged backward walk) on all timeframes.
  2. Evaluates the M1 depth OLDER than the committed 90k window (from the
     paged cache file cache/M1_full.npy) as a SEPARATE extension cohort:
     - frozen pre-declared defaults only (buffer 2 ticks, tol 0.25 ATR,
       horizon 17:30 Berlin, entry at next-bar open, B = failure reversal);
     - events detected with the unchanged classification machinery;
     - overlap determinism check: every event day shared with the committed
       window must reproduce the committed classification exactly;
     - strategy A/B scored once on the extension days at the baseline cost
       snapshot plus the seven labelled scenarios (S1..S7);
     - Wilson CIs; small-sample caveats stated, none of the qualification
       thresholds are lowered; committed artifacts are never overwritten.

Output: asian_extension_audit.json (+ console summary).
"""
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ger40_asian_study as study  # noqa: E402

OUT_DIR = study.OUT_DIR
CACHE = study.CACHE

EXT_OUT = OUT_DIR / "extension"
EXT_CACHE = OUT_DIR / "cache_extension"

# identical labels to the committed P3 cost audit (spread pts, commission pts
# round-turn, slippage ticks) — commission is unverified, kept for comparability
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


def main():
    result = {
        "purpose": "P5 addendum: 150k ladder depth probe + extension cohort scored once "
                   "with frozen defaults; committed artifacts untouched",
        "research_only": True,
        "eligible_for_execution": False,
    }

    # ── 1. depth probe facts (from the fetch that produced M1_full.npy) ──
    meta_path = CACHE / "meta.json"
    depth = json.loads(meta_path.read_text()).get("depth_extension", {}) \
        if meta_path.exists() else {}
    result["depth_probe"] = depth

    full_path = CACHE / "M1_full.npy"
    if not full_path.exists():
        result["status"] = "NOT RUN: cache/M1_full.npy missing — run `fetch --refresh` first"
        (OUT_DIR / "asian_extension_audit.json").write_text(json.dumps(result, indent=1))
        print(result["status"])
        return result

    committed = json.loads((OUT_DIR / "asian_events.json").read_text())
    committed_sim = json.loads((OUT_DIR / "asian_simulation.json").read_text())
    committed_dates = {e["date"] for e in committed["events"] if "outcome" in e}
    committed_min_date = min(committed_dates)

    # ── 2. rebuilt state on the paged M1, in a SEPARATE cache/out dir ──
    EXT_CACHE.mkdir(parents=True, exist_ok=True)
    EXT_OUT.mkdir(parents=True, exist_ok=True)
    (EXT_CACHE / "M1.npy").write_bytes(full_path.read_bytes())
    for name in ("M5", "H1"):
        (EXT_CACHE / f"{name}.npy").write_bytes((CACHE / f"{name}.npy").read_bytes())
    (EXT_CACHE / "meta.json").write_text(json.dumps(
        json.loads(meta_path.read_text()) | {"m1_source": "M1_full.npy (paged)"}))
    cal = json.loads((CACHE / "calibration.json").read_text())
    offset = cal["estimated_server_offset_hours_vs_utc"]

    saved = (study.OUT_DIR, study.CACHE)
    study.OUT_DIR, study.CACHE = EXT_OUT, EXT_CACHE
    try:
        m1, m5, h1, days = study.build_days(offset)
        events, skipped = study.detect_events(days, m5, h1, offset)
    finally:
        study.OUT_DIR, study.CACHE = saved

    result["paged_data"] = {
        "m1_bars": int(len(m1)), "m1_first": str(m1["ts"].iloc[0]),
        "m1_last": str(m1["ts"].iloc[-1]),
        "berlin_days": len(days),
        "committed_m1_bars": len(committed["events"]) and committed["m1_bars"],
    }

    # ── 3. overlap determinism check (committed window must reproduce) ──
    new_by_date = {e["date"]: e for e in events if "outcome" in e}
    mismatches = []
    compared = 0
    for e in committed["events"]:
        if "outcome" not in e:
            continue
        n = new_by_date.get(e["date"])
        if n is None:
            mismatches.append({"date": e["date"], "issue": "missing in re-run"})
            continue
        compared += 1
        for k in ("outcome", "breakout_direction", "confirm_dir", "weekday"):
            if e.get(k) != n.get(k):
                mismatches.append({"date": e["date"], "field": k,
                                   "committed": e.get(k), "rerun": n.get(k)})
        for k in ("range_width", "atr_m5"):
            if e.get(k) is not None and n.get(k) is not None \
                    and abs(float(e[k]) - float(n[k])) > 1e-9:
                mismatches.append({"date": e["date"], "field": k,
                                   "committed": e[k], "rerun": n[k]})
    result["overlap_determinism_check"] = {
        "committed_events": len(committed_dates),
        "compared": compared,
        "mismatches": mismatches,
        "pass": not mismatches,
        "note": "every event day inside the committed 90k window must classify "
                "identically — guards the 'do not modify classifications' constraint",
    }

    # ── 4. extension cohort (dates strictly before the committed window) ──
    ext_events = [e for e in events if "outcome" in e and e["date"] < committed_min_date]
    ext_dates = {e["date"] for e in ext_events}
    result["extension_cohort"] = {
        "definition": f"event days < {committed_min_date} (older than the committed window)",
        "days": len(ext_dates),
        "stats": study.event_stats(ext_events, "extension_prior_period"),
        "skipped_days": len([s for s in skipped if s["date"] < committed_min_date]),
        "skip_reasons": dict(Counter(s["reason"].split(" ")[0] for s in skipped
                                     if s["date"] < committed_min_date)),
    }

    # ── 5. frozen-default strategy scoring, once, at 7 labelled cost scenarios ──
    tm = committed_sim["tick_meta"]
    point = float(tm["point"])
    tick_size = float(tm.get("tick_size") or point)
    ext_days = [d for d in days if str(d["date"].iloc[0]) in ext_dates]
    scen_rows = {}
    for label, spread_pts, slip_ticks in COST_SCENARIOS:
        trades = study.simulate(ext_days, m5, spread_pts, slip_ticks * tick_size, point)
        row = {"spread_pts": spread_pts, "slippage_ticks": slip_ticks,
               "commission_pts_roundturn_unverified": COMMISSION_PTS.get(label, 0.0)}
        for s in ("A_retest", "B_reversal"):
            for mult in (1.0, 1.5, 2.0):
                row[f"{s}_x{mult}"] = study.trade_metrics(
                    [t for t in trades[s] if t["tp_mult"] == mult], label, s)
        # baseline mult (1.5) kept as headline? no — report all, decide nothing
        scen_rows[label] = row
    result["frozen_default_scoring"] = {
        "protocol": "pre-declared frozen defaults, scored ONCE on untouched prior-period "
                    "data; no parameter selected, no thresholds lowered; commission "
                    "reported but NOT netted (unverified, same convention as P3)",
        "cost_scenarios": scen_rows,
    }

    # Wilson CIs on the headline frozen-baseline (B_reversal, 2R, snapshot S2)
    b2 = scen_rows["S2_snapshot_asis_8.8"]["B_reversal_x2.0"]
    n = b2.get("trades", 0)
    ph = b2.get("win_rate")
    k = round((ph or 0) * n) if (ph is not None and n) else 0
    _, lo, hi = study.wilson(k, n) if n else (None, None, None)
    result["headline"] = {
        "strategy": "B_reversal @ 2R (pre-declared), snapshot costs S2",
        "trades": n, "expectancy_R": b2.get("expectancy_R"),
        "win_rate": ph,
        "win_rate_ci95": None if n == 0 else [round(lo, 3), round(hi, 3)],
        "caveat": "extension cohort is ~1 week of prior-period days; sample size is "
                  "reported, not inflated; results are directional only",
    }
    result["conclusion"] = _conclusion(result)

    (OUT_DIR / "asian_extension_audit.json").write_text(
        json.dumps(result, indent=1, default=str))
    print(json.dumps({k: result[k] for k in
                      ("paged_data", "extension_cohort", "headline")}, indent=1, default=str))
    print("overlap check pass:", not mismatches,
          f"({compared} committed event days compared)")
    return result


def _conclusion(result):
    coh = result["extension_cohort"]["stats"]
    n = coh["events"]
    b = coh["reversal"]["k"]
    hd = result["headline"]
    if n == 0:
        return ("The paged depth added no usable event days; the committed 63-event "
                "sample remains the full available sample and section 6's limitation "
                "stands as documented.")
    return (f"Paged depth recovered {n} event day(s) older than the committed window "
            f"(B_reversal k={b}). Scored once with frozen defaults: B @2R expectancy "
            f"{hd['expectancy_R']} R over {hd['trades']} trade(s), win-rate CI95 "
            f"{hd['win_rate_ci95']}. The group is too small to change or confirm the "
            "committed verdict on its own; it is recorded as untouched prior-period "
            "confirmation evidence only. The committed 63-event sample and all "
            "previously committed results are unchanged.")


if __name__ == "__main__":
    main()
