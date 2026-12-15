"""Connected MT5 XAUUSD M1 as a first-class lab dataset (Part 1 regression).

The generic lab path must accept the connected MT5 XAUUSD M1 cache for any
compatible family — single runs, multi-family batches and multi-dataset
batches — while the dedicated gold path keeps its exclusive behaviour and
incompatible instruments/timeframes stay rejected with explicit reasons.
"""
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.routes import research_lab
from app.database.models import Base, Candle, CsvDataset
from app.quant.lab import service as SVC

GOLD = research_lab.GOLD_MT5_DATASET_ID
N_GOLD_BARS = 3000
T0 = int(datetime(2024, 1, 2, 6, 0, tzinfo=timezone.utc).timestamp())


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def lab_db(tmp_path):
    """Isolated lab store holding one CsvDataset + H1 candles (mirrors the
    multi-dataset upload flow)."""
    engine = create_async_engine("sqlite+aiosqlite:///" + (tmp_path / "lab.db").as_posix())
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        db.add(CsvDataset(
            id="ds-0", name="upload 0: EURUSD H1", symbol="EURUSD",
            timeframe=3600, row_count=2500, duplicate_rows=0,
            first_ts=datetime(2024, 1, 1), last_ts=datetime(2024, 1, 1) + timedelta(hours=2499),
            source_filename="EURUSD_H1_2024.csv", notes="", created_by_role="admin"))
        for b in range(2500):
            db.add(Candle(symbol="EURUSD", timeframe=3600,
                          ts=datetime(2024, 1, 1) + timedelta(hours=b),
                          open=1.10, high=1.101, low=1.099, close=1.10, volume=100.0 + b))
        await db.commit()
        yield db
    await engine.dispose()


def _fake_gold_cache():
    rates = [{"time": T0 + i * 60, "open": 2050.0, "high": 2050.4,
              "low": 2049.6, "close": 2050.1, "tick_volume": 100 + i}
             for i in range(N_GOLD_BARS)]
    meta = {"row_count": N_GOLD_BARS, "first_time": T0,
            "last_time": T0 + 70 * 86400}   # cache spans ~70 days (20-day baseline OK)
    return rates, meta


@pytest.fixture
def gold_cache(monkeypatch):
    """A populated connected-MT5 cache (metadata + rates), cache-only."""
    rates, meta = _fake_gold_cache()
    monkeypatch.setattr(research_lab.GOLD_DATA, "read_cache_metadata",
                        lambda path=None: meta)
    monkeypatch.setattr(research_lab.GOLD_DATA, "load_cached_rates",
                        lambda path=None: (rates, meta))
    return meta


@pytest.fixture
def no_persistence(monkeypatch):
    """Keep run snapshots out of the real run store during API tests."""
    monkeypatch.setattr(SVC, "persist_run_pre", lambda run: None)
    monkeypatch.setattr(SVC, "_persist_status", lambda run: None)
    monkeypatch.setattr(research_lab, "_persist_status", lambda run: None)
    monkeypatch.setattr(SVC, "find_duplicate_run", lambda fp: None)


@pytest.fixture
def sync_threads(monkeypatch):
    """Run worker threads synchronously so start_run is fully observable."""
    class FakeThread:
        def __init__(self, target=None, name=None, daemon=None):
            self._target = target

        def start(self):
            self._target()

    monkeypatch.setattr(research_lab.threading, "Thread", FakeThread)


@pytest.fixture
def execute_recorder(monkeypatch):
    calls = []

    def fake_execute_run(run, records, determinism_check, timeframe_sec, desc,
                         release_lock=True):
        calls.append({"run_id": run["run_id"], "dataset_id": run["dataset_id"],
                      "n_records": len(records), "timeframe_sec": timeframe_sec,
                      "symbol": desc["symbol"], "release_lock": release_lock,
                      "records": records})
        if release_lock:
            research_lab._running = False

    monkeypatch.setattr(research_lab, "_execute_run", fake_execute_run)
    return calls


@pytest.fixture(autouse=True)
def reset_running():
    yield
    research_lab._running = False


# ── cache reading ─────────────────────────────────────────────────────────────

def test_gold_cache_records_shape(gold_cache):
    recs = research_lab._gold_cache_records()
    assert len(recs) == N_GOLD_BARS
    r = recs[0]
    assert isinstance(r[0], int) and r[0] == T0
    assert all(isinstance(r[i], float) for i in range(1, 6))
    assert all(a[0] < b[0] for a, b in zip(recs, recs[1:]))


