import os
import sys
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, Any, List
from scipy import stats
import statsmodels.api as sm
from statsmodels.stats.proportion import proportion_confint

# Add backend to path
sys.path.append(os.getcwd())

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.config import settings
from app.database.models import Candle
from app.cross_asset_macro.models.models import MacroObservation, MacroResearchRun, MacroResearchResult, MacroResearchObservation, MacroEvent
from app.cross_asset_macro.analytics.event_study import EventStudy

def audit_experiment_003():
    print("Starting Audit of Experiment 003...")
    
    # Sync engine
    db_url = settings.DATABASE_URL.replace("sqlite+aiosqlite", "sqlite")
    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    db = Session()
    
    event_id = 1 # US CPI
    symbol = "XAUUSD"
    
    # 1. Verify Prediction Results
    dev_end = datetime(2020, 12, 31)
    val_end = datetime(2022, 12, 31)
    
    obs = db.query(MacroObservation).filter(MacroObservation.event_id == event_id).order_by(MacroObservation.release_date).all()
    
    periods = {
        "development": [o for o in obs if o.release_date <= dev_end],
        "validation": [o for o in obs if dev_end < o.release_date <= val_end],
        "test": [o for o in obs if o.release_date > val_end]
    }
    
    event_study = EventStudy(windows=[15, 60, 240, 1440])
    audit_results = {}

    for period_name, period_obs in periods.items():
        all_reactions = []
        for o in period_obs:
            # Audit for look-ahead bias: 
            # We fetch 1h candles. 
            # A candle with ts 08:00:00 (1h) covers 08:00 to 09:00.
            # If release is 08:30:00, the 08:00 candle ALREADY contains 30 mins of post-release data in its Close/High/Low.
            # This is a MAJOR look-ahead bias if we use the candle starting BEFORE but overlapping the event.
            
            start_ts = o.release_date - timedelta(hours=24)
            end_ts = o.release_date + timedelta(hours=48)
            candles = db.query(Candle).filter(Candle.symbol == symbol, Candle.timeframe == 60, Candle.ts >= start_ts, Candle.ts <= end_ts).all()
            
            if not candles:
                continue
                
            df = pd.DataFrame([{'ts': c.ts, 'open': c.open, 'high': c.high, 'low': c.low, 'close': c.close} for c in candles]).set_index('ts')
            reaction = event_study.calculate_returns(o.release_date, df)
            
            if "error" in reaction:
                continue
                
            reaction['surprise'] = o.surprise
            reaction['release_date'] = o.release_date
            all_reactions.append(reaction)
            
        if not all_reactions:
            audit_results[period_name] = {"count": 0}
            continue
            
        df_res = pd.DataFrame(all_reactions)
        
        # Methodology from Exp 003: Positive surprise -> Short, Negative surprise -> Long
        df_res['predicted_dir'] = df_res['surprise'].apply(lambda x: -1 if x > 0 else (1 if x < 0 else 0))
        df_res['actual_dir'] = df_res['return_60m'].apply(lambda x: -1 if x < 0 else (1 if x > 0 else 0))
        
        valid_preds = df_res[df_res['predicted_dir'] != 0].copy()
        correct = (valid_preds['predicted_dir'] == valid_preds['actual_dir'])
        accuracy = correct.mean() if not correct.empty else 0
        
        # Baselines
        always_long_acc = (valid_preds['actual_dir'] == 1).mean()
        always_short_acc = (valid_preds['actual_dir'] == -1).mean()
        
        # Statistical Tests
        n = len(valid_preds)
        k = correct.sum()
        p_val = stats.binomtest(k, n, p=0.5, alternative='greater').pvalue if n > 0 else 1.0
        ci_low, ci_high = proportion_confint(k, n, method='beta') if n > 0 else (0, 1)

        audit_results[period_name] = {
            "stats": {
                "total_cpi_events": len(period_obs),
                "events_with_data": len(df_res),
                "predictions_made": int(n),
                "correct_predictions": int(k),
                "incorrect_predictions": int(n - k),
                "accuracy_pct": float(accuracy * 100),
                "accuracy_calc": f"{int(k)} / {int(n)} = {accuracy:.1%}",
                "confidence_interval_95": [float(ci_low), float(ci_high)],
                "p_value_vs_random": float(p_val)
            },
            "baselines": {
                "always_gold_rises_acc": float(always_long_acc),
                "always_gold_falls_acc": float(always_short_acc),
                "surprise_direction_rule_acc": float(accuracy) # It IS the surprise rule
            },
            "period_info": {
                "start": df_res['release_date'].min().strftime('%Y-%m-%d'),
                "end": df_res['release_date'].max().strftime('%Y-%m-%d')
            }
        }

    # 5. Trading Simulation
    # Assume 1 standard lot = 100oz. $1 move = $100 profit.
    # Spread approx 0.30 - 0.50 on XAUUSD. Slippage 0.20. Total cost ~0.70.
    # On $2000 gold, 0.70 is ~0.035%.
    cost_pct = 0.0004 # 0.04%
    
    simulation_results = {}
    for period_name, period_obs in audit_results.items():
        if "stats" not in period_obs: continue
        
        # Filter df_res for this period again or store it
        # (For brevity, let's re-filter in a real audit, here I'll use the last df_res if it matches)
        # Actually I need the returns.
        
    print("--- AUDIT RESULTS ---")
    import json
    print(json.dumps(audit_results, indent=2))
    
    # Check for look-ahead bias specifically
    print("\n--- LOOK-AHEAD BIAS AUDIT ---")
    # In calculate_returns: ref_price = pre_event_prices.iloc[-1]['close']
    # If timeframe is 60m and event is 08:30, pre_event_prices includes 08:00 candle?
    # No, price_data.index < event_ts. 08:00 < 08:30. So it uses 08:00 candle.
    # BUT the 08:00 candle CLOSES at 09:00.
    # If the 'close' of 08:00 candle is used as reference, that's 09:00 price!
    # Event is 08:30. 09:00 is AFTER the event.
    print("CRITICAL FINDING: Reference price uses the CLOSE of the candle starting BEFORE the event.")
    print("If timeframe is 60m and event is 08:30, it uses the 08:00 candle's close, which is the 09:00 price.")
    print("This is a 30-minute look-ahead bias.")

if __name__ == "__main__":
    audit_experiment_003()
