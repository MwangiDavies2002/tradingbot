from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from sqlalchemy.orm import Session
from typing import List, Dict, Any, Optional
import pandas as pd
import io
from app.database.sync_session import get_sync_db
from app.cross_asset_macro.models.models import (
    MacroEvent, MacroObservation, MacroResearchResult,
    MacroResearchRun, MacroResearchObservation
)
from pydantic import BaseModel
from datetime import datetime

router = APIRouter(tags=["Macro Research"])

class MacroEventSchema(BaseModel):
    id: int
    name: str
    country: str
    currency: str
    category: str

    class Config:
        from_attributes = True

class ObservationSchema(BaseModel):
    id: Optional[int] = None
    release_date: datetime
    actual: Optional[float]
    forecast: Optional[float]
    previous: Optional[float]
    surprise: Optional[float]
    surprise_std: Optional[float]

    class Config:
        from_attributes = True

class ResearchRunSchema(BaseModel):
    id: int
    title: str
    description: Optional[str]
    research_type: str
    parameters: Dict[str, Any]
    status: str
    created_at: datetime
    completed_at: Optional[datetime]
    events_count: Optional[int]
    observations_count: Optional[int]

    class Config:
        from_attributes = True

class SimulationParams(BaseModel):
    account_balance: float = 1000.0
    lots: float = 0.1
    spread_pips: float = 2.0
    commission_per_lot: float = 5.0
    slippage_pips: float = 0.5

@router.post("/research/simulate-dollar")
def simulate_dollar_outcome(
    symbol: str,
    entry_price: float,
    exit_price: float,
    direction: str,
    params: SimulationParams
):
    from app.cross_asset_macro.analytics.dollar_calculator import DollarCalculator
    return DollarCalculator.calculate_trade_outcome(
        symbol=symbol,
        entry_price=entry_price,
        exit_price=exit_price,
        direction=direction,
        lots=params.lots,
        account_balance=params.account_balance,
        spread_pips=params.spread_pips,
        commission_per_lot=params.commission_per_lot,
        slippage_pips=params.slippage_pips
    )

@router.post("/research/calculate-lots")
def calculate_lots(
    symbol: str,
    account_balance: float,
    risk_pct: float,
    stop_loss_pips: float
):
    from app.cross_asset_macro.analytics.dollar_calculator import DollarCalculator
    lots = DollarCalculator.calculate_position_size(
        symbol=symbol,
        account_balance=account_balance,
        risk_pct=risk_pct,
        stop_loss_pips=stop_loss_pips
    )
    return {"lots": lots}

@router.get("/events", response_model=List[MacroEventSchema])
def get_macro_events(db: Session = Depends(get_sync_db)):
    return db.query(MacroEvent).all()

@router.get("/events/{event_id}/observations", response_model=List[ObservationSchema])
def get_event_observations(event_id: int, db: Session = Depends(get_sync_db)):
    return db.query(MacroObservation).filter(MacroObservation.event_id == event_id).order_by(MacroObservation.release_date.desc()).all()

@router.post("/events/import-csv")
async def import_macro_csv(
    file: UploadFile = File(...),
    db: Session = Depends(get_sync_db)
):
    """
    Imports historical macro announcements from CSV.
    Fields: name, release_date, actual, forecast, previous, country, currency, category
    """
    content = await file.read()
    try:
        df = pd.read_csv(io.BytesIO(content))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid CSV: {str(e)}")

    required_cols = ["name", "release_date"]
    for col in required_cols:
        if col not in df.columns:
            raise HTTPException(status_code=400, detail=f"Missing required column: {col}")

    imported_count = 0
    for _, row in df.iterrows():
        # Find or create Event
        event = db.query(MacroEvent).filter(
            MacroEvent.name == row['name'],
            MacroEvent.country == row.get('country', 'USA')
        ).first()
        
        if not event:
            event = MacroEvent(
                name=row['name'],
                country=row.get('country', 'USA'),
                currency=row.get('currency', 'USD'),
                category=row.get('category', 'Economic')
            )
            db.add(event)
            db.flush()

        # Parse date
        try:
            rd = pd.to_datetime(row['release_date'])
            if rd.tzinfo is None:
                rd = rd.tz_localize('UTC')
            else:
                rd = rd.tz_convert('UTC')
            rd_naive = rd.replace(tzinfo=None)
        except:
            continue

        # Check for duplicates
        existing = db.query(MacroObservation).filter(
            MacroObservation.event_id == event.id,
            MacroObservation.release_date == rd_naive
        ).first()
        
        if existing:
            continue

        # Calculate surprise
        actual = float(row['actual']) if pd.notnull(row.get('actual')) else None
        forecast = float(row['forecast']) if pd.notnull(row.get('forecast')) else None
        surprise = None
        if actual is not None and forecast is not None:
            surprise = actual - forecast

        obs = MacroObservation(
            event_id=event.id,
            release_date=rd_naive,
            actual=actual,
            forecast=forecast,
            previous=float(row['previous']) if pd.notnull(row.get('previous')) else None,
            surprise=surprise
        )
        db.add(obs)
        imported_count += 1

    db.commit()
    return {"status": "success", "imported": imported_count}

