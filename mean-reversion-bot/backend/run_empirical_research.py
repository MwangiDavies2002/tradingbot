import os
import sys
import json
import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Add backend to path
sys.path.append(os.path.join(os.getcwd(), "mean-reversion-bot", "backend"))

from app.config import settings
from app.cross_asset_macro.research.research_runner import ResearchRunner

def run_research(event_id, instrument):
    # Setup sync DB session
    engine = create_engine(settings.DATABASE_URL.replace("sqlite+aiosqlite", "sqlite"))
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    
    try:
        runner = ResearchRunner(db)
        print(f"Running research for Event ID {event_id} on {instrument}...")
        
        # We want to separate positive and negative surprises
        # The ResearchRunner currently doesn't do this separation in its main run_event_study
        # Let's use its components or do it here.
        
        # Get observations
        from app.cross_asset_macro.models.models import MacroObservation
        obs = db.query(MacroObservation).filter(MacroObservation.event_id == event_id).all()
        
        # Get candles for instrument
        from app.database.models import Candle
        # (Assuming local.db sync engine works)
        
        # Since ResearchRunner.run_event_study stores results in DB, we can fetch them if it stores multiple.
        # But it currently seems to store one result per (event, instrument) pair.
        
        result = runner.run_event_study(event_id, instrument)
        
        # Let's perform the detailed analysis here
        from app.cross_asset_macro.analytics.event_study import EventStudy
        from app.cross_asset_macro.data.data_validation import DataValidator
        
        # Re-fetch observations and candles to do split analysis
        observations = db.query(MacroObservation).filter(MacroObservation.event_id == event_id).all()
        
        # Load candles into DataFrame
        import pandas as pd
        candles_query = f"SELECT ts, open, high, low, close FROM candles WHERE symbol = '{instrument}'"
        df_candles = pd.read_sql(candles_query, engine)
        df_candles['ts'] = pd.to_datetime(df_candles['ts'])
        df_candles.set_index('ts', inplace=True)
        
        study = EventStudy()
        all_reactions = []
        
        for ob in observations:
            reaction = study.calculate_returns(ob.release_date, df_candles)
            if "error" not in reaction:
                reaction['surprise'] = ob.surprise
                all_reactions.append(reaction)
        
        reactions_df = pd.DataFrame(all_reactions)
        
        pos_surprises = reactions_df[reactions_df['surprise'] > 0]
        neg_surprises = reactions_df[reactions_df['surprise'] < 0]
        zero_surprises = reactions_df[reactions_df['surprise'] == 0]
        
        print("\n=== DETAILED ANALYSIS ===")
        print(f"Positive Surprises (n={len(pos_surprises)}):")
        if not pos_surprises.empty:
            print(f"  Mean 60m Return: {pos_surprises['return_60m'].mean()*100:.4f}%")
            print(f"  Median 60m Return: {pos_surprises['return_60m'].median()*100:.4f}%")
            print(f"  Win Rate (Negative): {(pos_surprises['return_60m'] < 0).mean()*100:.1f}%")

        print(f"Negative Surprises (n={len(neg_surprises)}):")
        if not neg_surprises.empty:
            print(f"  Mean 60m Return: {neg_surprises['return_60m'].mean()*100:.4f}%")
            print(f"  Median 60m Return: {neg_surprises['return_60m'].median()*100:.4f}%")
            print(f"  Win Rate (Positive): {(neg_surprises['return_60m'] > 0).mean()*100:.1f}%")
            print(f"  Avg MFE (Long): {neg_surprises['mfe'].mean()*100:.4f}%")
            print(f"  Avg MAE (Long): {neg_surprises['mae'].mean()*100:.4f}%")
            
        # Hypothesis Testing (t-test between positive and negative surprise reactions)
        if len(pos_surprises) > 1 and len(neg_surprises) > 1:
            from app.cross_asset_macro.econometrics.hypothesis_testing import HypothesisTesting
            tester = HypothesisTesting()
            test_res = tester.t_test(pos_surprises['return_60m'], neg_surprises['return_60m'])
            print(f"\nStatistical Significance (Welch's t-test):")
            print(f"  P-value: {test_res['p_value']:.4f}")
            print(f"  Significant at 0.05: {'Yes' if test_res['p_value'] < 0.05 else 'No'}")
            
            # Bootstrap CI for positive surprises
            ci_pos = tester.bootstrap_confidence_interval(pos_surprises['return_60m'])
            print(f"  95% CI (Positive): [{ci_pos['lower']*100:.4f}%, {ci_pos['upper']*100:.4f}%]")
        
        # Output detailed results
        print("\n=== RESEARCH RESULTS ===")
        print(f"Event: {result.get('event_name')}")
        print(f"Symbol: {result.get('symbol')}")
        print(f"Sample Size (n): {result.get('sample_size')}")
        print(f"Avg 5m Return: {result.get('avg_return_5m', 0)*100:.4f}%")
        print(f"Avg 60m Return: {result.get('avg_return_60m', 0)*100:.4f}%")
        print(f"Correlation with Surprise: {result.get('correlation_with_surprise', 0):.4f}")
        if result.get('warning'):
            print(f"Warning: {result.get('warning')}")
        
        # Save to file for further analysis
        with open("research_output.json", "w") as f:
            json.dump(result, f, indent=2)
            
        return result
    finally:
        db.close()

if __name__ == "__main__":
    event_id = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    instrument = sys.argv[2] if len(sys.argv) > 2 else "XAUUSD"
    run_research(event_id, instrument)
