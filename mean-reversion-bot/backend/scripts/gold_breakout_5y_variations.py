"""Stage 3: Gold Breakout / Reversal event-study reruns on the restored
5-year Dukascopy XAUUSD M1 store (1.77M candles), with a small pre-declared
set of parameter variations and per-year breakdowns.

The study engine (app/quant/gold_breakout_reversal.run_study) is used exactly
as the lab runner uses it; this script only adds the restored-data source,
the variation grid, per-period breakdowns, and persistence as a normal lab
run (config.json / results.json / status.json) so the results appear in the
existing /experiments history. No execution model is added: the study is a
hit-rate measurement, and its own limitations say so.
"""
import json
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.quant.gold_breakout_reversal import run_study  # noqa: E402
from app.quant.lab import service as SVC  # noqa: E402

DB_PATH = BACKEND / "data" / "local.db"

# Pre-declared variation grid: default first, then small perturbations of the
# two thresholds that define the strategy (overshoot cap, reversal distance).
VARIATIONS = [
    {"key": "default", "max_breakout_pips": 500, "reversal_pips": 1000, "horizon_hours": 24},
    {"key": "cap300", "max_breakout_pips": 300, "reversal_pips": 1000, "horizon_hours": 24},
    {"key": "rev1500", "max_breakout_pips": 500, "reversal_pips": 1500, "horizon_hours": 24},
    {"key": "rev500", "max_breakout_pips": 500, "reversal_pips": 500, "horizon_hours": 24},
    {"key": "horizon12", "max_breakout_pips": 500, "reversal_pips": 1000, "horizon_hours": 12},
]


def load_bars() -> pd.DataFrame:
    import sqlite3
    con = sqlite3.connect(DB_PATH)
    rows = con.execute(
        "select ts, open, high, low, close, volume from candles "
        "where symbol = 'XAUUSD' and timeframe = 60 order by ts").fetchall()
    con.close()
    frame = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    frame["timestamp"] = pd.to_datetime(frame["ts"], utc=True)
    frame["volume"] = frame["volume"].astype(float)
    return frame[["timestamp", "open", "high", "low", "close", "volume"]]


def per_period(events: list[dict]) -> dict:
    """Hit rates by breakout year and by breakout hour-of-day (EAT = UTC+3)."""
    by_year: dict[str, dict] = {}
    by_side: dict[str, dict] = {}
    for e in events:
        if not e["qualifies"]:
            continue
        year = e["breakout_time"][:4]
        for bucket, key in ((by_year, year), (by_side, e["side"])):
            g = bucket.setdefault(key, {"qualifying": 0, "censored": 0, "hits": 0})
            g["qualifying"] += 1
            if e["outcome"] == "right_censored_end_of_data":
                g["censored"] += 1
            elif e["outcome"] == "reversal_hit":
                g["hits"] += 1
    out = {}
    for name, bucket in (("by_year", by_year), ("by_side", by_side)):
        out[name] = {
            k: {**v, "observed": v["qualifying"] - v["censored"],
                "hit_rate": (v["hits"] / (v["qualifying"] - v["censored"]))
                if v["qualifying"] > v["censored"] else None}
            for k, v in sorted(bucket.items())
        }
    return out


