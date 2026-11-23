"""ger40_supply_demand_exploratory.py
────────────────────────────────────────────────────────────────────────────────
Phase 11 exploratory run of the Supply & Demand strategy family on every
uploaded dataset that is compatible with the frozen baseline configuration.

NOT part of the unit-test suite (it reads the real uploaded candle store).
Run manually:

    .venv/Scripts/python.exe tests/ger40_supply_demand_exploratory.py

Design (frozen BEFORE looking at results — Phase 8 staged grid):
  * H1 zones (zone_tf_min = 60), M15 entries (entry_tf_min = 15)
  * supply and demand tested separately (per-side baselines + comparisons)
  * all four entry models: first-touch, rejection, structure, sweep/reclaim
    via the family's prespecified controlled comparisons
  * no optimization of any kind; OOS cohorts are flagged inspected/exploratory

Multi-instrument note: the run executes each compatible uploaded dataset
INDEPENDENTLY (never merged). If only one dataset exists, that limitation is
reported in the output rather than silently ignored.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.quant.lab import service as SVC                     # noqa: E402
from app.quant.lab import supply_demand as SD_v              # noqa: E402
from app.quant.lab.metadata import dataset_fingerprint, resolve_instrument  # noqa: E402

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "local.db"


def load_datasets() -> list[dict]:
    if not DB_PATH.exists():
        return []
    from datetime import datetime as _dt, timezone as _tz
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    rows = con.execute("SELECT * FROM csv_datasets").fetchall()
    out = []
    for ds in rows:
        candles = con.execute(
            "SELECT ts, open, high, low, close, volume FROM candles "
            "WHERE symbol = ? AND timeframe = ? ORDER BY ts",
            (ds["symbol"], ds["timeframe"])).fetchall()
        fname = ds["source_filename"] or ""
        records = []
        for r in candles:
            ts = r["ts"]
            if hasattr(ts, "isoformat"):
                epoch = int(ts.replace(tzinfo=_tz.utc).timestamp())
            else:
                # naive-UTC string per this codebase's store convention
                epoch = int(_dt.strptime(str(ts)[:19], "%Y-%m-%d %H:%M:%S")
                             .replace(tzinfo=_tz.utc).timestamp())
            records.append((epoch, float(r["open"]), float(r["high"]),
                            float(r["low"]), float(r["close"]), float(r["volume"] or 0)))
        price_type = ("bid" if "bid" in fname.lower()
                      else "ask" if "ask" in fname.lower() else "unknown")
        try:
            t0 = _dt.strptime(str(ds["first_ts"])[:19], "%Y-%m-%d %H:%M:%S")
            t1 = _dt.strptime(str(ds["last_ts"])[:19], "%Y-%m-%d %H:%M:%S")
            span = round((t1 - t0).total_seconds() / 86400.0, 1)
        except Exception:
            span = None
        out.append({"dataset_id": ds["id"], "name": ds["name"], "symbol": ds["symbol"],
                    "timeframe": ds["timeframe"], "provider": ds["notes"] or "uploaded",
                    "price_type": price_type, "source_filename": fname,
                    "row_count": ds["row_count"], "span_days": span, "records": records})
    return out


def main() -> None:
    datasets = load_datasets()
    print(f"uploaded datasets found: {len(datasets)}")
    if len(datasets) < 2:
        print("LIMITATION: fewer than two compatible datasets are uploaded — no genuine "
              "multi-instrument test is possible yet; each available dataset is tested "
              "independently (results are NOT merged across instruments).")

    for ds in datasets:
        print(f"\n=== {ds['name']} ({ds['symbol']}, {ds['timeframe'] // 60}min, "
              f"{ds['row_count']:,} bars, span {ds['span_days'] and round(ds['span_days'], 1)}d) ===")
        records = ds["records"]
        if len(records) < 2000:
            print("REJECTED (incompatible): fewer than 2,000 bars")
            continue

        desc = {k: ds[k] for k in ("dataset_id", "name", "symbol", "timeframe",
                                   "provider", "price_type", "source_filename",
                                   "span_days")}
        cfg = SVC.normalize_config(dict(SD_v.SD_DEFAULT,
                                        timezone=resolve_instrument(ds["symbol"]).session_tz
                                        or "UTC",
                                        entry_tf_min=15, zone_tf_min=60))
        verdict = SVC.validate_config(cfg, desc, ds["timeframe"])
        print("validation:", "ready" if verdict["ready"] else "NOT READY")
        for b in verdict["blockers"]:
            print("  blocker:", b)
        for e in verdict["errors"]:
            print("  error:", e)
        if not verdict["ready"]:
            continue
        for w in verdict["warnings"]:
            print("  warning:", w)

        t0 = time.time()
        results = SD_v.execute(cfg, records, ds["timeframe"], desc)
        dur = round(time.time() - t0, 1)
        zs = results["zones_summary"]
        print(f"executed in {dur}s — zones: {zs['total']} "
              f"({zs['by_direction']['demand']['n_zones']} demand / "
              f"{zs['by_direction']['supply']['n_zones']} supply)")

        print(f"{'row':45s} {'trades':>6s} {'OOS n':>6s} {'OOS exp R':>10s} {'OOS PF':>7s}")
        for r in results["variants"]:
            oos = r["cohort_summary"]["cohorts"].get("snapshot", {}).get("oos", {})
            print(f"{r['key']:45s} {r['trades_n']:6d} {oos.get('n') or 0:6d} "
                  f"{str(oos.get('expectancy_R'))[:10]:>10s} {str(oos.get('profit_factor'))[:7]:>7s}")

        print("\nprespecified comparisons (descriptive deltas, OOS):")
        for c in results["answers"]["comparisons"]:
            print(f"  {c['comparison']:45s} delta(oos exp R) = {c['delta_oos_expectancy_R']}")

        print("\nBonferroni verdict:", json.dumps(results["verdict"], default=str)[:400])
        sizing = results["methodology"]["sizing"]
        print("sizing:", sizing["status"],
              ("unverified fields: " + ", ".join(sizing["unverified_fields"]))
              if sizing["status"] == "unverified" else "")

        # persist as a proper lab run (visible in /api/research-lab/runs)
        run_id = (f"lab_{ds['symbol'].replace(' ', '_')[:24]}_sd_explore_"
                  f"{__import__('datetime').datetime.utcnow().strftime('%Y%m%d_%H%M%S')}")
        run = {
            "run_id": run_id, "status": "running", "stage": "persisting results",
            "family": "supply_demand", "family_label": "Supply & Demand",
            "engine": "lab", "batch_group": "sd-exploratory",
            "created_at": __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc).isoformat(),
            "symbol": ds["symbol"], "dataset_id": ds["dataset_id"],
            "dataset_name": ds["name"], "row_count": len(records),
            "config": cfg,
            "config_fingerprint": SVC.config_fingerprint(
                SVC.fingerprintable_view(cfg)),
            "code_version": SVC.code_version(),
            "data_integrity": {"exploratory_runner": "ger40_supply_demand_exploratory.py"},
        }
        SVC.persist_run_pre(run)
        run.pop("config", None)
        results["rerun_verification"] = {"deterministic": None, "note":
            "single exploratory pass; deterministic verification runs via the lab UI"}
        SVC.persist_run_results(run_id, results)
        run.update(status="done", stage=None, duration_s=dur,
                   events_n=sum(r.get("events_n", 0) for r in results["variants"]),
                   data_fingerprint=results["dataset"]["fingerprint"],
                   comparison_table=results["comparison_table"],
                   answers=results["answers"], verdict=results["verdict"])
        SVC._persist_status(run)
        print(f"persisted as lab run: {run_id}")


if __name__ == "__main__":
    main()
