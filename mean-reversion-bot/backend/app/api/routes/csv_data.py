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

import logging
import uuid
from datetime import datetime, timezone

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

MAX_UPLOAD_BYTES = 10_000_000  # mirrors BacktestRequest.csv_data limit


# ── Schemas ───────────────────────────────────────────────────────────────────

class DatasetUpload(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    symbol: str = Field(..., min_length=1, max_length=32)
    timeframe: str = Field("M5", max_length=8)
    notes: str = Field("", max_length=2000)
    filename: str = Field("", max_length=256)
    csv_content: str = Field(..., max_length=MAX_UPLOAD_BYTES)

    @field_validator("symbol")
    @classmethod
    def _symbol(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("symbol is required")
        return value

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
                422, f"OHLC coherence violated at {datetime.fromtimestamp(row['timestamp'], tz=timezone.utc).isoformat()}")
    return cleaned, duplicates


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("/datasets")
async def upload_dataset(body: DatasetUpload, request: Request,
                         db: AsyncSession = Depends(get_db)):
    """Parse an OHLCV CSV/Excel upload and merge it into the candles table."""
    _require_admin(request)
    try:
        tf_seconds = timeframe_to_seconds(body.timeframe)
        parsed, duplicates = _coerce_rows(parse_uploaded_data(body.csv_content))
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(422, f"Could not parse upload: {exc}") from exc

    ts_rows = [{
        "symbol": body.symbol,
        "timeframe": tf_seconds,
        "ts": datetime.utcfromtimestamp(int(row["timestamp"])),
        "open": float(row["open"]),
        "high": float(row["high"]),
        "low": float(row["low"]),
        "close": float(row["close"]),
        "volume": float(row["volume"]),
    } for row in parsed]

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
        symbol=body.symbol,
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
    logger.info("CSV dataset '%s' ingested: %d candles for %s %ss (%s..%s)",
                body.name, len(ts_rows), body.symbol, tf_seconds,
                ts_rows[0]["ts"], ts_rows[-1]["ts"])
    return {"dataset": dataset_summary(row), "candles_upserted": inserted_or_updated}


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
