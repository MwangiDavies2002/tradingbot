import pandas as pd
import numpy as np
from typing import List, Optional

class DataValidator:
    """
    Validates market and economic data for research integrity.
    """

    @staticmethod
    def validate_price_continuity(df: pd.DataFrame, max_gap_minutes: int = 60) -> List[str]:
        """
        Checks for gaps in time-series price data.
        Assumes 'ts' is a datetime index.
        """
        errors = []
        if df.empty:
            return ["Dataframe is empty"]

        diff = df.index.to_series().diff().dt.total_seconds() / 60
        gaps = diff[diff > max_gap_minutes]
        
        if not gaps.empty:
            errors.append(f"Found {len(gaps)} gaps larger than {max_gap_minutes} minutes.")
            
        return errors

    @staticmethod
    def detect_outliers(series: pd.Series, threshold: float = 5.0) -> pd.Series:
        """
        Detects outliers using Z-score.
        """
        z_scores = np.abs((series - series.mean()) / series.std())
        return z_scores > threshold

    @staticmethod
    def normalize_timestamps(df: pd.DataFrame, tz: str = "UTC") -> pd.DataFrame:
        """
        Ensures timestamps are in the specified timezone.
        """
        if df.index.tz is None:
            df.index = df.index.tz_localize(tz)
        else:
            df.index = df.index.tz_convert(tz)
        return df

    @staticmethod
    def check_look_ahead_bias(event_ts: pd.Timestamp, data_ts: pd.Series) -> bool:
        """
        Ensures no data after event_ts is used in pre-event calculations.
        """
        return (data_ts > event_ts).any()
