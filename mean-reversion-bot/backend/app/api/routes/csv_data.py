"""
csv_data.py
────────────────────────────────────────────────────────────────────────────────
User-uploaded historical OHLCV CSV datasets.

Uploads are parsed, sanity-checked, de-duplicated and upserted into the
`candles` table under the dataset's symbol/timeframe, so all existing
flows (backtest candle loading, research, scanner history) can use them
directly. An inventory row in `csv_datasets` records the import so it can
be listed, audited and optionally purged again.

Deleting a dataset only removes its inventory row unless `ingested=true`;
the purge then deletes candles within the dataset's ingested time range
for its exact symbol + timeframe. Candles from other sources in the same
range (e.g. a Deriv backfill) are removed too — this is an explicit,
confirmed action.
────────────────────────────────────────────────────────────────────────────────
"""
from __future__ import annotations

import csv
import io
import logging
import re
import statistics
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.api.routes.backtest import timeframe_to_seconds, parse_uploaded_data
from app.database.models import CsvDataset, Candle as DbCandle
from app.database.session import get_db

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_UPLOAD_BYTES = 100_000_000  # mirrors BacktestRequest.csv_data limit; uploads are gzipped on the wire
# Excel/Parquet uploads arrive as one enormous base64 data-URL "field", and
# broker exports can carry long metadata lines — python's csv module defaults
# to a 128 KB field limit and would otherwise crash parsing with _csv.Error.
csv.field_size_limit(MAX_UPLOAD_BYTES)


# ── Schemas ───────────────────────────────────────────────────────────────────

class DatasetUpload(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    symbol: str = Field("", max_length=32)          # empty → auto-detect (CSV column, then filename)
    timeframe: str = Field("auto", max_length=8)    # "auto" → inferred from the median bar gap
    notes: str = Field("", max_length=2000)
    filename: str = Field("", max_length=256)
    csv_content: str = Field(..., max_length=MAX_UPLOAD_BYTES)

    @field_validator("symbol")
    @classmethod
    def _symbol(cls, value: str) -> str:
        # Validation of "not empty" happens only after auto-detection ran.
        return value.strip()

    @field_validator("name", "filename")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


# ── Helpers ───────────────────────────────────────────────────────────────────

def dataset_summary(row: CsvDataset) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "symbol": row.symbol,
        "timeframe": row.timeframe,
        "row_count": row.row_count,
        "duplicate_rows": row.duplicate_rows,
        "first_ts": row.first_ts.isoformat() + "Z",
        "last_ts": row.last_ts.isoformat() + "Z",
        "source_filename": row.source_filename,
        "notes": row.notes,
        "created_by_role": row.created_by_role,
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
    }


def _require_admin(request: Request) -> None:
    if getattr(request.state, "role", "") != "admin":
        raise HTTPException(403, "Only admin can upload or delete CSV datasets")


def _coerce_rows(rows: list[dict]) -> tuple[list[dict], int]:
    """Sort, de-duplicate identical timestamps (last wins) and sanity-check OHLC."""
    if len(rows) < 20:
        raise HTTPException(422, "Dataset needs at least 20 candle rows")
    rows.sort(key=lambda r: r["timestamp"])
    seen: dict[int, dict] = {}
    duplicates = 0
    for row in rows:
        ts = int(row["timestamp"])
        if ts in seen:
            duplicates += 1
        seen[ts] = row
    cleaned = list(seen.values())
    if len(cleaned) < 20:
        raise HTTPException(422, "Dataset needs at least 20 unique candle rows")
    for row in cleaned:
        o, h, l, c = (float(row[k]) for k in ("open", "high", "low", "close"))
        if not (h >= max(o, c) >= min(o, c) >= l > 0) or h < l:
            raise HTTPException(
                422, f"OHLC coherence violated at {epoch_to_naive_utc(row['timestamp']).isoformat()}Z")
    return cleaned, duplicates


# ── Auto-detection ────────────────────────────────────────────────────────────

_SYMBOL_COLUMN_NAMES = ("symbol", "instrument", "ticker", "security", "pair")
_FILENAME_TF_TOKEN = re.compile(
    r"^(?:M[1-9]\d{0,2}|H[1-9]\d?|D1?|W1?|MN1?|4H|1H|15M|30M|5MIN?|1MIN?|15MIN|30MIN)$", re.I)
_FILENAME_YEAR_TOKEN = re.compile(r"^(?:19|20)\d{2}$")
_FILENAME_DATE_TOKEN = re.compile(r"^\d{4,14}$")