def test_gold_cache_records_empty_raises(monkeypatch):
    monkeypatch.setattr(research_lab.GOLD_DATA, "load_cached_rates", lambda path=None: None)
    with pytest.raises(RuntimeError, match="cache is empty"):
        research_lab._gold_cache_records()
    monkeypatch.setattr(research_lab.GOLD_DATA, "load_cached_rates",
                        lambda path=None: ([], {}))
    with pytest.raises(RuntimeError, match="cache is empty"):
        research_lab._gold_cache_records()


# ── generic families on the connected MT5 cache ───────────────────────────────

@pytest.mark.asyncio
async def test_generic_family_accepted_on_gold_dataset(lab_db, gold_cache, no_persistence,
                                                       sync_threads, execute_recorder):
    body = research_lab.RunRequest(
        dataset_id=GOLD, config={"family": "drive_reversal", "name": "gold generic run"})
    resp = await research_lab.start_run(body, db=lab_db)

    assert resp["rejected"] == []
    assert len(resp["runs"]) == 1
    run = resp["runs"][0]
    assert run["dataset_id"] == GOLD
    assert run["symbol"] == "XAUUSD"
    assert run["family"] == "drive_reversal"

    assert len(execute_recorder) == 1
    call = execute_recorder[0]
    assert call["dataset_id"] == GOLD
    assert call["n_records"] == N_GOLD_BARS      # the cache's candles, really used
    assert call["timeframe_sec"] == 60           # M1
    assert call["symbol"] == "XAUUSD"
    assert call["release_lock"] is True


@pytest.mark.asyncio
async def test_multi_family_batch_on_gold_dataset(lab_db, gold_cache, no_persistence,
                                                  sync_threads, execute_recorder):
    body = research_lab.RunRequest(
        dataset_ids=[GOLD],
        configs=[{"family": "drive_reversal"}, {"family": "mean_reversion"}])
    resp = await research_lab.start_run(body, db=lab_db)

    assert resp["rejected"] == []
    assert len(resp["runs"]) == 2
    assert {r["family"] for r in resp["runs"]} == {"drive_reversal", "mean_reversion"}
    assert len(execute_recorder) == 2
    for call in execute_recorder:
        assert call["dataset_id"] == GOLD
        assert call["n_records"] == N_GOLD_BARS
        assert call["timeframe_sec"] == 60
    assert [c["release_lock"] for c in execute_recorder] == [False, True]


@pytest.mark.asyncio
async def test_mixed_gold_and_csv_batch_uses_each_own_dataset(lab_db, gold_cache,
                                                              no_persistence, sync_threads,
                                                              execute_recorder):
    """The gold cache and an uploaded CSV are separate runs; each keeps its own
    candles and an incompatible combination is rejected with a reason."""
    body = research_lab.RunRequest(
        dataset_ids=[GOLD, "ds-0"], config={"family": "drive_reversal"})
    resp = await research_lab.start_run(body, db=lab_db)

    # drive_reversal needs bars ≤ 900s: the H1 CSV is rejected explicitly,
    # the M1 gold cache runs
    assert len(execute_recorder) == 1
    assert execute_recorder[0]["dataset_id"] == GOLD
    assert execute_recorder[0]["n_records"] == N_GOLD_BARS   # not the CSV's 2500 bars
    assert len(resp["rejected"]) == 1
    rej = resp["rejected"][0]
    assert rej["dataset_id"] == "ds-0" and rej["reason"] == "incompatible"
    assert rej["blockers"]                      # explicit incompatibility reason


@pytest.mark.asyncio
async def test_empty_gold_cache_rejected_with_reason(lab_db, no_persistence, sync_threads,
                                                     monkeypatch):
    monkeypatch.setattr(research_lab.GOLD_DATA, "read_cache_metadata", lambda path=None: None)
    body = research_lab.RunRequest(dataset_id=GOLD, config={"family": "drive_reversal"})
    with pytest.raises(HTTPException) as ei:
        await research_lab.start_run(body, db=lab_db)
    detail = ei.value.detail
    assert detail["rejected"][0]["dataset_id"] == GOLD
    assert "2,000" in detail["rejected"][0]["reason"]


# ── the dedicated gold path keeps its exclusive behaviour ─────────────────────

@pytest.mark.asyncio
async def test_dedicated_gold_family_still_uses_dedicated_path(lab_db, gold_cache,
                                                               no_persistence, sync_threads,
                                                               execute_recorder,
                                                               monkeypatch):
    gold_calls = []

    def fake_gold_worker(run, release_lock=True):
        gold_calls.append((run["family"], release_lock))
        if release_lock:
            research_lab._running = False

    monkeypatch.setitem(research_lab.GOLD_WORKERS, "gold_breakout_reversal", fake_gold_worker)
    body = research_lab.RunRequest(dataset_id=GOLD,
                                   config={"family": "gold_breakout_reversal"})
    resp = await research_lab.start_run(body, db=lab_db)

    assert resp["rejected"] == []
    assert len(resp["runs"]) == 1
    assert resp["runs"][0]["dataset_id"] == GOLD
    assert gold_calls == [("gold_breakout_reversal", True)]
    assert execute_recorder == []               # generic engine NOT used


