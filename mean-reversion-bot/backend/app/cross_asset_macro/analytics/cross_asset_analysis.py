import pandas as pd
import numpy as np
from typing import Dict, List, Optional

class CrossAssetAnalysis:
    """
    Analyzes relationships between multiple assets around macro events.
    """

    @staticmethod
    def calculate_correlations(returns_dict: Dict[str, pd.Series], method: str = "pearson") -> pd.DataFrame:
        """
        Calculates correlation matrix between multiple assets.
        returns_dict maps asset name to a series of returns across different event occurrences.
        """
        df = pd.DataFrame(returns_dict)
        return df.corr(method=method)

    @staticmethod
    def rolling_correlation(asset_a: pd.Series, asset_b: pd.Series, window: int = 20) -> pd.Series:
        """
        Calculates rolling correlation between two assets.
        """
        return asset_a.rolling(window=window).corr(asset_b)

    @staticmethod
    def lead_lag_analysis(asset_a: pd.Series, asset_b: pd.Series, max_lag: int = 5) -> Dict[int, float]:
        """
        Calculates correlation for different lags.
        """
        corrs = {}
        for lag in range(-max_lag, max_lag + 1):
            if lag < 0:
                corrs[lag] = asset_a.corr(asset_b.shift(abs(lag)))
            elif lag > 0:
                corrs[lag] = asset_a.shift(lag).corr(asset_b)
            else:
                corrs[lag] = asset_a.corr(asset_b)
        return corrs
