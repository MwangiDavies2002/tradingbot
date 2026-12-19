import pandas as pd
import numpy as np
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional

from app.cross_asset_macro.models.models import (
    MacroEvent, MacroObservation, MacroResearchResult, 
    MacroResearchRun, MacroResearchObservation
)
from app.cross_asset_macro.analytics.event_study import EventStudy
from app.cross_asset_macro.econometrics.hypothesis_testing import HypothesisTesting
from app.database.models import Candle

class ResearchRunner:
    """
    Orchestrates macro research experiments.
    """

    def __init__(self, db: Session):
        self.db = db
        self.event_study = EventStudy()
        self.hypothesis_tester = HypothesisTesting()

    def create_research_run(self, title: str, research_type: str, parameters: Dict[str, Any], description: str = None) -> MacroResearchRun:
        run = MacroResearchRun(
            title=title,
            description=description,
            research_type=research_type,
            parameters=parameters,
            status="PENDING"
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        return run

    def run_event_study(self, event_id: int, symbol: str, timeframe: int = 60, run_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Runs an event study for a specific macro event and financial instrument.
        """
        event = self.db.query(MacroEvent).filter(MacroEvent.id == event_id).first()
        observations = self.db.query(MacroObservation).filter(MacroObservation.event_id == event_id).all()
        
        if not event or not observations:
            return {"error": "Event or observations not found"}

        # If no run_id provided, create a transient one (though we prefer explicit runs now)
        if run_id:
            run = self.db.query(MacroResearchRun).filter(MacroResearchRun.id == run_id).first()
        else:
            run = self.create_research_run(
                title=f"Event Study: {event.name} on {symbol}",
                research_type="Event Study",
                parameters={"event_id": event_id, "symbol": symbol, "timeframe": timeframe}
            )
        
        run.status = "RUNNING"
        run.started_at = datetime.utcnow()
        self.db.commit()

        try:
            all_reactions = []
            detailed_obs_to_save = []
            
            for obs in observations:
                # Fetch relevant candles around the observation release_date
                start_ts = obs.release_date - timedelta(hours=2)
                end_ts = obs.release_date + timedelta(hours=24)
                
                candles = self.db.query(Candle).filter(
                    Candle.symbol == symbol,
                    Candle.timeframe == timeframe,
                    Candle.ts >= start_ts,
                    Candle.ts <= end_ts
                ).order_by(Candle.ts).all()
                
                if not candles:
                    # Save a skipped observation
                    detailed_obs = MacroResearchObservation(
                        run_id=run.id,
                        observation_id=obs.id,
                        instrument=symbol,
                        is_excluded=True,
                        exclusion_reason="No market data"
                    )
                    detailed_obs_to_save.append(detailed_obs)
                    continue
                    
                df = pd.DataFrame([{
                    'ts': c.ts,
                    'open': c.open,
                    'high': c.high,
                    'low': c.low,
                    'close': c.close
                } for c in candles]).set_index('ts')
                
                reaction = self.event_study.calculate_returns(obs.release_date, df)
                
                if "error" in reaction:
                     detailed_obs = MacroResearchObservation(
                        run_id=run.id,
                        observation_id=obs.id,
                        instrument=symbol,
                        is_excluded=True,
                        exclusion_reason=reaction["error"]
                    )
                     detailed_obs_to_save.append(detailed_obs)
                     continue

                reaction['release_date'] = obs.release_date
                reaction['surprise'] = obs.surprise
                reaction['surprise_std'] = obs.surprise_std
                all_reactions.append(reaction)

                # Prepare detailed observation for persistence
                detailed_obs = MacroResearchObservation(
                    run_id=run.id,
                    observation_id=obs.id,
                    instrument=symbol,
                    reference_price=reaction.get('reference_price'),
                    surprise=obs.surprise,
                    returns={k: v for k, v in reaction.items() if k.startswith('return_')},
                    mfe=reaction.get('mfe'),
                    mae=reaction.get('mae'),
                    is_excluded=False
                )
                detailed_obs_to_save.append(detailed_obs)

            if not all_reactions:
                run.status = "FAILED"
                run.error_message = "No market data found for event observations"
                run.completed_at = datetime.utcnow()
                self.db.commit()
                return {"error": "No market data found for event observations"}

            reactions_df = pd.DataFrame(all_reactions)
            
            # Aggregate results
            summary = {
                "symbol": symbol,
                "event_name": event.name,
                "sample_size": len(reactions_df),
                "avg_return_5m": float(reactions_df['return_5m'].mean()) if 'return_5m' in reactions_df else 0,
                "avg_return_15m": float(reactions_df['return_15m'].mean()) if 'return_15m' in reactions_df else 0,
                "avg_return_60m": float(reactions_df['return_60m'].mean()) if 'return_60m' in reactions_df else 0,
                "avg_return_4h": float(reactions_df['return_4h'].mean()) if 'return_4h' in reactions_df else 0,
                "avg_return_24h": float(reactions_df['return_24h'].mean()) if 'return_24h' in reactions_df else 0,
                "correlation_with_surprise": float(reactions_df['return_60m'].corr(reactions_df['surprise'])) if 'surprise' in reactions_df and 'return_60m' in reactions_df and reactions_df['surprise'].notnull().any() else 0,
                "warning": "Small sample size (n < 10). Results may not be statistically significant." if len(reactions_df) < 10 else None
            }
            
            # Additional statistics
            pos_surp = reactions_df[reactions_df['surprise'] > 0]
            neg_surp = reactions_df[reactions_df['surprise'] < 0]
            
            summary["positive_surprise_stats"] = {
                "count": len(pos_surp),
                "mean_return_60m": float(pos_surp['return_60m'].mean()) if not pos_surp.empty else 0,
                "median_return_60m": float(pos_surp['return_60m'].median()) if not pos_surp.empty else 0,
                "negative_reaction_freq": float((pos_surp['return_60m'] < 0).mean()) if not pos_surp.empty else 0
            }
            summary["negative_surprise_stats"] = {
                "count": len(neg_surp),
                "mean_return_60m": float(neg_surp['return_60m'].mean()) if not neg_surp.empty else 0,
                "median_return_60m": float(neg_surp['return_60m'].median()) if not neg_surp.empty else 0,
                "positive_reaction_freq": float((neg_surp['return_60m'] > 0).mean()) if not neg_surp.empty else 0
            }

            if len(pos_surp) > 1 and len(neg_surp) > 1:
                t_test_res = self.hypothesis_tester.t_test(pos_surp['return_60m'], neg_surp['return_60m'])
                summary["t_test"] = t_test_res
                
            # Store result
            res = MacroResearchResult(
                run_id=run.id,
                research_name=f"Event Study: {event.name} on {symbol}",
                event_id=event_id,
                instrument=symbol,
                methodology="Standard Event Study v2",
                parameters={"timeframe": timeframe, "windows": self.event_study.windows},
                results_json=summary
            )
            self.db.add(res)
            
            # Save detailed observations
            self.db.add_all(detailed_obs_to_save)
            
            # Update run
            run.status = "COMPLETED"
            run.completed_at = datetime.utcnow()
            run.events_count = 1
            run.observations_count = len(detailed_obs_to_save)
            
            self.db.commit()
            return summary

        except Exception as e:
            self.db.rollback()
            run.status = "FAILED"
            run.error_message = str(e)
            run.completed_at = datetime.utcnow()
            self.db.commit()
            raise e