def detect_symbol_from_column(csv_text: str) -> Optional[str]:
    """Return the symbol from a dedicated CSV column (MT5/TradingView exports),
    if all sampled rows agree on it."""
    if (csv_text or "").startswith("data:"):
        return None  # binary payload (Excel/Parquet data URL) — never a CSV
    try:
        return _detect_symbol_from_column(csv_text)
    except Exception:
        # Symbol detection is best-effort: a malformed file must not crash the
        # upload — the filename-based detection still applies afterwards.
        return None


def _detect_symbol_from_column(csv_text: str) -> Optional[str]:
    reader = csv.DictReader(io.StringIO(csv_text or ""))
    if not reader.fieldnames:
        return None
    lowered = {(name or "").strip().lower(): name for name in reader.fieldnames}
    col = next((lowered[k] for k in _SYMBOL_COLUMN_NAMES if k in lowered), None)
    if not col:
        return None
    values: set[str] = set()
    for i, row in enumerate(reader):
        if i >= 50:
            break
        value = (row.get(col) or "").strip()
        if value:
            values.add(value)
    if len(values) != 1:
        return None
    return max(values, key=len)


# Data-file extension tokens that must never be mistaken for a trading
# symbol. 'PARQUET' reached the candle store as a real symbol this way
# (audit issue C6), silently corrupting ~1.86M candle keys.
_FILE_EXTENSION_TOKENS = frozenset(
    {"csv", "tsv", "parquet", "xlsx", "xls", "zip", "gz", "json", "txt"})


def _looks_like_file_extension(token: str) -> bool:
    return token.lower() in _FILE_EXTENSION_TOKENS


def detect_symbol_from_filename(filename: str) -> Optional[str]:
    """Guess the trading symbol from a export filename like
    'GER40_M5_20240101-20240301.csv' → GER40, 'EURUSD60.csv' → EURUSD60."""
    stem = (filename or "").strip().replace("\\", "/").rsplit("/", 1)[-1]
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", stem)
    for token in re.split(r"[^A-Za-z0-9]+", stem):
        if not token or _FILENAME_TF_TOKEN.fullmatch(token) \
                or _FILENAME_YEAR_TOKEN.fullmatch(token) \
                or _FILENAME_DATE_TOKEN.fullmatch(token) \
                or _looks_like_file_extension(token):
            continue
        if re.fullmatch(r"[A-Za-z]{2,10}\d{0,3}", token):  # GER40, EURUSD, XAU100
            return token.upper()
    return None


def infer_timeframe_seconds(rows: list[dict]) -> int:
    """Infer the candle timeframe from the median spacing between timestamps."""
    stamps = sorted({int(row["timestamp"]) for row in rows})
    gaps = [b - a for a, b in zip(stamps, stamps[1:]) if b > a]
    if not gaps:
        raise HTTPException(422, "Dataset needs at least 3 unique timestamps to infer the timeframe")
    median = statistics.median(gaps)
    seconds = int(round(median / 3600.0)) * 3600 if median > 3600 else \
        int(round(median / 60.0)) * 60
    return max(60, seconds)


_EPOCH = datetime(1970, 1, 1)


