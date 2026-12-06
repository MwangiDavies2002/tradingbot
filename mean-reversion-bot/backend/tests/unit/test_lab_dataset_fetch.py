"""Multi-dataset fetch + batch validation.

The Data page allows uploading many datasets at once. These tests guarantee
that afterwards — at any later time — every uploaded dataset can be fetched
back as a list, and that a batch experiment can address all of them at once
while each dataset still loads strictly its own candles (never a merged
cross-instrument series).
"""
import pytest
import pytest_asyncio
from datetime import datetime, timedelta
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.routes import research_lab
from app.database.models import Base, Candle, CsvDataset

# three distinct instruments uploaded via the multi-file flow
N_BARS = 2500          # H1 candles ≈ 104 days — above the lab's ~30-day minimum
BASE_PX = {"EURUSD": 1.10, "XAUUSD": 2050.00, "Germany 40": 18000.00}
START = datetime(2024, 1, 1)


@pytest_asyncio.fixture
async def lab_db(tmp_path):
    """Isolated lab store holding one CsvDataset + H1 candles per instrument."""
    engine = create_async_engine("sqlite+aiosqlite:///" + (tmp_path / "lab.db").as_posix())
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        for i, (symbol, px) in enumerate(BASE_PX.items()):
            db.add(CsvDataset(
                id=f"ds-{i}", name=f"upload {i}: {symbol} H1", symbol=symbol,
                timeframe=3600, row_count=N_BARS, duplicate_rows=0,
                first_ts=START, last_ts=START + timedelta(hours=N_BARS - 1),
                source_filename=f"{symbol.replace(' ', '')}_H1_2024.csv",
                notes="", created_by_role="admin"))
            for b in range(N_BARS):
                drift = (b % 50) * px * 0.0001
                db.add(Candle(symbol=symbol, timeframe=3600,
                              ts=START + timedelta(hours=b),
                              open=px + drift, high=px + drift + px * 0.001,
                              low=px + drift - px * 0.001, close=px + drift,
                              volume=100.0 + b))
        await db.commit()
        yield db
    await engine.dispose()


@pytest.mark.asyncio
async def test_fetch_all_datasets_later(lab_db):
    """Everything uploaded can be listed back in one call, with the metadata
    the experiment builder needs (span, instrument spec, volume probe)."""
    datasets = await research_lab._lab_datasets(lab_db)
    uploaded = [d for d in datasets if d["dataset_id"] != research_lab.GOLD_MT5_DATASET_ID]
    assert {d["symbol"] for d in uploaded} == set(BASE_PX)
    for ds in uploaded:
        assert ds["row_count"] == N_BARS
        assert ds["timeframe_label"] == "H1"
        assert 100 < ds["span_days"] < 110
        assert "instrument_spec" in ds and "has_volume" in ds
        assert ds["dataset_id"]          # addressable for batch runs


@pytest.mark.asyncio
async def test_each_dataset_loads_only_its_own_candles(lab_db):
    """Fetching all later never merges instruments: per-dataset loads stay
    symbol-scoped, chronological, and price-distinct."""
    datasets = await research_lab._lab_datasets(lab_db)
    loaded = {}
    uploaded = [d for d in datasets if d["dataset_id"] != research_lab.GOLD_MT5_DATASET_ID]
    for desc in uploaded:
        ds = await lab_db.get(CsvDataset, desc["dataset_id"])
        records = await research_lab._load_records(lab_db, ds)
        assert len(records) == N_BARS
        epochs = [r[0] for r in records]
        assert epochs == sorted(epochs) and len(set(epochs)) == N_BARS
        px = BASE_PX[ds.symbol]
        closes = [r[4] for r in records]
        assert all(px * 0.5 < c < px * 1.5 for c in closes)
        loaded[desc["symbol"]] = closes
    # the price levels prove no cross-instrument contamination
    assert loaded["XAUUSD"][0] // 10 != loaded["EURUSD"][0] // 10 != \
        loaded["Germany 40"][0] // 10


@pytest.mark.asyncio
async def test_batch_validate_addresses_every_dataset(lab_db):
    """One batch call covers all uploaded datasets and returns one explicit
    verdict per dataset (incompatible datasets are reported, not skipped)."""
    datasets = await research_lab._lab_datasets(lab_db)
    ids = [d["dataset_id"] for d in datasets
           if d["dataset_id"] != research_lab.GOLD_MT5_DATASET_ID]
    result = await research_lab.validate_batch({
        "dataset_ids": ids,
        "config": {"family": "supply_demand", "zone_tf_min": 60,
                   "entry_tf_min": 60, "sides": ["demand", "supply"]},
    }, lab_db)
    assert result["n_datasets"] == len(ids)
    assert {r["dataset_id"] for r in result["results"]} == set(ids)
    for r in result["results"]:
        assert "ready" in r and "name" in r and "symbol" in r
        assert r["ready"], f"{r['symbol']} unexpectedly rejected: {r.get('errors')} {r.get('blockers')}"
    cached_gold = await research_lab.validate_batch({
        "dataset_ids": [research_lab.GOLD_MT5_DATASET_ID],
        "config": {"family": "supply_demand", "zone_tf_min": 60,
                   "entry_tf_min": 60, "sides": ["demand", "supply"]},
    }, lab_db)
    assert not cached_gold["results"][0]["ready"]
    assert "cannot be batch validated" in cached_gold["results"][0]["blockers"][0]
