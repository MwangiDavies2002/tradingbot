import pandas as pd
import numpy as np
from typing import List, Optional

class SurpriseCalculator:
    """
    Calculates raw and standardized economic surprises.
    """

    @staticmethod
    def calculate_raw_surprise(actual: float, forecast: float) -> float:
        return actual - forecast

    @staticmethod
    def calculate_standardized_surprise(actual: float, forecast: float, historical_surprises: List[float]) -> float:
        """
        Standardized Surprise = (Actual - Consensus) / Historical Standard Deviation of Surprises
        """
        raw = actual - forecast
        if not historical_surprises:
            return 0.0
            
        std = np.std(historical_surprises)
        if std == 0:
            return 0.0
            
        return raw / std

    @staticmethod
    def rolling_standardized_surprise(df: pd.DataFrame, window: int = 12) -> pd.Series:
        """
        Calculates standardized surprise using a rolling window of historical surprises.
        Assumes df has 'actual' and 'forecast' columns.
        """
        raw_surprises = df['actual'] - df['forecast']
        rolling_std = raw_surprises.shift(1).rolling(window=window, min_periods=window).std()
        return raw_surprises / rolling_std
