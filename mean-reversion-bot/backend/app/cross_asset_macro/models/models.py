from datetime import datetime
from sqlalchemy import Column, Integer, String, Float, DateTime, JSON, ForeignKey, UniqueConstraint, Boolean
from sqlalchemy.orm import relationship
from app.database.session import Base

class MacroEvent(Base):
    """
    Defines a macroeconomic event type (e.g., "US CPI", "NFP").
    """
    __tablename__ = "macro_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(128), nullable=False, index=True)
    ticker = Column(String(64), nullable=True, index=True)  # For FRED series ID or similar
    country = Column(String(64), nullable=False, index=True)
    currency = Column(String(8), nullable=False, index=True)
    category = Column(String(64), nullable=False, index=True)  # Inflation, Employment, etc.
    source = Column(String(64), nullable=True)
    units = Column(String(32), nullable=True)
    
    observations = relationship("MacroObservation", back_populates="event", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<MacroEvent {self.name} ({self.country})>"

class MacroObservation(Base):
    """
    Individual releases of a macroeconomic event.
    """
    __tablename__ = "macro_observations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(Integer, ForeignKey("macro_events.id"), nullable=False, index=True)
    release_date = Column(DateTime, nullable=False, index=True)  # Actual release timestamp (UTC)
    period_start = Column(DateTime, nullable=True)  # The period the data covers
    actual = Column(Float, nullable=True)
    forecast = Column(Float, nullable=True)
    previous = Column(Float, nullable=True)
    previous_revised = Column(Float, nullable=True)
    surprise = Column(Float, nullable=True)
    surprise_std = Column(Float, nullable=True)  # Standardized surprise
    
    # Metadata
    revision_status = Column(String(32), nullable=True, default="final")
    retrieved_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    raw_data = Column(JSON, nullable=True)

    event = relationship("MacroEvent", back_populates="observations")

    __table_args__ = (
        UniqueConstraint("event_id", "release_date", name="uq_macro_obs_event_date"),
    )

    def __repr__(self) -> str:
        return f"<MacroObservation {self.event_id} @ {self.release_date} | Actual={self.actual}>"

class MacroResearchResult(Base):
    """
    Stored results of macro event studies and statistical tests.
    """
    __tablename__ = "macro_research_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("macro_research_runs.id"), nullable=True, index=True)
    research_name = Column(String(256), nullable=False, index=True)
    event_id = Column(Integer, ForeignKey("macro_events.id"), nullable=True)
    instrument = Column(String(32), nullable=False, index=True)
    methodology = Column(String(64), nullable=False)
    parameters = Column(JSON, nullable=False)  # Window sizes, etc.
    results_json = Column(JSON, nullable=False)  # T-stats, P-values, effect sizes
    
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    run = relationship("MacroResearchRun", back_populates="results")

    def __repr__(self) -> str:
        return f"<MacroResearchResult {self.research_name} | {self.instrument}>"

class MacroResearchRun(Base):
    """
    Represents a unique research execution.
    """
    __tablename__ = "macro_research_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(256), nullable=False)
    description = Column(String(1024), nullable=True)
    research_type = Column(String(64), nullable=False) # e.g. "Event Study"
    
    # Parameters
    parameters = Column(JSON, nullable=False)
    
    # Status
    status = Column(String(32), nullable=False, default="PENDING") # PENDING, RUNNING, COMPLETED, FAILED
    error_message = Column(String(1024), nullable=True)
    
    # Timestamps
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    
    # Results metadata
    events_count = Column(Integer, nullable=True)
    observations_count = Column(Integer, nullable=True)

    results = relationship("MacroResearchResult", back_populates="run", cascade="all, delete-orphan")
    detailed_observations = relationship("MacroResearchObservation", back_populates="run", cascade="all, delete-orphan")
    prospective_predictions = relationship("MacroProspectivePrediction", back_populates="run", cascade="all, delete-orphan")

class MacroResearchObservation(Base):
    """
    Stores event-level results for a specific research run.
    """
    __tablename__ = "macro_research_observations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("macro_research_runs.id"), nullable=False, index=True)
    observation_id = Column(Integer, ForeignKey("macro_observations.id"), nullable=False)
    instrument = Column(String(32), nullable=False)
    
    # Calculated values
    reference_price = Column(Float, nullable=True)
    surprise = Column(Float, nullable=True)
    
    # Returns (stored as JSON or flat columns for common windows)
    returns = Column(JSON, nullable=True)
    
    # Excursions
    mfe = Column(Float, nullable=True)
    mae = Column(Float, nullable=True)
    
    # Cross-asset snapshots
    cross_asset_data = Column(JSON, nullable=True) # {DXY: {...}, US2Y: {...}, ...}
    
    # Metadata
    is_excluded = Column(Boolean, default=False)
    exclusion_reason = Column(String(256), nullable=True)

    run = relationship("MacroResearchRun", back_populates="detailed_observations")
    observation = relationship("MacroObservation")

class MacroProspectivePrediction(Base):
    """
    Stores predictions made BEFORE the event release.
    """
    __tablename__ = "macro_prospective_predictions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("macro_research_runs.id"), nullable=False, index=True)
    observation_id = Column(Integer, ForeignKey("macro_observations.id"), nullable=False)
    
    model_id = Column(String(32), nullable=False) # "Model A" or "Model B"
    methodology_version = Column(String(32), nullable=False)
    
    # Pre-event state
    prediction_timestamp = Column(DateTime, nullable=False, default=datetime.utcnow)
    predicted_direction = Column(Integer, nullable=True) # 1, -1, 0
    prediction_score = Column(Float, nullable=True)
    
    # Snapshot of data available at prediction time
    pre_event_snapshot = Column(JSON, nullable=True) 
    
    # Outcome
    actual_direction = Column(Integer, nullable=True)
    is_correct = Column(Boolean, nullable=True)
    
    # Simulation Result
    pnl_results = Column(JSON, nullable=True)
    
    run = relationship("MacroResearchRun", back_populates="prospective_predictions")
    observation = relationship("MacroObservation")


class Exp005Run(Base):
    """
    Experiment 005 — Multi-Event Macro Research run (CPI vs FOMC vs NFP).

    Isolated from earlier experiments: existing tables and rows are never
    modified. Each run gets a unique id and stores its full frozen config
    and data provenance so results are reproducible.
    """
    __tablename__ = "exp005_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    exp_id = Column(String(32), nullable=False)            # "EXP005"
    code_version = Column(String(32), nullable=False)
    title = Column(String(256), nullable=False)
    status = Column(String(32), nullable=False, default="PENDING")
    config_json = Column(JSON, nullable=False)             # frozen config + direction rules
    provenance_json = Column(JSON, nullable=True)          # data sources + sha256
    summary_json = Column(JSON, nullable=True)             # full result summary
    error_message = Column(String(512), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)


class Exp005EventRecord(Base):
    """Per-event record: classification, inputs, reactions, eligibility."""
    __tablename__ = "exp005_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("exp005_runs.id"), nullable=False, index=True)
    event_family = Column(String(32), nullable=False)      # CPI | FOMC | NFP
    component = Column(String(64), nullable=False)
    scheduled_ts = Column(DateTime, nullable=False)
    actual_ts = Column(DateTime, nullable=True)
    actual = Column(Float, nullable=True)
    consensus = Column(Float, nullable=True)
    previous = Column(Float, nullable=True)
    revised = Column(Float, nullable=True)
    surprise = Column(Float, nullable=True)
    surprise_std = Column(Float, nullable=True)
    consensus_source = Column(String(256), nullable=True)
    eligible = Column(Boolean, nullable=False, default=False)
    exclusion_reason = Column(String(256), nullable=True)
    reaction_json = Column(JSON, nullable=True)            # ref price + horizon returns
    confirmation_json = Column(JSON, nullable=True)        # pre/post cross-asset signals
    split = Column(String(32), nullable=True)              # development|validation|test


class Exp005Trade(Base):
    """One simulated trade (or explicit no-trade veto) from the frozen rules."""
    __tablename__ = "exp005_trades"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("exp005_runs.id"), nullable=False, index=True)
    event_id = Column(Integer, ForeignKey("exp005_events.id"), nullable=False)
    model = Column(String(16), nullable=False)             # A(CPI) B(FOMC) C(NFP) D(COMBINED)
    entry_variant = Column(String(32), nullable=False)
    r_multiple = Column(Integer, nullable=False)
    direction = Column(String(8), nullable=True)
    no_trade = Column(Boolean, nullable=False, default=False)
    no_trade_reason = Column(String(128), nullable=True)
    entry_ts = Column(DateTime, nullable=True)
    entry_price = Column(Float, nullable=True)
    exit_ts = Column(DateTime, nullable=True)
    exit_price = Column(Float, nullable=True)
    exit_reason = Column(String(32), nullable=True)
    stop_price = Column(Float, nullable=True)
    target_price = Column(Float, nullable=True)
    lots = Column(Float, nullable=True)
    gross_pnl = Column(Float, nullable=True)
    net_pnl = Column(Float, nullable=True)
    costs_json = Column(JSON, nullable=True)
    trade_json = Column(JSON, nullable=True)
    split = Column(String(32), nullable=True)
