import os
import sys
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Add backend to path
sys.path.append(os.getcwd())

from app.config import settings
from app.database.models import Candle
from app.cross_asset_macro.models.models import (
    MacroObservation, MacroResearchRun, MacroResearchResult, 
    MacroResearchObservation, MacroEvent, MacroProspectivePrediction
)
from app.cross_asset_macro.data.fred_adapter import FredAdapter

from app.cross_asset_macro.analytics.event_study import EventStudy

class Experiment004Runner:
    def __init__(self, db_session):
        self.db = db_session
        self.fred = FredAdapter(api_key=settings.FRED_API_KEY)
        self.yield_cache = {} # (series_id, start_date) -> df
        self.event_study = EventStudy(windows=[15, 30, 60, 240, 1440])
        self.symbol_map = {
            "XAUUSD": "XAUUSD",
            "DXY": "DXY",
            "XAGUSD": "XAGUSD",
            "US2Y": "DGS2",
            "US10Y": "DGS10"
        }

    def get_cross_asset_snapshot(self, timestamp: datetime) -> Dict[str, Any]:
        """
        Gathers market state for all relevant assets at a specific timestamp.
        """
        snapshot = {}
        
        # 1. Yields from FRED (Daily)
        # Note: In a live system, we'd want real-time yields. 
        # For research, we use the most recent daily value before the timestamp.
        for label, series_id in [("US2Y", "DGS2"), ("US10Y", "DGS10")]:
            try:
                # Fetch recent daily data
                start_date = (timestamp - timedelta(days=10)).strftime('%Y-%m-%d')
                cache_key = (series_id, start_date)
                if cache_key in self.yield_cache:
                    df = self.yield_cache[cache_key]
                else:
                    df = self.fred.fetch_series(series_id, observation_start=start_date)
                    self.yield_cache[cache_key] = df
                
                # Filter for values before timestamp
                df_filtered = df[df['date'] <= timestamp]
                if not df_filtered.empty:
                    val = df_filtered.iloc[-1]['value']
                    prev_val = df_filtered.iloc[-2]['value'] if len(df_filtered) > 1 else val
                    snapshot[label] = {
                        "value": float(val),
                        "change_bps": float((val - prev_val) * 100),
                        "source": "FRED"
                    }
            except Exception as e:
                snapshot[label] = {"error": str(e)}

        # 2. XAUUSD, DXY, XAGUSD from Candles (1m)
        for symbol in ["XAUUSD", "DXY", "XAGUSD"]:
            try:
                # Find the candle ending just before or at timestamp
                candle = self.db.query(Candle).filter(
                    Candle.symbol == symbol,
                    Candle.timeframe == 60,
                    Candle.ts <= timestamp
                ).order_by(Candle.ts.desc()).first()
                
                if candle:
                    # Get recent trend (e.g., last 1 hour)
                    prev_hour = self.db.query(Candle).filter(
                        Candle.symbol == symbol,
                        Candle.timeframe == 60,
                        Candle.ts <= timestamp - timedelta(hours=1)
                    ).order_by(Candle.ts.desc()).first()
                    
                    snapshot[symbol] = {
                        "price": float(candle.close),
                        "change_1h": float((candle.close / prev_hour.close) - 1) if prev_hour else 0,
                        "ts": candle.ts.isoformat()
                    }
                else:
                    # print(f"No candle found for {symbol} at {timestamp}")
                    pass
            except Exception as e:
                snapshot[symbol] = {"error": str(e)}
                
        return snapshot

    def run_model_a(self, observation: MacroObservation) -> Dict[str, Any]:
        """
        Model A: CPI-Only Baseline (Exp 003 Methodology)
        """
        # Methodology: Positive surprise -> Bearish Gold (-1), Negative surprise -> Bullish Gold (1)
        # In prospective mode, we don't know the surprise yet if we predict BEFORE.
        # BUT the task says Model A uses CPI surprise information.
        # This implies it's a conditional prediction: "IF surprise > 0 THEN -1".
        
        return {
            "model_id": "Model A",
            "version": "1.0.0 (Exp 003 Fixed)",
            "rules": "Pos surprise -> Short, Neg surprise -> Long"
        }

    def run_model_b(self, observation: MacroObservation, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        """
        Model B: CPI + Cross-Asset Confirmation
        """
        # Example research logic for Model B:
        # If CPI surprise > 0 (Bearish Gold) 
        # AND DXY is strengthening (Confirming Bearish)
        # AND Yields are rising (Confirming Bearish)
        # THEN Higher Confidence Bearish.
        
        return {
            "model_id": "Model B",
            "version": "1.0.0 (Experimental)",
            "snapshot_at_prediction": snapshot
        }

    def backtest_prospective(self, start_date: datetime, end_date: datetime):
        """
        Simulates the prospective process on historical data.
        """
        run = MacroResearchRun(
            title="Experiment 004: Prospective Validation & Cross-Asset Confirmation",
            research_type="Prospective Simulation",
            parameters={
                "models": ["Model A", "Model B"],
                "assets": ["XAUUSD", "DXY", "XAGUSD", "US2Y", "US10Y"],
                "horizons": [15, 60, 240, 1440]
            },
            description="Evaluating CPI surprise predictions with cross-asset confirmation.",
            status="RUNNING",
            started_at=datetime.utcnow()
        )
        self.db.add(run)
        self.db.commit()

        obs_list = self.db.query(MacroObservation).filter(
            MacroObservation.event_id == 1,
            MacroObservation.release_date >= start_date,
            MacroObservation.release_date <= end_date
        ).order_by(MacroObservation.release_date).all()

        print(f"Processing {len(obs_list)} events...")

        for obs in obs_list:
            print(f"Processing event: {obs.release_date}")
            # 1. Pre-event snapshot (1 minute before release)
            pre_ts = obs.release_date - timedelta(minutes=1)
            snapshot = self.get_cross_asset_snapshot(pre_ts)
            
            # 2. Predictions
            pred_a = self.run_model_a(obs)
            pred_b = self.run_model_b(obs, snapshot)
            
            # Determine predicted direction (Model A is simple surprise rule)
            dir_a = -1 if obs.surprise > 0 else (1 if obs.surprise < 0 else 0)
            
            # Model B logic (Simplified for initial engine)
            # If DXY 1h change > 0, it confirms Bearish Gold.
            dxy_confirm = 0
            if "DXY" in snapshot and "change_1h" in snapshot["DXY"]:
                dxy_confirm = 1 if snapshot["DXY"]["change_1h"] > 0 else -1
            
            # If Model A says -1 and DXY says +1 (strengthening), Model B agrees.
            dir_b = dir_a # Start with Model A
            # If DXY contradicts, maybe Model B is neutral? Or reduced confidence?
            # For now, let's say Model B only predicts if DXY confirms.
            if dir_a == -1 and dxy_confirm != 1:
                dir_b = 0 # No prediction if no confirmation
            elif dir_a == 1 and dxy_confirm != -1:
                dir_b = 0
            
            # Save Predictions
            for m_id, m_dir, m_ver in [("Model A", dir_a, "1.0.0"), ("Model B", dir_b, "1.0.0")]:
                p = MacroProspectivePrediction(
                    run_id=run.id,
                    observation_id=obs.id,
                    model_id=m_id,
                    methodology_version=m_ver,
                    prediction_timestamp=pre_ts,
                    predicted_direction=m_dir,
                    pre_event_snapshot=snapshot if m_id == "Model B" else None
                )
                self.db.add(p)

            # 3. Post-event results
            # (We would calculate these using EventStudy logic)
            # For now, just mark completion.
            
        run.status = "COMPLETED"
        run.completed_at = datetime.utcnow()
        self.db.commit()
        print(f"Experiment 004 Simulation Completed. Run ID: {run.id}")

if __name__ == "__main__":
    db_url = settings.DATABASE_URL.replace("sqlite+aiosqlite", "sqlite")
    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    db = Session()
    
    runner = Experiment004Runner(db)
    # Run for 2023-2024
    runner.backtest_prospective(datetime(2023, 1, 1), datetime(2024, 12, 31))