def epoch_to_naive_utc(seconds: int) -> datetime:
    """Epoch seconds → naive UTC datetime via pure arithmetic.

    datetime.fromtimestamp()/utcfromtimestamp() raise `OSError: Invalid argument`
    on Windows for out-of-gmtime-range values (negative or > year ~3000); this
    can never throw. Callers validate the resulting range."""
    return _EPOCH + timedelta(seconds=int(seconds))


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("/datasets")
async def upload_dataset(body: DatasetUpload, request: Request,
                         db: AsyncSession = Depends(get_db)):
    """Parse an OHLCV CSV/Excel upload and merge it into the candles table.
    Symbol and timeframe are taken from the request, or auto-detected from the
    CSV columns / filename (symbol) and the median bar spacing (timeframe)."""
    _require_admin(request)
    try:
        tf_auto = (body.timeframe or "").strip().lower() in ("", "auto")
        parsed, duplicates = _coerce_rows(parse_uploaded_data(body.csv_content))
        if tf_auto:
            tf_seconds = infer_timeframe_seconds(parsed)
            tf_detected = True
        else:
            tf_seconds = timeframe_to_seconds(body.timeframe)
            tf_detected = False
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(422, f"Could not parse upload: {exc}") from exc

    symbol = body.symbol
    symbol_detected = False
    if not symbol:
        symbol = (detect_symbol_from_column(body.csv_content)
                  or detect_symbol_from_filename(body.filename) or "")
        symbol_detected = bool(symbol)
    if not symbol:
        raise HTTPException(
            422, "Could not detect the symbol from the file — name it with the "
                 "instrument (e.g. EURUSD_2021-11.parquet) and retry, or upload "
                 "one instrument per batch with the symbol entered in the form. "
                 "Never leave mixed instruments unlabelled: they would share one "
                 "candle key and overwrite each other")
    symbol = symbol[:32]
    if _looks_like_file_extension(symbol):
        # C6 recurrence guard: refuse data-file extension names as symbols.
        raise HTTPException(
            422, f"'{symbol}' is a data-file extension, not a trading symbol — "
                 "a batch upload once mislabelled ~1.86M candles as 'PARQUET'. "
                 "Enter the real instrument symbol for each file")

    ts_rows = []
    for index, row in enumerate(parsed):
        try:
            ts = epoch_to_naive_utc(row["timestamp"])
        except (OverflowError, ValueError) as exc:
            raise HTTPException(
                422, f"Row {index}: timestamp value {row['timestamp']} is invalid — "
                     "check the time column of the file") from exc
        if not 1900 <= ts.year <= 2100:
            raise HTTPException(
                422, f"Row {index}: timestamp {row['timestamp']} resolves to {ts.isoformat()}, "
                     "outside 1900–2100. The time column is probably not a date/epoch "
                     "(e.g. an index column) or uses an unsupported epoch unit.")
        ts_rows.append({
            "symbol": symbol,
            "timeframe": tf_seconds,
            "ts": ts,
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "volume": float(row["volume"]),
        })

    inserted_or_updated = 0
    for offset in range(0, len(ts_rows), 500):
        chunk = ts_rows[offset:offset + 500]
        stmt = pg_insert(DbCandle).values(chunk).on_conflict_do_update(
            index_elements=["symbol", "timeframe", "ts"],
            set_={"open": pg_insert(DbCandle).excluded.open,
                  "high": pg_insert(DbCandle).excluded.high,
                  "low": pg_insert(DbCandle).excluded.low,
                  "close": pg_insert(DbCandle).excluded.close,
                  "volume": pg_insert(DbCandle).excluded.volume},
        )
        await db.execute(stmt)
        inserted_or_updated += len(chunk)

    row = CsvDataset(
        id=str(uuid.uuid4()),
        name=body.name,
        symbol=symbol,
        timeframe=tf_seconds,
        row_count=len(ts_rows),
        duplicate_rows=duplicates,
        first_ts=ts_rows[0]["ts"],
        last_ts=ts_rows[-1]["ts"],
        source_filename=body.filename[:256],
        notes=body.notes,
        created_by_role=getattr(request.state, "role", ""),
    )
    db.add(row)
    await db.commit()
    logger.info("CSV dataset '%s' ingested: %d candles for %s %ss (%s..%s, symbol_auto=%s, tf_auto=%s)",
                body.name, len(ts_rows), symbol, tf_seconds,
                ts_rows[0]["ts"], ts_rows[-1]["ts"], symbol_detected, tf_detected)
    return {
        "dataset": dataset_summary(row),
        "candles_upserted": inserted_or_updated,
        "detected": {"symbol": symbol_detected, "timeframe": tf_detected},
    }


@router.get("/datasets")
async def list_datasets(limit: int = 50, offset: int = 0,
                        db: AsyncSession = Depends(get_db)):
    limit = max(1, min(limit, 200))
    res = await db.execute(
        select(CsvDataset).order_by(CsvDataset.created_at.desc())
        .offset(max(0, offset)).limit(limit))
    rows = res.scalars().all()
    return {"datasets": [dataset_summary(r) for r in rows], "count": len(rows)}


@router.get("/datasets/{dataset_id}")
async def dataset_detail(dataset_id: str, db: AsyncSession = Depends(get_db)):
    row = await db.get(CsvDataset, dataset_id)
    if not row:
        raise HTTPException(404, "Dataset not found")
    return dataset_summary(row)


@router.delete("/datasets/{dataset_id}")
async def delete_dataset(dataset_id: str, request: Request,
                         ingested: bool = False,
                         db: AsyncSession = Depends(get_db)):
    """Drop a dataset. With `ingested=true`, also delete its candle rows
    (symbol + timeframe + ingested ts range) from the candles table."""
    _require_admin(request)
    row = await db.get(CsvDataset, dataset_id)
    if not row:
        raise HTTPException(404, "Dataset not found")

    candles_deleted = 0
    if ingested:
        res = await db.execute(
            sa_delete(DbCandle).where(
                DbCandle.symbol == row.symbol,
                DbCandle.timeframe == row.timeframe,
                DbCandle.ts >= row.first_ts,
                DbCandle.ts <= row.last_ts))
        candles_deleted = res.rowcount or 0

    await db.delete(row)
    await db.commit()
    logger.info("CSV dataset '%s' deleted (ingested=%s, candles_deleted=%d)",
                row.name, ingested, candles_deleted)
    return {"deleted": dataset_id, "candles_deleted": candles_deleted}
