import os
import sys
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, Any, List

# Add backend to path
sys.path.append(os.getcwd())

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.config import settings
from app.database.models import Candle
from app.cross_asset_macro.models.models import MacroEvent, MacroObservation, MacroResearchRun, MacroResearchResult, MacroResearchObservation
from app.cross_asset_macro.research.research_runner import ResearchRunner
from app.cross_asset_macro.analytics.event_study import EventStudy
from app.cross_asset_macro.econometrics.hypothesis_testing import HypothesisTesting

def run_experiment_003():
    # Sync engine for research script
    db_url = settings.DATABASE_URL.replace("sqlite+aiosqlite", "sqlite")
    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    db = Session()
    
    runner = ResearchRunner(db)
    event_study = EventStudy()
    hypothesis_tester = HypothesisTesting()
    
    event_id = 1 # US CPI
    symbol = "XAUUSD"
    
    # 1. Define periods
    dev_end = datetime(2020, 12, 31)
    val_end = datetime(2022, 12, 31)
    
    # 2. Get observations
    obs = db.query(MacroObservation).filter(MacroObservation.event_id == event_id).order_by(MacroObservation.release_date).all()
    
    periods = {
        "development": [o for o in obs if o.release_date <= dev_end],
        "validation": [o for o in obs if dev_end < o.release_date <= val_end],
        "test": [o for o in obs if o.release_date > val_end]
    }
    
    print(f"Observations: Dev={len(periods['development'])}, Val={len(periods['validation'])}, Test={len(periods['test'])}")

    # 3. Create Research Run
    run = runner.create_research_run(
        title="Experiment 003: Out-of-Sample Predictive Validation",
        research_type="Predictive Validation",
        parameters={
            "event_id": event_id,
            "symbol": symbol,
            "periods": {
                "development": "2015-2020",
                "validation": "2021-2022",
                "test": "2023-2024"
            }
        },
        description="Determines if historical CPI surprise can help anticipate XAUUSD direction."
    )
    
    run.status = "RUNNING"
    run.started_at = datetime.utcnow()
    db.commit()
    
    results_summary = {}
    
    for period_name, period_obs in periods.items():
        all_reactions = []
        detailed_obs_to_save = []
        
        for o in period_obs:
            # Fetch candles
            start_ts = o.release_date - timedelta(hours=2)
            end_ts = o.release_date + timedelta(hours=24)
            candles = db.query(Candle).filter(Candle.symbol == symbol, Candle.timeframe == 60, Candle.ts >= start_ts, Candle.ts <= end_ts).all()
            
            if not candles:
                continue
                
            df = pd.DataFrame([{'ts': c.ts, 'open': c.open, 'high': c.high, 'low': c.low, 'close': c.close} for c in candles]).set_index('ts')
            reaction = event_study.calculate_returns(o.release_date, df)
            
            if "error" in reaction:
                continue
                
            reaction['surprise'] = o.surprise
            all_reactions.append(reaction)
            
            # Save observation
            detailed_obs = MacroResearchObservation(
                run_id=run.id,
                observation_id=o.id,
                instrument=symbol,
                reference_price=reaction.get('reference_price'),
                surprise=o.surprise,
                returns={k: v for k, v in reaction.items() if k.startswith('return_')},
                mfe=reaction.get('mfe'),
                mae=reaction.get('mae'),
                is_excluded=False
            )
            detailed_obs_to_save.append(detailed_obs)
            
        if not all_reactions:
            results_summary[period_name] = {"count": 0}
            continue
            
        df_res = pd.DataFrame(all_reactions)
        
        # Calculate directional accuracy
        # Hypothesis: Positive surprise -> Negative return
        df_res['predicted_dir'] = df_res['surprise'].apply(lambda x: -1 if x > 0 else (1 if x < 0 else 0))
        df_res['actual_dir'] = df_res['return_60m'].apply(lambda x: -1 if x < 0 else (1 if x > 0 else 0))
        correct = (df_res['predicted_dir'] == df_res['actual_dir']) & (df_res['predicted_dir'] != 0)
        accuracy = correct.sum() / (df_res['predicted_dir'] != 0).sum() if (df_res['predicted_dir'] != 0).sum() > 0 else 0
        
        results_summary[period_name] = {
            "count": len(df_res),
            "accuracy": float(accuracy),
            "mean_return_60m": float(df_res['return_60m'].mean()),
            "correlation": float(df_res['return_60m'].corr(df_res['surprise']))
        }
        db.add_all(detailed_obs_to_save)
        
    # Final Result object
    res_obj = MacroResearchResult(
        run_id=run.id,
        research_name=run.title,
        instrument=symbol,
        methodology="Chronological Out-of-Sample Validation",
        parameters=run.parameters,
        results_json=results_summary
    )
    db.add(res_obj)
    
    run.status = "COMPLETED"
    run.completed_at = datetime.utcnow()
    run.observations_count = sum(r.get("count", 0) for r in results_summary.values())
    db.commit()
    print("Experiment 003 completed.")

if __name__ == "__main__":
    run_experiment_003()
