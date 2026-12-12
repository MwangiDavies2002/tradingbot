from __future__ import annotations

import csv
import asyncio
import io
import json
import logging
import uuid
import base64
from datetime import datetime, timedelta, timezone
from dataclasses import fields
from typing import Any, List, Optional, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db
from app.api.json_safety import sanitize_finite
from app.database.models import BacktestResult, Candle as DbCandle, User
from app.database.models import CsvDataset as DbCsvDataset
from app.api.security import get_current_user
from app.core.engine.signal_engine import SignalEngine, EngineConfig
from app.backtesting.backtest_engine import BacktestEngine
from app.core.lsl.lsl_detector import Candle as DetectorCandle
from app.data.historical_fetcher import ensure_candles_for_symbols

logger = logging.getLogger(__name__)

router = APIRouter()

TIMEFRAME_SECONDS = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H2": 7200,
    "H4": 14400,
    "H6": 21600,
    "D1": 86400,
}


def timeframe_to_seconds(timeframe: str) -> int:
    value = str(timeframe or "").strip().upper().replace(" ", "")
    if value in TIMEFRAME_SECONDS:
        return TIMEFRAME_SECONDS[value]
    if value.endswith("M") and value[:-1].isdigit():
        return int(value[:-1]) * 60
    if value.endswith("H") and value[:-1].isdigit():
        return int(value[:-1]) * 3600
    raise ValueError(f"Unsupported timeframe: {timeframe}")


def _parse_epoch_timestamp(value: Any) -> int:
    if value is None:
        raise ValueError("Missing timestamp value")
    if isinstance(value, (int, float)):
        seconds = float(value)
    else:
        text = str(value).strip()
        if text.isdigit() or (text.startswith('-') and text[1:].isdigit()):
            seconds = float(int(text))
        else:
            try:
                parsed_dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                try:
                    parsed_dt = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    raise ValueError(f"Unsupported timestamp format: {value}") from None
            if parsed_dt.tzinfo is None:
                # Naive datetimes are interpreted as UTC — the candle store's
                # naive-UTC convention — never the server's local timezone.
                parsed_dt = parsed_dt.replace(tzinfo=timezone.utc)
            return int(parsed_dt.timestamp())
    # Epoch in milliseconds is a common export format — normalize to seconds.
    if seconds > 1e11:
        seconds /= 1000.0
    return int(seconds)


def _safe_float(value: Any) -> float:
    if value in (None, ""):
        raise ValueError("Missing numeric value")
    return float(value)


def parse_csv_rows(csv_text: str) -> list[dict[str, Any]]:
    """Parse historical OHLCV CSV into row dictionaries."""
    text = (csv_text or "").strip()
    if not text:
        raise ValueError("CSV data is empty")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV header is missing")

    normalized = {str(name).strip().lower(): name for name in reader.fieldnames}
    aliases = {
        "timestamp": ["timestamp", "time", "date", "datetime", "ts"],
        "open": ["open", "o"],
        "high": ["high", "h"],
        "low": ["low", "l"],
        "close": ["close", "c"],
        "volume": ["volume", "vol", "v"],
    }
    mapping = {}
    for target, candidates in aliases.items():
        for candidate in candidates:
            if candidate in normalized:
                mapping[target] = normalized[candidate]
                break
    missing = [name for name in ["timestamp", "open", "high", "low", "close"] if name not in mapping]
    if missing:
        raise ValueError(f"CSV is missing required OHLC columns: {', '.join(missing)}")

    rows: list[dict[str, Any]] = []
    try:
        for row in reader:
            if row is None:
                continue
            parsed = {
                "timestamp": _parse_epoch_timestamp(row.get(mapping["timestamp"])),
                "open": _safe_float(row.get(mapping["open"])),
                "high": _safe_float(row.get(mapping["high"])),
                "low": _safe_float(row.get(mapping["low"])),
                "close": _safe_float(row.get(mapping["close"])),
                "volume": _safe_float(row.get(mapping.get("volume"), 0) or 0),
            }
            rows.append(parsed)
    except csv.Error as exc:
        raise ValueError(f"CSV parsing failed: {exc}") from exc
    if not rows:
        raise ValueError("CSV did not contain any candle rows")
    rows.sort(key=lambda r: r["timestamp"])
    return rows


