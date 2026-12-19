import pandas as pd
import numpy as np
from datetime import timedelta
from typing import List, Dict, Any, Optional

class EventStudy:
    """
    Core engine for calculating market reactions around macroeconomic events.
    """

    def __init__(self, windows: Optional[List[int]] = None):
        # Windows in minutes after the event
        self.windows = windows or [5, 15, 30, 60, 240, 1440]

    def calculate_returns(self, event_ts: pd.Timestamp, price_data: pd.DataFrame, direction: str = "long") -> Dict[str, Any]:
        """
        Calculates returns for various windows relative to the price BEFORE event_ts.
        price_data must have 'close', 'high', 'low' columns and datetime index (opening time).
        
        direction: "long" or "short" - affects MFE/MAE calculation.
        """
        results = {}
        
        # Ensure event_ts is tz-aware if data is
        if price_data.index.tz is not None and event_ts.tz is None:
            event_ts = event_ts.tz_localize(price_data.index.tz)

        # Find pre-event reference price (strictly BEFORE event)
        # We assume timestamps are opening times. 
        # A candle starting AT event_ts is post-event or during-event.
        pre_event_prices = price_data[price_data.index < event_ts]
        if pre_event_prices.empty:
            return {"error": "No pre-event price data found"}
            
        ref_price = pre_event_prices.iloc[-1]['close']
        results['ref_price'] = ref_price
        results['ref_ts'] = pre_event_prices.index[-1]

        for window in self.windows:
            target_ts = event_ts + timedelta(minutes=window)
            # Post-event window: from event_ts onwards
            post_event_prices = price_data[event_ts:target_ts]
            
            if post_event_prices.empty:
                results[f'return_{window}m'] = None
                continue
                
            last_price = post_event_prices.iloc[-1]['close']
            ret = (last_price / ref_price) - 1
            log_ret = np.log(last_price / ref_price)
            
            results[f'return_{window}m'] = ret
            results[f'log_return_{window}m'] = log_ret
            results[f'abs_change_{window}m'] = last_price - ref_price

        # Calculate Max Favorable/Adverse Excursion within max window
        max_window_ts = event_ts + timedelta(minutes=max(self.windows))
        window_data = price_data[event_ts:max_window_ts]
        
        if not window_data.empty:
            high_move = (window_data['high'].max() / ref_price) - 1
            low_move = (window_data['low'].min() / ref_price) - 1
            
            # Floor/Cap moves at 0 if they don't exceed the ref_price in that direction?
            # Actually, MFE should be max(0, move) and MAE should be min(0, move) for long?
            # Let's stick to standard definition: MFE is max favorable, MAE is max adverse.
            # If price only goes down for a long, MFE is 0 (or less if we don't floor).
            # Most researchers floor MFE/MAE at 0.
            
            if direction == "long":
                results['mfe'] = max(0.0, high_move)
                results['mae'] = min(0.0, low_move)
            else:
                # For short: price going down is favorable
                # If price moves from 100 to 98, low_move is -0.02. MFE is +0.02.
                results['mfe'] = max(0.0, -low_move)
                results['mae'] = min(0.0, -high_move)
            
            results['max_high_ret'] = high_move
            results['max_low_ret'] = low_move
            
        return results

    def calculate_volatility_impact(self, event_ts: pd.Timestamp, price_data: pd.DataFrame, 
                                   pre_window_h: int = 24, post_window_h: int = 24) -> Dict[str, float]:
        """
        Compares realized volatility before and after the event.
        """
        pre_start = event_ts - timedelta(hours=pre_window_h)
        post_end = event_ts + timedelta(hours=post_window_h)
        
        pre_data = price_data[pre_start:event_ts]
        post_data = price_data[event_ts:post_end]
        
        vol_results = {}
        if len(pre_data) > 2:
            vol_results['pre_event_vol'] = pre_data['close'].pct_change().std() * np.sqrt(len(pre_data))
        if len(post_data) > 2:
            vol_results['post_event_vol'] = post_data['close'].pct_change().std() * np.sqrt(len(post_data))
            
        return vol_results