@pytest.mark.asyncio
async def test_gold_v3_mixed_batch_runs_on_cache_and_rejects_other_datasets(
        lab_db, gold_cache, no_persistence, sync_threads, execute_recorder, monkeypatch):
    """v3 keeps running on the MT5 cache even when other datasets are selected;
    the non-cache dataset is rejected per-combination with an explicit reason
    instead of blocking the whole request."""
    v3_calls = []

    def fake_v3_worker(run, release_lock=True):
        v3_calls.append((run["family"], run["dataset_id"], release_lock))

    monkeypatch.setitem(research_lab.GOLD_WORKERS, "gold_liquidity_trading_v3", fake_v3_worker)
    body = research_lab.RunRequest(
        dataset_ids=[GOLD, "ds-0"], config={"family": "gold_liquidity_trading_v3"})
    resp = await research_lab.start_run(body, db=lab_db)

    assert len(resp["runs"]) == 1
    assert resp["runs"][0]["family"] == "gold_liquidity_trading_v3"
    assert resp["runs"][0]["dataset_id"] == GOLD
    assert v3_calls == [("gold_liquidity_trading_v3", GOLD, True)]
    assert execute_recorder == []                      # generic engine NOT used for v3
    assert len(resp["rejected"]) == 1
    rej = resp["rejected"][0]
    assert rej["dataset_id"] == "ds-0"
    assert "connected MT5 XAUUSD M1 cache" in rej["reason"]


@pytest.mark.asyncio
async def test_gold_family_mixed_with_generic_family_on_cache(
        lab_db, gold_cache, no_persistence, sync_threads, execute_recorder, monkeypatch):
    """A gold family + a generic family on the MT5 cache: the gold family runs
    via its dedicated engine, the generic family via the lab engine."""
    v3_calls = []

    def fake_v3_worker(run, release_lock=True):
        v3_calls.append((run["family"], release_lock))

    monkeypatch.setitem(research_lab.GOLD_WORKERS, "gold_liquidity_trading_v3", fake_v3_worker)
    body = research_lab.RunRequest(
        dataset_ids=[GOLD],
        configs=[{"family": "gold_liquidity_trading_v3"}, {"family": "drive_reversal"}])
    resp = await research_lab.start_run(body, db=lab_db)

    assert resp["rejected"] == []
    assert len(resp["runs"]) == 2
    assert {r["family"] for r in resp["runs"]} == {"gold_liquidity_trading_v3", "drive_reversal"}
    assert v3_calls == [("gold_liquidity_trading_v3", False)]   # not the last run
    assert len(execute_recorder) == 1
    assert execute_recorder[0]["dataset_id"] == GOLD
    assert execute_recorder[0]["n_records"] == N_GOLD_BARS
    assert execute_recorder[0]["release_lock"] is True


@pytest.mark.asyncio
async def test_gold_family_rejected_on_non_cache_dataset(lab_db, gold_cache, no_persistence,
                                                         sync_threads, execute_recorder):
    body = research_lab.RunRequest(dataset_id="ds-0",
                                   config={"family": "gold_breakout_reversal"})
    with pytest.raises(HTTPException) as ei:
        await research_lab.start_run(body, db=lab_db)
    detail = ei.value.detail
    assert detail["rejected"][0]["dataset_id"] == "ds-0"
    assert "connected MT5 XAUUSD M1 cache" in detail["rejected"][0]["reason"]
    assert execute_recorder == []


# ── instrument/timeframe validation stays intact ──────────────────────────────

def test_validate_rejects_wrong_symbol_for_gold_family(gold_cache):
    from app.api.routes.research_lab import _gold_descriptor
    desc = dict(_gold_descriptor(), symbol="EURUSD")
    verdict = SVC.validate_config(
        SVC.normalize_config({"family": "gold_breakout_reversal"}), desc, 60)
    assert not verdict["ready"]
    assert any("XAUUSD" in e for e in verdict["errors"])


def test_validate_rejects_wrong_timeframe_for_gold_family(gold_cache):
    from app.api.routes.research_lab import _gold_descriptor
    verdict = SVC.validate_config(
        SVC.normalize_config({"family": "gold_breakout_reversal"}),
        _gold_descriptor(), 3600)
    assert not verdict["ready"]
    assert any("M1" in e for e in verdict["errors"])
