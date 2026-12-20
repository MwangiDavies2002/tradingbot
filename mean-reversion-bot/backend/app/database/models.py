"""
models.py
────────────────────────────────────────────────────────────────────────────────
Database Models — SQLAlchemy ORM
────────────────────────────────────────────────────────────────────────────────

WHAT THIS DOES:
    Defines all database tables as SQLAlchemy ORM models.
    Used by Alembic for migrations and by the app for all DB reads/writes.

    TABLES:
        trades          Full trade ledger — every open/close recorded
        signals         Every signal evaluated (fired or skipped)
        candles         OHLCV price history (TimescaleDB hypertable)
        liquidity_zones Mapped swing/OB/FVG zones per instrument
        equity_snapshots Balance snapshots for equity curve
        bot_events      System events, circuit breaker logs, errors
        config          Key-value bot configuration store
        backtest_results Stored backtest run outputs

    TimescaleDB:
        The `candles` table uses TimescaleDB's create_hypertable() for
        time-series partitioning. Run the migration SQL after table creation:
            SELECT create_hypertable('candles', 'timestamp');
        This gives 10-100× faster range queries on time-series data.
────────────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger, Boolean, Column, DateTime, Float, Index,
    Integer, JSON, LargeBinary, String, Text, UniqueConstraint, ForeignKey, DDL, event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped


class Base(DeclarativeBase):
    pass


class User(Base):
    """
    Application user account.
    Stores authentication details and Deriv API credentials.
    """
    __tablename__ = "users"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    email           = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    
    # Deriv connection (stored per user)
    deriv_api_key   = Column(String(255), nullable=True)
    deriv_account_id = Column(String(64), nullable=True)
    
    is_active       = Column(Boolean, default=True)
    created_at      = Column(DateTime, nullable=False, default=datetime.utcnow)
    last_login      = Column(DateTime, nullable=True)

    def __repr__(self) -> str:
        return f"<User {self.email}>"


class ResearchFamily(Base):
    __tablename__ = "research_families"
    family_id = Column(String(32), primary_key=True)
    name = Column(String(128), nullable=False, index=True)
    hypothesis = Column(Text, nullable=False)
    trial_keys = Column(JSON, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    created_by_role = Column(String(16), nullable=False)


class ResearchRun(Base):
    __tablename__ = "research_runs"
    run_id = Column(String(32), primary_key=True)
    family_id = Column(String(32), ForeignKey("research_families.family_id"), nullable=False, index=True)
    trial_key = Column(String(64), nullable=False)
    name = Column(String(128), nullable=False)
    operation = Column(String(64), nullable=False, index=True)
    dataset_version = Column(String(256), nullable=False)
    parent_run_id = Column(String(32), ForeignKey("research_runs.run_id"), nullable=True)
    request_hash = Column(String(64), nullable=False)
    implementation_hash = Column(String(64), nullable=False)
    runtime = Column(JSON, nullable=False)
    input_payload = Column(JSON, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    created_by_role = Column(String(16), nullable=False)
    __table_args__ = (UniqueConstraint("family_id", "trial_key", name="uq_research_family_trial"),)


class ResearchOutcome(Base):
    __tablename__ = "research_outcomes"
    run_id = Column(String(32), ForeignKey("research_runs.run_id"), primary_key=True)
    status = Column(String(16), nullable=False, index=True)
    report = Column(JSON, nullable=True)
    artifact_hash = Column(String(64), nullable=True)
    error = Column(Text, nullable=True)
    completed_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_by_role = Column(String(16), nullable=False)


class InstrumentRevision(Base):
    __tablename__ = "instrument_revisions"
    spec_hash = Column(String(64), primary_key=True)
    instrument_id = Column(String(128), nullable=False, index=True)
    venue = Column(String(64), nullable=False, index=True)
    venue_symbol = Column(String(64), nullable=False)
    revision = Column(String(64), nullable=False)
    spec = Column(JSON, nullable=False)
    registered_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    registered_by_role = Column(String(16), nullable=False)
    __table_args__ = (UniqueConstraint("venue", "venue_symbol", "revision", name="uq_instrument_venue_revision"),)


# Enforce append-only records for development create_all as well as migrations.
for _table in (ResearchFamily.__table__, ResearchRun.__table__, ResearchOutcome.__table__, InstrumentRevision.__table__):
    for _verb in ("UPDATE", "DELETE"):
        event.listen(_table, "after_create", DDL(
            f"CREATE TRIGGER {_table.name}_no_{_verb.lower()} BEFORE {_verb} ON {_table.name} "
            "BEGIN SELECT RAISE(ABORT, 'Research records are append-only'); END"
        ).execute_if(dialect="sqlite"))
    event.listen(_table, "after_create", DDL(
        "CREATE OR REPLACE FUNCTION reject_research_mutation() RETURNS trigger LANGUAGE plpgsql AS $$ "
        "BEGIN RAISE EXCEPTION 'Research records are append-only'; END; $$"
    ).execute_if(dialect="postgresql"))
    event.listen(_table, "after_create", DDL(
        f"CREATE TRIGGER {_table.name}_immutable BEFORE UPDATE OR DELETE ON {_table.name} "
        "FOR EACH ROW EXECUTE FUNCTION reject_research_mutation()"
    ).execute_if(dialect="postgresql"))


class TradingControl(Base):
    __tablename__ = "trading_control"
    scope = Column(String(96), primary_key=True)
    enabled = Column(Boolean, nullable=False, default=False)
    reset_version = Column(Integer, nullable=False, default=0)
    reset_applied = Column(Integer, nullable=False, default=0)
    heartbeat = Column(DateTime, nullable=True)
    recovery_error = Column(Text, nullable=True)
    risk_state = Column(JSON, nullable=False, default=dict)


class ExecutionRecord(Base):
    __tablename__ = "execution_records"
    trade_id = Column(String(32), primary_key=True)
    scope = Column(String(96), nullable=False, index=True)
    status = Column(String(16), nullable=False)
    payload = Column(JSON, nullable=False)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class DecisionReceipt(Base):
    __tablename__ = "decision_receipts"
    fingerprint = Column(String(64), primary_key=True)
    trade_id = Column(String(32), nullable=False, unique=True)


# ─── Trades ───────────────────────────────────────────────────────────────────

class Trade(Base):
    """
    Complete record of every trade from signal to close.
    One row per trade — inserted on open, updated on close.
    """
    __tablename__ = "trades"

    id               = Column(Integer,  primary_key=True, autoincrement=True)
    user_id          = Column(Integer,  ForeignKey("users.id"), nullable=True, index=True)
    trade_id         = Column(String(32),  unique=True, nullable=False, index=True)
    contract_id      = Column(BigInteger,  nullable=True,  index=True)

    # Instrument
    symbol           = Column(String(32),  nullable=False, index=True)
    timeframe        = Column(String(8),   nullable=False)
    direction        = Column(String(8),   nullable=False)   # "buy" / "sell"
    contract_type    = Column(String(16),  nullable=False)   # MULTUP / MULTDOWN
    instrument_type  = Column(String(16),  nullable=True)    # volatility / boom_500 / etc.

    # Prices
    entry_price      = Column(Float,    nullable=False)
    exit_price       = Column(Float,    nullable=True)
    stop_loss        = Column(Float,    nullable=False)
    take_profit      = Column(Float,    nullable=False)

    # Money
    stake            = Column(Float,    nullable=False)
    pnl              = Column(Float,    nullable=True)
    pnl_pct          = Column(Float,    nullable=True)

    # Signal quality
    confluence_score = Column(Integer,  nullable=False, default=0)
    reason_code      = Column(String(64), nullable=False, default="")
    breakdown_json   = Column(JSON,     nullable=True)   # Full ScoreBreakdown dict

    # Indicator snapshots at entry
    z_score          = Column(Float,    nullable=True)
    rsi_value        = Column(Float,    nullable=True)
    bb_position      = Column(String(16), nullable=True)
    vwap_dev         = Column(Float,    nullable=True)
    stoch_k          = Column(Float,    nullable=True)
    hurst_value      = Column(Float,    nullable=True)
    atr_value        = Column(Float,    nullable=True)
    lsl_wick_ratio   = Column(Float,    nullable=True)

    # Status
    status           = Column(String(12), nullable=False, default="pending", index=True)
    close_reason     = Column(String(24), nullable=True)

    # Timestamps
    opened_at        = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    closed_at        = Column(DateTime, nullable=True)

    __table_args__ = (
        Index("ix_trades_symbol_opened", "symbol", "opened_at"),
        Index("ix_trades_status_opened", "status", "opened_at"),
    )

    def __repr__(self) -> str:
        return (f"<Trade {self.trade_id} | {self.direction} {self.symbol} | "
                f"pnl={self.pnl} | status={self.status}>")


# ─── Signals ──────────────────────────────────────────────────────────────────

class Signal(Base):
    """
    Log of every signal evaluation — whether it fired or was skipped.
    Invaluable for analysing strategy performance and confluence patterns.
    """
    __tablename__ = "signals"

    id               = Column(Integer,  primary_key=True, autoincrement=True)
    user_id          = Column(Integer,  ForeignKey("users.id"), nullable=True, index=True)
    symbol           = Column(String(32),  nullable=False, index=True)
    timeframe        = Column(String(8),   nullable=False)
    direction        = Column(String(8),   nullable=True)
    score            = Column(Integer,  nullable=False, default=0)
    fired            = Column(Boolean,  nullable=False, default=False, index=True)
    reason           = Column(String(128), nullable=False, default="")

    # Full indicator values at evaluation time
    z_score          = Column(Float,    nullable=True)
    rsi              = Column(Float,    nullable=True)
    bb_position      = Column(String(16), nullable=True)
    vwap_dev_atr     = Column(Float,    nullable=True)
    stoch_k          = Column(Float,    nullable=True)
    hurst            = Column(Float,    nullable=True)
    atr              = Column(Float,    nullable=True)
    lsl_grab         = Column(Boolean,  nullable=False, default=False)
    lsl_wick_ratio   = Column(Float,    nullable=True)
    bos_choch        = Column(Boolean,  nullable=False, default=False)
    order_block      = Column(Boolean,  nullable=False, default=False)
    htf_aligned      = Column(Boolean,  nullable=False, default=False)
    volume_ratio     = Column(Float,    nullable=True)
    breakdown_json   = Column(JSON,     nullable=True)

    evaluated_at     = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    eval_ms          = Column(Float,    nullable=True)   # Engine latency ms

    __table_args__ = (
        Index("ix_signals_symbol_evaluated", "symbol", "evaluated_at"),
        Index("ix_signals_fired_evaluated",  "fired",  "evaluated_at"),
    )

    def __repr__(self) -> str:
        return (f"<Signal {self.symbol} {self.timeframe} | "
                f"score={self.score} | fired={self.fired} | {self.reason}>")


class PaperTrade(Base):
    """Hypothetical trade ledger; never submitted to a broker."""
    __tablename__ = "paper_trades"

    id = Column(String(36), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    signal_id = Column(String(64), nullable=True, index=True)
    symbol = Column(String(64), nullable=False, index=True)
    timeframe = Column(String(8), nullable=False)
    direction = Column(String(8), nullable=False)
    entry_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    take_profit = Column(Float, nullable=False)
    exit_price = Column(Float, nullable=True)
    quantity = Column(Float, nullable=False, default=1.)
    pnl = Column(Float, nullable=True)
    score = Column(Integer, nullable=False, default=0)
    regime = Column(String(32), nullable=False, default="unknown")
    reason = Column(Text, nullable=False, default="")
    status = Column(String(12), nullable=False, default="open", index=True)
    approval_status = Column(String(16), nullable=False, default="not_requested", index=True)
    created_by_role = Column(String(16), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    closed_at = Column(DateTime, nullable=True)


class NewsEvent(Base):
    """Normalized high-impact macro event used by the news strategy gate."""
    __tablename__ = "news_events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(128), unique=True, nullable=False, index=True)
    title = Column(String(256), nullable=False)
    currency = Column(String(8), nullable=True, index=True)
    impact = Column(String(16), nullable=False, default="high", index=True)
    event_at = Column(DateTime, nullable=False, index=True)
    actual = Column(Float, nullable=True)
    forecast = Column(Float, nullable=True)
    previous = Column(Float, nullable=True)
    source = Column(String(64), nullable=False, default="manual")
    raw_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


# ─── Candles ──────────────────────────────────────────────────────────────────

class Candle(Base):
    """
    OHLCV price history.
    Designed as a TimescaleDB hypertable partitioned on `ts`.
    After table creation run:
        SELECT create_hypertable('candles', 'ts');
    """
    __tablename__ = "candles"

    id        = Column(Integer, primary_key=True, autoincrement=True)
    symbol    = Column(String(32), nullable=False, index=True)
    timeframe = Column(Integer,    nullable=False)          # Seconds: 60, 300, etc.
    ts        = Column(DateTime,   nullable=False, index=True)  # Candle open time UTC
    open      = Column(Float,      nullable=False)
    high      = Column(Float,      nullable=False)
    low       = Column(Float,      nullable=False)
    close     = Column(Float,      nullable=False)
    volume    = Column(Float,      nullable=False, default=0.0)

    __table_args__ = (
        UniqueConstraint("symbol", "timeframe", "ts", name="uq_candle_symbol_tf_ts"),
        Index("ix_candles_symbol_tf_ts", "symbol", "timeframe", "ts"),
    )

    def __repr__(self) -> str:
        return (f"<Candle {self.symbol} {self.timeframe}s @ {self.ts} | "
                f"O={self.open} H={self.high} L={self.low} C={self.close}>")


class CsvDataset(Base):
    """
    Inventory of user-uploaded OHLCV CSV datasets. The candle rows themselves
    are upserted into the `candles` table under the dataset's symbol/timeframe;
    this table records who uploaded what, when, and over which time range so
    imports can be listed, audited, and (optionally) purged.
    """
    __tablename__ = "csv_datasets"

    id               = Column(String(36), primary_key=True)
    name             = Column(String(128), nullable=False)
    symbol           = Column(String(32), nullable=False, index=True)
    timeframe        = Column(Integer, nullable=False)          # seconds: 60, 300, ...
    row_count        = Column(Integer, nullable=False, default=0)
    duplicate_rows   = Column(Integer, nullable=False, default=0)  # deduped within the file
    first_ts         = Column(DateTime, nullable=False)         # naive UTC candle-open time
    last_ts          = Column(DateTime, nullable=False)
    source_filename  = Column(String(256), nullable=False, default="")
    notes            = Column(Text, nullable=False, default="")
    created_by_role  = Column(String(32), nullable=False, default="")
    created_at       = Column(DateTime, nullable=False, default=datetime.utcnow)

    def __repr__(self) -> str:
        return (f"<CsvDataset {self.name} {self.symbol} {self.timeframe}s "
                f"{self.row_count} rows")


# ─── Liquidity Zones ──────────────────────────────────────────────────────────

class LiquidityZone(Base):
    """
    Persisted liquidity zone map. Rebuilt periodically by SwingMapper/ZoneBuilder.
    Stored for dashboard visualisation and historical zone analysis.
    """
    __tablename__ = "liquidity_zones"

    id           = Column(Integer, primary_key=True, autoincrement=True)
    symbol       = Column(String(32), nullable=False, index=True)
    timeframe    = Column(String(8),  nullable=False)
    price        = Column(Float,      nullable=False)
    zone_type    = Column(String(32), nullable=False)   # swing_high, order_block_bearish, etc.
    strength     = Column(Float,      nullable=False, default=0.5)
    test_count   = Column(Integer,    nullable=False, default=0)
    invalidated  = Column(Boolean,    nullable=False, default=False, index=True)
    first_seen   = Column(DateTime,   nullable=False, default=datetime.utcnow)
    last_tested  = Column(DateTime,   nullable=True)
    updated_at   = Column(DateTime,   nullable=False, default=datetime.utcnow,
                          onupdate=datetime.utcnow)

    __table_args__ = (
        Index("ix_lz_symbol_tf_valid", "symbol", "timeframe", "invalidated"),
    )

    def __repr__(self) -> str:
        return (f"<LiquidityZone {self.zone_type} @ {self.price:.5f} | "
                f"{self.symbol} | str={self.strength:.2f}>")


# ─── Equity Snapshots ─────────────────────────────────────────────────────────

class EquitySnapshot(Base):
    """
    Point-in-time account balance snapshots for the equity curve.
    Written after every trade close and on a scheduled interval.
    """
    __tablename__ = "equity_snapshots"

    id           = Column(Integer, primary_key=True, autoincrement=True)
    user_id      = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    ts           = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    balance      = Column(Float,    nullable=False)   # Account balance USD
    open_equity  = Column(Float,    nullable=True)    # Balance + unrealised P&L
    daily_pnl    = Column(Float,    nullable=True)    # P&L since day start
    open_trades  = Column(Integer,  nullable=False, default=0)
    note         = Column(String(64), nullable=True)  # e.g. "trade_close", "scheduled"

    def __repr__(self) -> str:
        return f"<EquitySnapshot ${self.balance:.2f} @ {self.ts}>"


# ─── Bot Events ───────────────────────────────────────────────────────────────

class BotEvent(Base):
    """
    System event log: circuit breaker triggers, bot start/stop,
    API errors, reconnections, config changes — anything significant.
    """
    __tablename__ = "bot_events"

    id           = Column(Integer, primary_key=True, autoincrement=True)
    event_type   = Column(String(48), nullable=False, index=True)
    severity     = Column(String(12), nullable=False, default="info")  # info/warn/error/critical
    message      = Column(Text,       nullable=False)
    details_json = Column(JSON,       nullable=True)
    ts           = Column(DateTime,   nullable=False, default=datetime.utcnow, index=True)

    __table_args__ = (
        Index("ix_bot_events_type_ts", "event_type", "ts"),
        Index("ix_bot_events_severity_ts", "severity", "ts"),
    )

    def __repr__(self) -> str:
        return f"<BotEvent [{self.severity.upper()}] {self.event_type} @ {self.ts}>"


# ─── Config ───────────────────────────────────────────────────────────────────

class ConfigEntry(Base):
    """
    Key-value store for bot configuration.
    Allows runtime config changes without redeployment.
    Dashboard settings panel reads/writes from this table.
    """
    __tablename__ = "config"

    id         = Column(Integer,   primary_key=True, autoincrement=True)
    key        = Column(String(64), unique=True, nullable=False, index=True)
    value      = Column(Text,       nullable=False)
    value_type = Column(String(12), nullable=False, default="str")  # str/int/float/bool/json
    description= Column(String(256), nullable=True)
    updated_at = Column(DateTime,   nullable=False, default=datetime.utcnow,
                        onupdate=datetime.utcnow)

    def get_typed_value(self):
        """Return value cast to its declared type."""
        if self.value_type == "int":
            return int(self.value)
        if self.value_type == "float":
            return float(self.value)
        if self.value_type == "bool":
            return self.value.lower() in ("true", "1", "yes")
        if self.value_type == "json":
            import json
            return json.loads(self.value)
        return self.value

    def __repr__(self) -> str:
        return f"<Config {self.key}={self.value!r}>"


# ─── Backtest Results ─────────────────────────────────────────────────────────

class BacktestResult(Base):
    """
    Stores the output of each backtest run for comparison and review.
    Metrics are stored flat for easy querying; full equity curve in JSON.
    """
    __tablename__ = "backtest_results"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    user_id         = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    run_id          = Column(String(32), unique=True, nullable=False, index=True)
    combination_id  = Column(String(64), ForeignKey("strategy_combinations.fingerprint"), nullable=True, index=True)
    symbol          = Column(String(32), nullable=False)
    timeframe       = Column(String(8),  nullable=False)
    date_from       = Column(DateTime,   nullable=False)
    date_to         = Column(DateTime,   nullable=False)

    # Performance metrics
    total_trades    = Column(Integer, nullable=False, default=0)
    winning_trades  = Column(Integer, nullable=False, default=0)
    losing_trades   = Column(Integer, nullable=False, default=0)
    win_rate        = Column(Float,   nullable=True)
    avg_rr          = Column(Float,   nullable=True)
    profit_factor   = Column(Float,   nullable=True)
    sharpe_ratio    = Column(Float,   nullable=True)
    max_drawdown    = Column(Float,   nullable=True)
    total_pnl       = Column(Float,   nullable=True)
    total_pnl_pct   = Column(Float,   nullable=True)
    
    # Intelligence metrics (Phase 4)
    expectancy_r    = Column(Float, nullable=True)
    expectancy_r_lb = Column(Float, nullable=True) # Lower 95% bound
    mae_avg         = Column(Float, nullable=True)
    mfe_avg         = Column(Float, nullable=True)
    exit_efficiency = Column(Float, nullable=True)

    # Config snapshot used for this run
    params_json     = Column(JSON, nullable=True)
    # Full equity curve [{ts, balance}] and trade list
    equity_curve_json = Column(JSON, nullable=True)
    trades_json       = Column(JSON, nullable=True)
    market_analysis_json = Column(JSON, nullable=True) # Breakdown by session, etc.
    feedback_json     = Column(JSON, nullable=True)    # Human-readable insights (Phase 6)

    run_at          = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    duration_seconds= Column(Float,    nullable=True)

    def __repr__(self) -> str:
        return (f"<BacktestResult {self.run_id} | {self.symbol} | "
                f"trades={self.total_trades} | wr={self.win_rate:.1%} | "
                f"sharpe={self.sharpe_ratio}>")


class StrategyCombination(Base):
    """
    Registry of unique strategy configurations.
    """
    __tablename__ = "strategy_combinations"

    fingerprint     = Column(String(64), primary_key=True)
    strategy_name   = Column(String(64), nullable=False, index=True)
    version         = Column(String(16), nullable=False, default="1.0.0")
    instrument      = Column(String(32), nullable=False, index=True)
    timeframe       = Column(String(8),  nullable=False, index=True)
    
    parameters_json = Column(JSON, nullable=False)
    
    status          = Column(String(16), nullable=False, default="candidate", index=True)
    # candidate, queued, running, completed, failed, paper, live, retired
    
    cluster_id      = Column(Integer, nullable=True, index=True)
    
    created_at      = Column(DateTime, nullable=False, default=datetime.utcnow)
    last_run_at     = Column(DateTime, nullable=True)

    def __repr__(self) -> str:
        return f"<StrategyCombination {self.strategy_name} | {self.instrument} | {self.status}>"


class SimilarityCluster(Base):
    """
    Groups similar strategy combinations to ensure diversity in exploration.
    """
    __tablename__ = "similarity_clusters"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    strategy_family = Column(String(64), nullable=False, index=True)
    centroid_json   = Column(JSON, nullable=True)
    created_at      = Column(DateTime, nullable=False, default=datetime.utcnow)


class ExplorationRound(Base):
    """
    Tracks iterations of the diversity-first scheduler.
    """
    __tablename__ = "exploration_rounds"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    name            = Column(String(128), nullable=False)
    status          = Column(String(16), nullable=False, default="active") # active, paused, completed
    current_batch   = Column(Integer, nullable=False, default=1)
    total_candidates= Column(Integer, nullable=False, default=0)
    tested_count    = Column(Integer, nullable=False, default=0)
    created_at      = Column(DateTime, nullable=False, default=datetime.utcnow)


class ResearchRunSnapshot(Base):
    """
    Cloud mirror of file-persisted research runs (lab + ORB families).

    Run artifacts live on the local filesystem (data/bench/...), which the
    Vercel deployment cannot see. Every persist_status call mirrors the run
    here so run history, results, charts and reports are readable from any
    environment. Oversized artifacts are skipped (see artifacts_stored).
    """
    __tablename__ = "research_run_snapshots"

    run_id          = Column(String(80), primary_key=True)
    source          = Column(String(16), nullable=False, index=True)  # lab | orb
    family          = Column(String(64), nullable=True, index=True)
    status          = Column(String(16), nullable=True, index=True)
    symbol          = Column(String(48), nullable=True)
    created_at      = Column(DateTime, nullable=True, index=True)
    status_payload  = Column(JSON, nullable=False)          # full status.json content
    config_snapshot = Column(JSON, nullable=True)           # config.json
    results         = Column(JSON, nullable=True)           # results.json (size-capped)
    charts          = Column(JSON, nullable=True)           # charts.json (size-capped)
    report_md       = Column(Text, nullable=True)           # report.md
    events_gz       = Column(LargeBinary, nullable=True)    # events.jsonl.gz (size-capped)
    signals_gz      = Column(LargeBinary, nullable=True)    # signals.jsonl.gz (size-capped)
    artifacts_stored= Column(JSON, nullable=True)           # ["results","charts",...]
    mirrored_at     = Column(DateTime, nullable=False, default=datetime.utcnow,
                             onupdate=datetime.utcnow)