@router.get("/research/runs", response_model=List[ResearchRunSchema])
def get_research_runs(db: Session = Depends(get_sync_db)):
    return db.query(MacroResearchRun).order_by(MacroResearchRun.created_at.desc()).all()

@router.get("/research/runs/{run_id}", response_model=ResearchRunSchema)
def get_research_run(run_id: int, db: Session = Depends(get_sync_db)):
    run = db.query(MacroResearchRun).filter(MacroResearchRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Research run not found")
    return run

@router.get("/research/runs/{run_id}/results")
def get_run_results(run_id: int, db: Session = Depends(get_sync_db)):
    results = db.query(MacroResearchResult).filter(MacroResearchResult.run_id == run_id).all()
    return results

@router.get("/research/runs/{run_id}/observations")
def get_run_observations(
    run_id: int,
    lots: float = 0.1,
    spread_pips: float = 2.0,
    commission_per_lot: float = 5.0,
    slippage_pips: float = 0.5,
    account_balance: float = 1000.0,
    db: Session = Depends(get_sync_db)
):
    """
    Returns the event-level observations for a run. Each valid observation is
    enriched with a hypothetical dollar outcome (`dollar`): what a position of
    `lots` taken at the release price in the direction of the surprise and
    closed 60 minutes later would have made/lost after costs.
    """
    from app.cross_asset_macro.analytics.dollar_calculator import DollarCalculator
    from app.database.models import Candle
    from datetime import timedelta

    obs = db.query(MacroResearchObservation).filter(MacroResearchObservation.run_id == run_id).all()

    # Older runs stored no reference price; fall back to the close of the
    # last hourly candle at or before the release.
    def entry_price_for(ob: MacroResearchObservation) -> Optional[float]:
        if ob.reference_price is not None:
            return ob.reference_price
        if not ob.observation:
            return None
        release = ob.observation.release_date
        candle = db.query(Candle).filter(
            Candle.symbol == (ob.instrument or "XAUUSD"),
            Candle.timeframe == 60,
            Candle.ts >= release - timedelta(hours=48),
            Candle.ts <= release
        ).order_by(Candle.ts.desc()).first()
        return candle.close if candle else None

    out = []
    for ob in obs:
        item = {
            "id": ob.id,
            "instrument": ob.instrument,
            "reference_price": ob.reference_price,
            "surprise": ob.surprise,
            "returns": ob.returns,
            "mfe": ob.mfe,
            "mae": ob.mae,
            "is_excluded": ob.is_excluded,
            "exclusion_reason": ob.exclusion_reason,
            "observation": {
                "release_date": ob.observation.release_date,
                "actual": ob.observation.actual,
                "forecast": ob.observation.forecast,
                "previous": ob.observation.previous,
                "surprise": ob.observation.surprise,
            } if ob.observation else None,
            "dollar": None,
        }

        entry = entry_price_for(ob)
        ret = (ob.returns or {}).get("return_60m") if ob.returns else None
        if not ob.is_excluded and entry is not None and isinstance(ret, (int, float)):
            surprise = ob.surprise
            if surprise is not None and surprise > 0:
                direction = "long"
            elif surprise is not None and surprise < 0:
                direction = "short"
            else:
                direction = "long" if ret >= 0 else "short"
            exit_price = entry * (1 + ret)
            item["dollar"] = DollarCalculator.calculate_trade_outcome(
                symbol=ob.instrument or "XAUUSD",
                entry_price=entry,
                exit_price=exit_price,
                direction=direction,
                lots=lots,
                account_balance=account_balance,
                spread_pips=spread_pips,
                commission_per_lot=commission_per_lot,
                slippage_pips=slippage_pips
            )
        out.append(item)
    return out

@router.get("/research/runs/{run_id}/predictions")
def get_run_predictions(run_id: int, db: Session = Depends(get_sync_db)):
    from app.cross_asset_macro.models.models import MacroProspectivePrediction
    preds = db.query(MacroProspectivePrediction).filter(MacroProspectivePrediction.run_id == run_id).all()
    return preds

@router.post("/research/run")
def run_macro_research(
    event_id: int,
    instrument: str,
    title: Optional[str] = None,
    db: Session = Depends(get_sync_db)
):
    from app.cross_asset_macro.research.research_runner import ResearchRunner
    runner = ResearchRunner(db)
    
    # Create an explicit run
    run = runner.create_research_run(
        title=title or f"Research: Event {event_id} on {instrument}",
        research_type="Event Study",
        parameters={"event_id": event_id, "instrument": instrument}
    )
    
    # Run the study
    try:
        result = runner.run_event_study(event_id, instrument, run_id=run.id)
        return {"run_id": run.id, "result": result}
    except Exception as e:
        return {"run_id": run.id, "error": str(e)}
