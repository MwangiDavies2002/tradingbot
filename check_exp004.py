import os
import sys
from dotenv import load_dotenv

backend_path = os.path.join(os.getcwd(), "mean-reversion-bot", "backend")
sys.path.append(backend_path)
load_dotenv(os.path.join(backend_path, ".env"))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.config import settings
from app.cross_asset_macro.models.models import MacroProspectivePrediction, MacroResearchRun, MacroObservation
import pandas as pd

def check_results(run_id):
    db_url = settings.DATABASE_URL.replace("sqlite+aiosqlite", "sqlite")
    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    db = Session()
    
    preds = db.query(MacroProspectivePrediction).filter(MacroProspectivePrediction.run_id == run_id).all()
    print(f"Total predictions: {len(preds)}")
    
    if not preds:
        return
        
    df = pd.DataFrame([{
        'model': p.model_id,
        'obs_id': p.observation_id,
        'pred_dir': p.predicted_direction,
        'actual_dir': p.actual_direction,
        'is_correct': p.is_correct,
        'pnl': p.pnl_results.get('net_profit') if p.pnl_results else None
    } for p in preds])
    
    print("\nSummary by Model:")
    summary = df.groupby('model').agg({
        'is_correct': ['count', 'sum', 'mean'],
        'pnl': 'sum'
    })
    print(summary)
    
    # Check one snapshot
    if preds[0].pre_event_snapshot:
        print("\nSnapshot keys available:")
        print(preds[0].pre_event_snapshot.keys())

if __name__ == "__main__":
    import sys
    rid = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    check_results(rid)