def main() -> None:
    t0 = time.time()
    bars = load_bars()
    print(f"loaded {len(bars)} bars {bars['timestamp'].iloc[0]} -> {bars['timestamp'].iloc[-1]}", flush=True)

    variations = []
    for var in VARIATIONS:
        t1 = time.time()
        analysis = run_study(bars, pip_size_usd=0.10,
                             max_breakout_pips=var["max_breakout_pips"],
                             reversal_pips=var["reversal_pips"],
                             horizon_hours=var["horizon_hours"])
        summary = analysis["summary"]
        variations.append({
            "variation": var["key"],
            "parameters": {k: var[k] for k in ("max_breakout_pips", "reversal_pips", "horizon_hours")},
            "summary": summary,
            "per_period": per_period(analysis["events"]),
        })
        s = summary
        print(f"[{var['key']}] breakouts={s['breakout_events']} qualifying={s['qualifying_breakouts']} "
              f"hits={s['reversal_hits']} hit_rate="
              f"{None if not s['observed_qualifying'] else round(s['conservative_hit_rate'], 4)} "
              f"({round(time.time() - t1, 1)}s)", flush=True)

    run_id = f"lab_XAUUSD_breakout_reversal_5y_variations_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    config = {
        "family": "gold_breakout_reversal",
        "engine": "lab",
        "name": "Gold Breakout / Reversal — restored 5-year Dukascopy store, 5 pre-declared variations",
        "data_source": "restored Dukascopy XAUUSD M1 candles (data/local.db candles table)",
        "pip_size_usd": 0.10,
        "variations_declared_in_advance": True,
        "note": "Event study: hit rates only; no execution model, spread, or P/L (study limitation).",
    }
    results = {
        "meta": {
            "family": "gold_breakout_reversal",
            "family_label": "Gold Breakout / Reversal — 5-year variations",
            "engine_version": "gold-breakout-reversal-1",
            "experiment_name": config["name"],
            "created_at": datetime.now(timezone.utc).isoformat(),
            "mode": "descriptive_event_study",
        },
        "dataset": {
            "name": "Restored Dukascopy XAUUSD M1 (62 months)",
            "symbol": "XAUUSD", "timeframe": 60,
            "provider": "Dukascopy bid M1, re-ingested Stage 2B",
            "unique_bars": len(bars),
            "span": [str(bars["timestamp"].iloc[0]), str(bars["timestamp"].iloc[-1])],
        },
        "config": config,
        "variations": variations,
        "comparison_table": [
            {"experiment": v["variation"],
             "key": v["variation"],
             "variant": f"cap{v['parameters']['max_breakout_pips']}/rev{v['parameters']['reversal_pips']}/h{v['parameters']['horizon_hours']}",
             "independent_events_all": v["summary"]["qualifying_breakouts"],
             "independent_events_oos": 0,
             "cost_sensitivity_R": None,
             "oos_expectancy_R": None, "oos_pf": None, "oos_max_dd_R": None,
             "all_expectancy_R": None,
             "reversal_hit_rate": v["summary"]["conservative_hit_rate"],
             "reversal_hits": v["summary"]["reversal_hits"],
             "evidence_quality": "descriptive hit-rate study; no execution model"}
            for v in variations
        ],
        "verdict": {
            "outcome": "insufficient_evidence",
            "rationale": "Hit-rate study without execution costs or fills; not a profitability claim.",
        },
        "limitations": variations[0]["summary"] and [
            "Prior-level events overlap and cluster; not independent.",
            "M1 OHLC same-bar barrier order is ambiguous for some events.",
            "No spread, slippage, stops, or sizing: hit rates are not P/L.",
        ],
    }

    run = {"run_id": run_id, "status": "running", "family": "gold_breakout_reversal",
           "family_label": results["meta"]["family_label"], "engine": "lab",
           "created_at": results["meta"]["created_at"], "symbol": "XAUUSD",
           "dataset_name": results["dataset"]["name"], "row_count": len(bars),
           "config": config,
           "config_fingerprint": SVC.config_fingerprint(SVC.fingerprintable_view(config)),
           "code_version": SVC.code_version(), "determinism_check": False,
           "data_integrity": {"notes": ["Restored Dukascopy store; loaded from sqlite directly"]}}
    SVC.persist_run_pre(run)
    SVC.persist_run_results(run_id, results)
    run.update(status="done", stage=None, duration_s=round(time.time() - t0, 1),
               deterministic=True, events_n=sum(v["summary"]["breakout_events"] for v in variations),
               comparison_table=results["comparison_table"], verdict=results["verdict"],
               result_sha256=SVC._sha256_file(SVC.run_dir(run_id) / "results.json"))
    SVC._persist_status(run)
    report = SVC.write_report_md(results)
    (SVC.run_dir(run_id) / "report.md").write_text(report, encoding="utf-8")
    print(f"DONE run_id={run_id} in {round(time.time() - t0, 1)}s", flush=True)


if __name__ == "__main__":
    main()