MAX_UPLOAD_FIELD_BYTES = 100_000_000
# Process-global: allow very large single fields (Excel/Parquet base64 data
# URLs, long metadata lines in broker exports) instead of python's 128 KB
# csv default crashing uploads with _csv.Error.
csv.field_size_limit(MAX_UPLOAD_FIELD_BYTES)


def parse_uploaded_data(payload: str) -> list[dict[str, Any]]:
    """Parse CSV text, or a base64 data URL containing an Excel workbook or a
    Parquet file (`data:application/vnd.apache.parquet;base64,...`)."""
    if payload.startswith("data:"):
        mime, _, b64 = payload.partition(",")
        try:
            raw = base64.b64decode(b64)
            import pandas as pd
            if "parquet" in mime:
                return parse_csv_rows(
                    pd.read_parquet(io.BytesIO(raw)).to_csv(index=False))
            return parse_csv_rows(pd.read_excel(io.BytesIO(raw)).to_csv(index=False))
        except Exception as exc:
            raise ValueError(f"Could not read Excel/Parquet upload: {exc}") from exc
    return parse_csv_rows(payload)


def rows_to_candles(rows: list[dict[str, Any]]) -> List[DetectorCandle]:
    candles: List[DetectorCandle] = []
    for row in rows:
        candles.append(
            DetectorCandle(
                timestamp=int(row["timestamp"]),
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                volume=float(row["volume"]),
            )
        )
    if len(candles) < 20:
        raise ValueError("At least 20 candles are required for a valid backtest")
    from app.data.validation import validate_candles
    validate_candles(candles)
    return candles


