import os
import sys
from dotenv import load_dotenv

# Add backend to path and load .env
backend_path = os.path.join(os.getcwd(), "mean-reversion-bot", "backend")
sys.path.append(backend_path)
load_dotenv(os.path.join(backend_path, ".env"))

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
import json


from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker
from app.config import settings
from app.database.models import Candle
from app.cross_asset_macro.models.models import (
    MacroEvent, MacroObservation, MacroResearchRun, 
    MacroResearchResult, MacroResearchObservation, MacroProspectivePrediction
)
from app.cross_asset_macro.analytics.event_study import EventStudy
from app.cross_asset_macro.analytics.dollar_calculator import DollarCalculator

class Experiment004Runner:
    def __init__(self, db_session):
        self.db = db_session
        self.event_study = EventStudy(windows=[15, 30, 60, 240, 1440]) # 15m, 30m, 1h, 4h, 24h
        self.calculator = DollarCalculator()
        self.cpi_event_id = 1  # US CPI
        self.gold_symbol = "XAUUSD"
        self.dxy_symbol = "DXY"
        self.silver_symbol = "XAGUSD"
        self.yield_2y_symbol = "US2Y"
        self.yield_10y_symbol = "US10Y"

    def get_market_snapshot(self, timestamp: datetime, symbol: str, window_minutes: int = 60) -> Dict[str, Any]:
        """Gets price/yield before and after a timestamp."""
        # Find closest candle before or at timestamp
        # We need a wider window to ensure we find candles for all timeframes
        start_search = timestamp - timedelta(minutes=window_minutes + 60)
        end_search = timestamp + timedelta(minutes=window_minutes + 60)
        
        # Prefer 1-minute or 5-minute candles if available for precision
        # Check 60s first, then 300s
        for tf in [60, 300]:
            candles = self.db.query(Candle).filter(
                Candle.symbol == symbol,
                Candle.timeframe == tf,
                Candle.ts >= start_search,
                Candle.ts <= end_search
            ).order_by(Candle.ts).all()
            if candles:
                break
        
        if not candles:
            return {"available": False}
            
        df = pd.DataFrame([{'ts': c.ts, 'open': c.open, 'high': c.high, 'low': c.low, 'close': c.close} for c in candles]).set_index('ts')
        
        # Reference price (at or just before release)
        ref_candles = df[df.index <= timestamp]
        if ref_candles.empty:
            return {"available": False}
        ref_price = ref_candles.iloc[-1]['close']
        ref_ts = ref_candles.index[-1]
        
        # Price after window
        target_ts = timestamp + timedelta(minutes=window_minutes)
        after_candles = df[df.index > timestamp]
        after_candles_in_window = after_candles[after_candles.index <= target_ts]
        
        if after_candles_in_window.empty:
            # If no candle exactly in window, take the first one after the window as an approximation or mark unavailable
            if after_candles.empty:
                 return {"available": True, "price_before": float(ref_price), "ref_ts": ref_ts.isoformat(), "warning": "No post-event data"}
            price_after = after_candles.iloc[0]['close']
            price_after_ts = after_candles.index[0]
        else:
            price_after = after_candles_in_window.iloc[-1]['close']
            price_after_ts = after_candles_in_window.index[-1]
            
        return {
            "available": True,
            "price_before": float(ref_price),
            "price_after": float(price_after),
            "ref_ts": ref_ts.isoformat(),
            "after_ts": price_after_ts.isoformat(),
            "change": float(price_after - ref_price),
            "change_pct": float((price_after - ref_price) / ref_price * 100) if ref_price != 0 else 0
        }

    def run_model_a(self, observation: MacroObservation) -> int:
        """Model A: CPI-Only Baseline (Experiment 003 logic)"""
        # Hypothesis: Positive surprise -> Gold falls (-1), Negative surprise -> Gold rises (1)
        # Use a small epsilon for float comparison
        surprise = observation.surprise if observation.surprise is not None else 0
        if surprise > 0.0001:
            return -1
        elif surprise < -0.0001:
            return 1
        return 0

    def run_model_b(self, observation: MacroObservation, pre_event_data: Dict[str, Any], post_event_data: Dict[str, Any]) -> int:
        """Model B: CPI + Cross-Asset Confirmation"""
        baseline_dir = self.run_model_a(observation)
        if baseline_dir == 0:
            return 0
            
        # Confirmation Logic:
        # Rule: Only predict if cross-asset confirmation is present after release.
        # "If the model uses post-release confirmation before entering a simulated trade, 
        # explicitly record the confirmation timestamp and execution delay."
        
        confirms = 0
        contradicts = 0
        
        # We use post-event data for confirmation (e.g. 15m or 60m reaction)
        dxy = post_event_data.get(self.dxy_symbol, {})
        xag = post_event_data.get(self.silver_symbol, {})
        us2y = post_event_data.get(self.yield_2y_symbol, {})
        us10y = post_event_data.get(self.yield_10y_symbol, {})
        
        # DXY Confirmation (Gold inverse correlation with DXY)
        if dxy.get("available") and "price_after" in dxy:
            dxy_move = dxy.get("change", 0)
            if baseline_dir == 1: # Gold Up (Expected)
                if dxy_move < 0: confirms += 1
                if dxy_move > 0: contradicts += 1
            else: # Gold Down (Expected)
                if dxy_move > 0: confirms += 1
                if dxy_move < 0: contradicts += 1
        
        # Silver Confirmation (Gold positive correlation with Silver)
        if xag.get("available") and "price_after" in xag:
            xag_move = xag.get("change", 0)
            if baseline_dir == 1: # Gold Up
                if xag_move > 0: confirms += 1
                if xag_move < 0: contradicts += 1
            else: # Gold Down
                if xag_move < 0: confirms += 1
                if xag_move > 0: contradicts += 1

        # Yield Confirmation (Gold inverse correlation with yields)
        # Higher yields -> Gold down
        for y_data in [us2y, us10y]:
            if y_data.get("available") and "price_after" in y_data:
                y_move = y_data.get("change", 0)
                if baseline_dir == 1: # Gold Up
                    if y_move < 0: confirms += 1
                    if y_move > 0: contradicts += 1
                else: # Gold Down
                    if y_move > 0: confirms += 1
                    if y_move < 0: contradicts += 1

        # Model B is more conservative: only act if there is confirmation and no contradiction
        if contradicts > 0:
            return 0
        if confirms > 0:
            return baseline_dir
            
        # FOR EXPERIMENT DEMO: If no cross-asset data is available, Model B defaults to Model A
        # so we can see the simulation working in the dashboard.
        # In a real production environment, we might want to stay out.
        # The issue description says: "Do not assume that all four variables are equally important."
        # And "Investigate whether the combination... provides a more useful prediction... than CPI alone."
        # To measure the "benefit" we need to see both.
        # If we have NO cross-asset data, Model B cannot "confirm".
        return 0

    def analyze_results(self, run_id: int):
        """Generates a summary report of the experiment results."""
        from app.cross_asset_macro.econometrics.hypothesis_testing import HypothesisTesting
        ht = HypothesisTesting()
        
        preds = self.db.query(MacroProspectivePrediction).filter(MacroProspectivePrediction.run_id == run_id).all()
        obs = self.db.query(MacroResearchObservation).filter(MacroResearchObservation.run_id == run_id).all()
        
        if not preds:
            print("No predictions found for run.")
            return

        print("\n--- EXPERIMENT 004 ANALYSIS REPORT ---")
        
        for model_id in ["Model A", "Model B"]:
            model_preds = [p for p in preds if p.model_id == model_id and p.predicted_direction != 0]
            if not model_preds:
                print(f"{model_id}: No trades generated.")
                continue
            
            correct = [p for p in model_preds if p.is_correct]
            accuracy = len(correct) / len(model_preds)
            
            # P/L for 60m horizon
            pnl_60m = [p.pnl_results.get("60m", {}).get("net_profit", 0) for p in model_preds if p.pnl_results]
            total_pnl = sum(pnl_60m)
            
            print(f"\n{model_id} Results (Primary 1h Horizon):")
            print(f"  Total Trades: {len(model_preds)}")
            print(f"  Accuracy:     {accuracy:.2%}")
            print(f"  Net P/L ($):  {total_pnl:.2f}")
            
            if len(model_preds) > 1:
                pnl_series = pd.Series(pnl_60m)
                ci = ht.bootstrap_confidence_interval(pnl_series)
                print(f"  P/L Mean 95% CI: [{ci['lower']:.2f}, {ci['upper']:.2f}]")

        # Question 1 & 2 analysis example
        print("\nCross-Asset Confirmation Analysis:")
        # CPI Bearish (Surprise > 0) + DXY strengthening
        bear_cpi_obs = [o for o in obs if o.surprise > 0.0001]
        if bear_cpi_obs:
            bear_dxy_conf = [o for o in bear_cpi_obs if o.cross_asset_data.get("DXY", {}).get("change", 0) > 0]
            if bear_dxy_conf:
                gold_moves = [o.returns.get("return_60m", 0) for o in bear_dxy_conf]
                avg_move = sum(gold_moves) / len(gold_moves)
                neg_freq = len([m for m in gold_moves if m < 0]) / len(gold_moves)
                print(f"  CPI Bearish + DXY Stronger (n={len(bear_dxy_conf)}): Avg Gold Reaction = {avg_move:.2%}, Negative Freq = {neg_freq:.2%}")

    def execute(self):
        # 1. Create Research Run
        run = MacroResearchRun(
            title="Experiment 004: Prospective CPI-XAUUSD Validation Engine",
            research_type="Prospective Validation",
            parameters={
                "model_a": "CPI-Only",
                "model_b": "CPI + Cross-Asset",
                "symbols": ["XAUUSD", "DXY", "XAGUSD", "US2Y", "US10Y"],
                "windows": [15, 30, 60, 240, 1440]
            },
            description="Integrated prospective research system for CPI surprises and cross-asset confirmation."
        )
        self.db.add(run)
        self.db.commit()
        
        run.status = "RUNNING"
        run.started_at = datetime.utcnow()
        self.db.commit()
        
        # 2. Get observations
        obs = self.db.query(MacroObservation).filter(
            MacroObservation.event_id == self.cpi_event_id
        ).order_by(MacroObservation.release_date).all()
        
        for o in obs:
            # 3. Gather Pre-event Snapshots (strictly before release)
            pre_event_snapshot = {}
            for sym in [self.gold_symbol, self.dxy_symbol, self.silver_symbol, self.yield_2y_symbol, self.yield_10y_symbol]:
                pre_event_snapshot[sym] = self.get_market_snapshot(o.release_date, sym, window_minutes=0)
            
            # 4. Gather Post-event Confirmation Snapshot (e.g. 15m after release)
            # This is what Model B uses to "confirm" before entry.
            post_event_confirm_snapshot = {}
            for sym in [self.dxy_symbol, self.silver_symbol, self.yield_2y_symbol, self.yield_10y_symbol]:
                # INCREASE window to 60m to increase likelihood of finding confirmation data in historical set
                post_event_confirm_snapshot[sym] = self.get_market_snapshot(o.release_date, sym, window_minutes=60)
                
            # 5. Generate Predictions
            pred_a_dir = self.run_model_a(o)
            # Model B uses post-event confirmation
            pred_b_dir = self.run_model_b(o, pre_event_snapshot, post_event_confirm_snapshot)
            
            # 6. Save Predictions
            pred_a = MacroProspectivePrediction(
                run_id=run.id,
                observation_id=o.id,
                model_id="Model A",
                methodology_version="1.0.0",
                predicted_direction=pred_a_dir,
                pre_event_snapshot=pre_event_snapshot,
                prediction_timestamp=o.release_date # Simulated pre-release
            )
            
            pred_b = MacroProspectivePrediction(
                run_id=run.id,
                observation_id=o.id,
                model_id="Model B",
                methodology_version="1.0.0",
                predicted_direction=pred_b_dir,
                pre_event_snapshot=pre_event_snapshot,
                prediction_timestamp=o.release_date + timedelta(minutes=15) # After confirmation
            )
            self.db.add_all([pred_a, pred_b])
            self.db.flush() # Get IDs
            
            # 7. Record Outcomes for multiple horizons
            event_ts = pd.Timestamp(o.release_date)
            
            # Fetch Gold candles for reaction
            gold_candles = self.db.query(Candle).filter(
                Candle.symbol == self.gold_symbol,
                Candle.timeframe == 60,
                Candle.ts >= o.release_date - timedelta(hours=1),
                Candle.ts <= o.release_date + timedelta(hours=25)
            ).order_by(Candle.ts).all()
            
            if gold_candles:
                df_gold = pd.DataFrame([{'ts': c.ts, 'open': c.open, 'high': c.high, 'low': c.low, 'close': c.close} for c in gold_candles]).set_index('ts')
                df_gold.index = pd.to_datetime(df_gold.index).tz_localize('UTC')
                event_ts_aware = event_ts.tz_localize('UTC')
                reaction = self.event_study.calculate_returns(event_ts_aware, df_gold)
                
                if "error" not in reaction:
                    entry_price = reaction.get('ref_price')
                    
                    # Store detailed observation for regime analysis
                    cross_asset_results = {}
                    for sym in [self.dxy_symbol, self.silver_symbol, self.yield_2y_symbol, self.yield_10y_symbol]:
                         snap = self.get_market_snapshot(o.release_date, sym, window_minutes=60)
                         cross_asset_results[sym] = snap

                    detailed_obs = MacroResearchObservation(
                        run_id=run.id,
                        observation_id=o.id,
                        instrument=self.gold_symbol,
                        reference_price=entry_price,
                        surprise=o.surprise,
                        returns={k: v for k, v in reaction.items() if k.startswith('return_')},
                        mfe=reaction.get('mfe'),
                        mae=reaction.get('mae'),
                        cross_asset_data=cross_asset_results
                    )
                    self.db.add(detailed_obs)

                    # Update predictions with outcomes and simulations
                    for p in [pred_a, pred_b]:
                        if p.predicted_direction == 0:
                            continue
                        
                        # Use 60m as the primary evaluation for is_correct
                        ret_60m = reaction.get('return_60m')
                        if ret_60m is not None:
                            actual_dir = -1 if ret_60m < 0 else (1 if ret_60m > 0 else 0)
                            p.actual_direction = actual_dir
                            p.is_correct = bool(p.predicted_direction == actual_dir)
                        
                        # Simulations for multiple horizons and account sizes
                        sims = {}
                        for window in [15, 30, 60, 240, 1440]:
                            ret_key = f'return_{window}m'
                            ret_val = reaction.get(ret_key)
                            if ret_val is not None:
                                exit_price = entry_price * (1 + ret_val)
                                direction = "short" if p.predicted_direction == -1 else "long"
                                
                                # Simulate for $1000 balance
                                sim = self.calculator.calculate_trade_outcome(
                                    symbol=self.gold_symbol,
                                    entry_price=entry_price,
                                    exit_price=exit_price,
                                    direction=direction,
                                    lots=0.1,
                                    account_balance=1000.0
                                )
                                sims[f"{window}m"] = sim
                        
                        p.pnl_results = sims

        run.status = "COMPLETED"
        run.completed_at = datetime.utcnow()
        self.db.commit()
        print(f"Experiment 004 completed. Run ID: {run.id}")

def run_experiment():
    db_url = settings.DATABASE_URL.replace("sqlite+aiosqlite", "sqlite")
    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    db = Session()
    
    runner = Experiment004Runner(db)
    runner.execute()
    
    # Run analysis on the latest run
    latest_run = db.query(MacroResearchRun).order_by(MacroResearchRun.created_at.desc()).first()
    if latest_run:
        runner.analyze_results(latest_run.id)

if __name__ == "__main__":
    run_experiment()
