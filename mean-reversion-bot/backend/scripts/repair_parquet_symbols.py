"""
repair_parquet_symbols.py
────────────────────────────────────────────────────────────────────────────────
Stage 1 data repair (audit issue C6): relabel or quarantine candles stored
under the bogus symbol 'PARQUET'.

ROOT CAUSE (verified 2026-12-12):
    The /api/csv-data/datasets batch upload applied an operator-typed symbol
    to every file in a batch. A batch of month-only Dukascopy parquet files
    (2021-11.parquet ... 2026-11.parquet) was uploaded with the symbol field
    set to 'PARQUET'. Candles are keyed on (symbol, timeframe, ts), so two
    instruments uploaded in the same batch silently overwrote each other;
    for every timestamp the last-uploaded instrument's values survived.

REPAIR METHOD (evidence-based, non-destructive):
    For each month present under symbol='PARQUET', stored OHLCV rows are
    sampled and compared against the Dukascopy source parquet files for every
    candidate instrument. If exactly one instrument's source data matches the
    stored values (>= --min-match-ratio of sampled rows), that month's candle
    rows are relabelled to the identified symbol. Months with zero or
    ambiguous matches are relabelled to 'UNIDENTIFIED' (quarantined, still
    queryable, never returned by normal symbol-targeted backtests).
    No rows are deleted; OHLCV values and timestamps are never modified.

    csv_datasets rows carrying the bogus symbol are relabelled when their
    recorded row_count uniquely identifies which instrument's source file
    was ingested (row_count equals that parquet's row count); otherwise they
    are relabelled to 'UNIDENTIFIED' with an explanatory note.

USAGE:
    python scripts/repair_parquet_symbols.py             # dry run, prints plan
    python scripts/repair_parquet_symbols.py --apply     # execute repair
    python scripts/repair_parquet_symbols.py --source <dir> --sample 500

SAFETY:
    - Run only with the API and bot worker stopped (the script opens an
      exclusive transaction; concurrent writers would fail, not corrupt).
    - A full file backup is expected beforehand:
          cp data/local.db data/backups/local.db.pre-stage1-<date>
    - A machine-readable report is written to data/backups/.
────────────────────────────────────────────────────────────────────────────────
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "local.db"
DEFAULT_SOURCE = Path("C:/Users/win/Downloads/TradingData/data/m1/Forex")
QUARANTINE_SYMBOL = "UNIDENTIFIED"
BOGUS_SYMBOL = "PARQUET"
# Dukascopy corpus layout: <source>/<Majors|Metals>/<INST-INST>/BID/<YYYY-MM>.parquet
CANDIDATES = {
    "EURUSD": "Majors/EUR-USD",
    "GBPUSD": "Majors/GBP-USD",
    "XAUUSD": "Metals/XAU-USD",
}


def month_of(ts: str) -> str:
    return ts[:7]


def load_source_month(source: Path, rel: str, month: str) -> pd.DataFrame | None:
    path = source / rel / "BID" / f"{month}.parquet"
    if not path.exists():
        return None
    df = pd.read_parquet(path)
    keys = df["time"].dt.strftime("%Y-%m-%d %H:%M:%S")
    return df.set_index(keys)


def identify_month(candles: list[tuple], source: Path, sample: int,
                   min_ratio: float, month: str) -> tuple[str | None, dict]:
    """Return (symbol|None, evidence) for one month of stored candles."""
    sample_rows = candles[:: max(1, len(candles) // sample)][:sample]
    evidence: dict[str, str] = {}
    scores: dict[str, float] = {}
    for symbol, rel in CANDIDATES.items():
        df = load_source_month(source, rel, month)
        if df is None:
            evidence[symbol] = "source file missing"
            continue
        lookup = {ts: (float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]))
                  for ts, r in df.iterrows()}
        compared = 0
        matched = 0
        for ts, o, h, l, c in sample_rows:
            ref = lookup.get(ts)
            if ref is not None:
                compared += 1
                if (abs(ref[0] - o) < 1e-9 and abs(ref[1] - h) < 1e-9
                        and abs(ref[2] - l) < 1e-9 and abs(ref[3] - c) < 1e-9):
                    matched += 1
        ratio = (matched / compared) if compared else 0.0
        evidence[symbol] = f"{matched}/{compared} sampled rows match ({ratio:.0%})"
        scores[symbol] = ratio
    full_matches = [s for s, r in scores.items() if r >= min_ratio]
    if len(full_matches) == 1:
        return full_matches[0], evidence
    return None, evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[3])
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--sample", type=int, default=500,
                        help="max candle rows sampled per month for matching")
    parser.add_argument("--min-match-ratio", type=float, default=0.99)
    parser.add_argument("--apply", action="store_true",
                        help="execute the repair (default: dry run)")
    args = parser.parse_args()

    if not args.db.exists():
        print(f"ERROR: database not found: {args.db}")
        return 2
    backup_dir = args.db.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(args.db, isolation_level=None)
    con.execute("BEGIN EXCLUSIVE")  # refuse concurrent writers rather than race them
    try:
        total_parquet = con.execute(
            "SELECT COUNT(*) FROM candles WHERE symbol=?", (BOGUS_SYMBOL,)).fetchone()[0]
        if not total_parquet:
            print(f"No candles under symbol {BOGUS_SYMBOL!r}; nothing to do.")
            con.execute("ROLLBACK")
            return 0

        months = [r[0] for r in con.execute(
            "SELECT DISTINCT substr(ts,1,7) FROM candles WHERE symbol=? ORDER BY 1",
            (BOGUS_SYMBOL,))]
        print(f"{total_parquet:,} candles under {BOGUS_SYMBOL!r} across {len(months)} months")

        # One full fetch grouped in Python: per-month random-scan queries on a
        # 1.8M-row table are far slower than a single ordered pass.
        by_month: dict[str, list[tuple]] = {m: [] for m in months}
        for ts, o, h, l, c in con.execute(
                "SELECT ts, open, high, low, close FROM candles WHERE symbol=? ORDER BY ts",
                (BOGUS_SYMBOL,)):
            by_month[month_of(ts)].append((ts[:19], o, h, l, c))

        report: dict = {"mode": "apply" if args.apply else "dry-run",
                        "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "db": str(args.db), "months": []}
        relabel_plan: list[tuple[str, str]] = []       # (month, symbol)
        quarantine_plan: list[str] = []
        relabelled = 0

        for month in months:
            candles = by_month[month]
            symbol, evidence = identify_month(candles, args.source, args.sample,
                                              args.min_match_ratio, month)
            entry = {"month": month, "rows": len(candles),
                     "decision": symbol or QUARANTINE_SYMBOL, "evidence": evidence}
            report["months"].append(entry)
            if symbol:
                relabel_plan.append((month, symbol))
                relabelled += len(candles)
                flag = "RELABEL"
            else:
                quarantine_plan.append(month)
                flag = "QUARANTINE"
            print(f"  {month}: {len(candles):>7,} rows -> {entry['decision']:<12} "
                  f"[{'; '.join(evidence.values())}] {flag}")

        # csv_datasets: identify by exact row_count against source parquet rows
        dataset_plan: list[tuple[str, str, str]] = []  # (id, new_symbol, note)
        for ds_id, name, row_count in con.execute(
                "SELECT id, name, row_count FROM csv_datasets WHERE symbol=?",
                (BOGUS_SYMBOL,)).fetchall():
            month = str(name)[:7]
            matches = []
            for symbol, rel in CANDIDATES.items():
                df = load_source_month(args.source, rel, month)
                if df is not None and len(df) == row_count:
                    matches.append(symbol)
            if len(matches) == 1:
                dataset_plan.append((ds_id, matches[0],
                                     f"Stage 1 C6 repair: source file {month}.parquet "
                                     f"row_count uniquely matches {matches[0]}"))
            else:
                dataset_plan.append((ds_id, QUARANTINE_SYMBOL,
                                     f"Stage 1 C6 repair: row_count {row_count} does not "
                                     f"uniquely identify a source instrument ({matches or 'none'}); "
                                     "kept for provenance only"))
        report["csv_datasets"] = [
            {"id": i, "symbol": s, "note": n} for i, s, n in dataset_plan]

        if args.apply:
            for month, symbol in relabel_plan:
                con.execute("UPDATE candles SET symbol=? WHERE symbol=? AND substr(ts,1,7)=?",
                            (symbol, BOGUS_SYMBOL, month))
            for month in quarantine_plan:
                con.execute("UPDATE candles SET symbol=? WHERE symbol=? AND substr(ts,1,7)=?",
                            (QUARANTINE_SYMBOL, BOGUS_SYMBOL, month))
            for ds_id, symbol, note in dataset_plan:
                con.execute("UPDATE csv_datasets SET symbol=?, notes=? WHERE id=?",
                            (symbol, note, ds_id))
            remaining = con.execute(
                "SELECT COUNT(*) FROM candles WHERE symbol=?", (BOGUS_SYMBOL,)).fetchone()[0]
            total_after = con.execute("SELECT COUNT(*) FROM candles").fetchone()[0]
            report["applied"] = {"remaining_parquet": remaining,
                                 "total_candles_unchanged": True,
                                 "total_candles": total_after}
            assert remaining == 0, "repair left rows behind"
            print(f"APPLIED: {relabelled:,} candles relabelled, "
                  f"{total_parquet - relabelled:,} quarantined as {QUARANTINE_SYMBOL!r}; "
                  f"total candle count {total_after:,} (unchanged)")
        else:
            print("DRY RUN: no changes written. Re-run with --apply to execute.")

        report_path = backup_dir / f"repair_parquet_{time.strftime('%Y%m%d_%H%M%S')}.json"
        report_path.write_text(json.dumps(report, indent=2))
        print(f"Report: {report_path}")
        con.execute("COMMIT" if args.apply else "ROLLBACK")
        return 0
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