def generate_mock_candles(symbol: str, timeframe: str, days: int) -> List[DetectorCandle]:
    """Fallback generator for backtesting if no real data is available."""
    import random
    import time

    candles = []
    now = int(time.time())
    interval = timeframe_to_seconds(timeframe)
    start_ts = now - (days * 24 * 3600)
    price = 1000.0 if "100" in symbol else 500.0

    for i in range(max(60, days * 24 * 60 // int(interval / 60))):
        ts = start_ts + (i * interval)
        change = price * random.uniform(-0.015, 0.015)
        open_p = price
        high_p = price + abs(price * random.uniform(0, 0.02))
        low_p = price - abs(price * random.uniform(0, 0.02))
        close_p = price + change
        vol = random.uniform(500, 5000)
        candles.append(
            DetectorCandle(
                timestamp=ts,
                open=open_p,
                high=high_p,
                low=low_p,
                close=close_p,
                volume=vol,
            )
        )
        price = close_p
    return candles


async def load_candles_for_symbol(
    db: AsyncSession,
    symbol: str,
    timeframe: str,
    days: int,
    csv_payload: Optional[str] = None,
) -> List[DetectorCandle]:
    if csv_payload:
        rows = parse_uploaded_data(csv_payload)
        return rows_to_candles(rows)

    tf_seconds = timeframe_to_seconds(timeframe)
    cutoff = datetime.utcnow() - timedelta(days=days)
    stmt = (
        select(DbCandle)
        .where(DbCandle.symbol == symbol, DbCandle.timeframe == tf_seconds, DbCandle.ts >= cutoff)
        .order_by(DbCandle.ts.asc())
    )
    res = await db.execute(stmt)
    rows = res.scalars().all()

    if not rows:
        raise ValueError("No historical candles available; import real data before backtesting")

    return [
        DetectorCandle(
            timestamp=int(row.ts.timestamp()),
            open=float(row.open),
            high=float(row.high),
            low=float(row.low),
            close=float(row.close),
            volume=float(row.volume),
        )
        for row in rows
    ]


async def load_candles_for_dataset(db: AsyncSession, dataset) -> List[DetectorCandle]:
    """Load candles covered by an uploaded CSV dataset (its recorded time range)."""
    stmt = (
        select(DbCandle)
        .where(DbCandle.symbol == dataset.symbol, DbCandle.timeframe == dataset.timeframe,
               DbCandle.ts >= dataset.first_ts, DbCandle.ts <= dataset.last_ts)
        .order_by(DbCandle.ts.asc())
    )
    res = await db.execute(stmt)
    rows = res.scalars().all()
    if not rows:
        raise ValueError("Dataset candles are no longer in the database (purged?)")
    return [
        DetectorCandle(
            timestamp=int(row.ts.timestamp()),
            open=float(row.open),
            high=float(row.high),
            low=float(row.low),
            close=float(row.close),
            volume=float(row.volume or 0),
        )
        for row in rows
    ]


class BacktestRequest(BaseModel):
    data_source: Literal['deriv', 'mt5'] = 'deriv'
    dataset_id: Optional[str] = Field(None, max_length=64,
                                      description="Uploaded CSV dataset to run against (overrides data_source)")
    symbols: List[str] = Field(..., min_length=1, max_length=1, description="One pair/instrument per run")
    timeframe: str = "M5"
    days: int = Field(7, ge=1, le=90)
    initial_balance: float = Field(10000.0, gt=0, le=10000000)
    csv_data: Optional[str] = Field(None, max_length=100000000)
    slippage_pct: float = Field(0.0005, ge=0, le=0.05)
    spread_price: float = Field(0, ge=0, le=1000)
    commission: float = Field(0, ge=0, le=1000)

    # Strategy selection
    use_zscore: bool = True
    use_bb: bool = True
    use_rsi: bool = True
    use_vwap: bool = True
    use_stoch: bool = True
    use_lsl: bool = True
    use_smc: bool = True
    use_volume: bool = True
    use_hurst: bool = True
    use_linear_regression: bool = False
    use_tree_model: bool = False
    use_time_series_nn: bool = False
    use_smt: bool = False
    use_day_levels: bool = False
    use_candle_reversal: bool = False
    use_candle_continuation: bool = False
    use_crt: bool = False
    model_strategy: Literal['none', 'linear_regression', 'tree', 'time_series_nn', 'logistic_regression'] = 'none'

    @model_validator(mode="after")
    def validate_model_selection(self):
        if self.data_source == 'mt5' and not self.csv_data:
            if not self.symbols[0].strip() or self.symbols[0] != self.symbols[0].strip():
                raise ValueError('MT5 history requires an exact broker symbol')
            if self.timeframe not in ('M1', 'M5', 'M15', 'M30', 'H1', 'H4'):
                raise ValueError('MT5 history requires M1/M5/M15/M30/H1/H4')
        EngineConfig(model_strategy=self.model_strategy,
                     use_linear_regression=self.use_linear_regression,
                     use_time_series_nn=self.use_time_series_nn)
        return self

    min_confluence: int = Field(6, ge=1, le=20)
    strategy_versions: dict[str, Literal['python_mt5', 'pine']] = Field(default_factory=dict)
    news_only: bool = False
    combination_id: Optional[str] = None


class BacktestReportResponse(BaseModel):
    run_id: str
    symbol: str
    total_trades: int
    win_rate: float
    profit_factor: float
    sharpe_ratio: float
    max_drawdown: float
    total_pnl: float
    total_pnl_pct: float
    equity_curve: List[dict]


@router.post("/run")
async def run_backtest(
    req: BacktestRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Run a backtest for the selected symbols and strategy configuration."""
    if req.use_smt:
        raise HTTPException(422, "Python SMT requires comparison-market history, which is unavailable. Disable SMT or use TradingView with an explicit comparison symbol.")
    results = []

    dataset = None
    if req.dataset_id:
        dataset = await db.get(DbCsvDataset, req.dataset_id)
        if not dataset:
            raise HTTPException(404, f"Uploaded dataset {req.dataset_id} not found")
        if dataset.symbol != req.symbols[0]:
            raise HTTPException(422, f"Dataset symbol mismatch: '{dataset.symbol}' (dataset) vs '{req.symbols[0]}'")
        if dataset.timeframe != timeframe_to_seconds(req.timeframe):
            raise HTTPException(422, f"Dataset timeframe mismatch: {dataset.timeframe}s (dataset) vs {req.timeframe}")

    try:
        # Fetch real historical data from Deriv and cache it, unless CSV was provided
        if req.news_only or any(v == "pine" for v in req.strategy_versions.values()):
            raise ValueError("News-only and Pine execution are not modeled by this Python backtest")
        mt5_candles = None
        if req.dataset_id:
            pass  # candles come from the uploaded dataset's time range in the DB
        elif req.data_source == 'mt5' and not req.csv_data:
            from app.api.routes.mt5 import get_runner, local_only
            local_only(request)
            mt5_candles = rows_to_candles(await asyncio.to_thread(get_runner(request).history, req.timeframe, req.days, req.symbols[0]))
        elif not req.csv_data:
            tf_seconds = timeframe_to_seconds(req.timeframe)
            await ensure_candles_for_symbols(req.symbols, tf_seconds, req.days)

        for symbol in req.symbols:
            if dataset is not None:
                # Uploaded dataset path: read exactly the ingested time range.
                if symbol != dataset.symbol:
                    raise ValueError(f"Dataset symbol mismatch: '{dataset.symbol}' vs '{symbol}'")
                candles = await load_candles_for_dataset(db, dataset)
            else:
                candles = mt5_candles if mt5_candles is not None else await load_candles_for_symbol(db, symbol, req.timeframe, req.days, req.csv_data)
            config = EngineConfig(
                use_zscore=req.use_zscore,
                use_bb=req.use_bb,
                use_rsi=req.use_rsi,
                use_vwap=req.use_vwap,
                use_stoch=req.use_stoch,
                use_lsl=req.use_lsl,
                use_smc=req.use_smc,
                use_volume=req.use_volume,
                use_hurst=req.use_hurst,
                use_linear_regression=req.use_linear_regression,
                use_tree_model=req.use_tree_model or req.model_strategy == "tree",
                use_time_series_nn=req.use_time_series_nn,
                use_smt=req.use_smt,
                use_day_levels=req.use_day_levels,
                use_candle_reversal=req.use_candle_reversal,
                use_candle_continuation=req.use_candle_continuation,
                use_crt=req.use_crt,
                model_strategy=req.model_strategy,
                min_confluence=req.min_confluence,
            )

            signal_engine = SignalEngine(config=config)
            signal_engine.initialise(req.initial_balance)

            bt_engine = BacktestEngine(
                signal_engine=signal_engine,
                initial_balance=req.initial_balance,
                slippage_pct=req.slippage_pct, spread_pips=req.spread_price,
                commission=req.commission,
            )

            report = await asyncio.to_thread(bt_engine.run, candles, symbol=symbol, timeframe=req.timeframe)

            run_id = str(uuid.uuid4())[:8]
            user_id = getattr(current_user, "id", None)
            if hasattr(current_user, "dependency") or not isinstance(user_id, int):
                user_id = getattr(getattr(request, "state", None), "user_id", None)
            db_res = BacktestResult(
                run_id=run_id,
                user_id=user_id,
                combination_id=req.model_dump().get("combination_id"), # If provided
                symbol=symbol,
                timeframe=req.timeframe,
                date_from=datetime.fromtimestamp(candles[0].timestamp),
                date_to=datetime.fromtimestamp(candles[-1].timestamp),
                total_trades=len(report.trades),
                winning_trades=len([t for t in report.trades if t.won]),
                losing_trades=len([t for t in report.trades if not t.won]),
                win_rate=report.win_rate,
                profit_factor=report.profit_factor,
                sharpe_ratio=report.sharpe_ratio,
                max_drawdown=report.max_drawdown_pct,
                total_pnl=report.total_pnl,
                total_pnl_pct=report.total_pnl_pct,
                
                # Intelligence (Phase 4)
                expectancy_r=getattr(report, "expectancy_r", None),
                expectancy_r_lb=getattr(report, "expectancy_r_lb", None),
                mae_avg=getattr(report, "mae_avg", None),
                mfe_avg=getattr(report, "mfe_avg", None),
                exit_efficiency=getattr(report, "exit_efficiency", None),
                market_analysis_json=getattr(report, "market_analysis", None),
                feedback_json=getattr(report, "feedback", []),

                params_json={**req.model_dump(exclude={"csv_data"}),
                             "input_source": ('dataset' if req.dataset_id
                                              else 'import' if req.csv_data else req.data_source),
                             "dataset_name": dataset.name if dataset is not None else None,
                             "provenance": report.metadata},
                equity_curve_json=report.equity_curve,
                trades_json=[
                    {
                        "id": t.trade_id,
                        "dir": t.direction,
                        "entry": t.entry_price,
                        "exit": t.exit_price,
                        "pnl": t.pnl,
                        "reason": t.close_reason,
                    }
                    for t in report.trades
                ],
            )
            db.add(db_res)

            candle_data = [{"ts": c.timestamp, "open": c.open, "high": c.high, "low": c.low, "close": c.close, "volume": c.volume} for c in candles]
            results.append(
                {
                    "run_id": run_id,
                    "data_source": 'import' if req.csv_data else req.data_source,
                    "metadata": report.metadata,
                    "symbol": symbol,
                    "total_trades": len(report.trades),
                    "win_rate": report.win_rate,
                    "profit_factor": report.profit_factor,
                    "sharpe_ratio": report.sharpe_ratio,
                    "max_drawdown": report.max_drawdown_pct,
                    "total_pnl": report.total_pnl,
                    "total_pnl_pct": report.total_pnl_pct,
                    "equity_curve": report.equity_curve,
                    "candles": candle_data[-200:],
                    "trades": [{"id": t.trade_id, "direction": t.direction, "entry": t.entry_price, "exit": t.exit_price, "pnl": t.pnl, "reason": t.close_reason} for t in report.trades],
                }
            )

        await db.commit()
        return sanitize_finite(results)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(422, str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        await db.rollback()
        logger.exception("Backtest failed | symbols=%s | timeframe=%s", req.symbols, req.timeframe)
        raise HTTPException(status_code=500, detail=f"Backtest failed: {exc}") from exc


@router.post("/research")
async def run_research(req: BacktestRequest):
    """Bounded offline research; never fetches data or starts a broker worker."""
    if not req.csv_data:
        raise HTTPException(422, "Research requires an explicit historical CSV dataset")
    if req.news_only or any(v == "pine" for v in req.strategy_versions.values()):
        raise HTTPException(422, "News-only and Pine execution are not modeled in Python research")
    from app.backtesting.research import research_report
    candles = rows_to_candles(parse_uploaded_data(req.csv_data))
    if len(candles) > 10000:
        raise HTTPException(422, "Research API accepts at most 10,000 candles")
    names = {f.name for f in fields(EngineConfig)}
    try:
        config = EngineConfig(**{k: v for k, v in req.model_dump().items() if k in names})
        return await asyncio.to_thread(research_report, candles, config, req.symbols[0], req.timeframe,
            initial_balance=req.initial_balance, slippage_pct=req.slippage_pct,
            spread_pips=req.spread_price, commission=req.commission)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/import")
async def import_backtest_csv(req: BacktestRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """Accept raw CSV import data and run a backtest using it."""
    if not req.csv_data:
        raise HTTPException(status_code=400, detail="CSV data is required for import mode")
    return await run_backtest(req, request, db)


@router.get("/results")
async def get_backtest_results(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Fetch recent backtest runs."""
    stmt = select(BacktestResult).where(BacktestResult.user_id == current_user.id).order_by(desc(BacktestResult.run_at)).limit(10)
    res = await db.execute(stmt)
    items = res.scalars().all()
    return [
        {
            "run_id": item.run_id,
            "data_source": (item.params_json or {}).get('input_source', 'unknown'),
            "symbol": item.symbol,
            "timeframe": item.timeframe,
            "run_at": item.run_at.isoformat() if item.run_at else None,
            "total_pnl": item.total_pnl,
            "total_pnl_pct": item.total_pnl_pct,
            "win_rate": item.win_rate,
            "sharpe_ratio": item.sharpe_ratio,
            "max_drawdown": item.max_drawdown,
            "total_trades": item.total_trades,
            "equity_curve": sanitize_finite(item.equity_curve_json or []),
        }
        for item in items
    ]
