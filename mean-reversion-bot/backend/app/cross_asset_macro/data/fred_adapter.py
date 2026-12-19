import os
import requests
import pandas as pd
from datetime import datetime
from typing import Optional, List, Dict
from app.config import settings

class FredAdapter:
    """
    Adapter for Federal Reserve Economic Data (FRED) API.
    Used for fetching historical macroeconomic time series and release dates.
    """
    
    BASE_URL = "https://api.stlouisfed.org/fred"
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("FRED_API_KEY")
        if not self.api_key:
            raise ValueError("FRED_API_KEY not found in environment or provided.")

    def fetch_series(self, series_id: str, observation_start: Optional[str] = None) -> pd.DataFrame:
        """
        Fetches historical data for a given series ID.
        """
        params = {
            "series_id": series_id,
            "api_key": self.api_key,
            "file_type": "json",
        }
        if observation_start:
            params["observation_start"] = observation_start
            
        endpoint = f"{self.BASE_URL}/series/observations"
        response = requests.get(endpoint, params=params)
        response.raise_for_status()
        
        data = response.json()["observations"]
        df = pd.DataFrame(data)
        df["date"] = pd.to_datetime(df["date"])
        df["value"] = pd.to_numeric(df["value"], errors="coerce")
        return df.dropna(subset=["value"])

    def fetch_series_releases(self, series_id: str) -> List[Dict]:
        """
        Fetches release information for a series (to get actual release times if available).
        Note: FRED primarily provides dates; exact minute-level timestamps might need other sources
        or specific ALFRED vintage data.
        """
        params = {
            "series_id": series_id,
            "api_key": self.api_key,
            "file_type": "json",
        }
        endpoint = f"{self.BASE_URL}/series/releases"
        response = requests.get(endpoint, params=params)
        response.raise_for_status()
        return response.json()["releases"]

    def get_vintages(self, series_id: str) -> List[str]:
        """
        Returns all available vintage dates for a series.
        """
        params = {
            "series_id": series_id,
            "api_key": self.api_key,
            "file_type": "json",
        }
        endpoint = f"{self.BASE_URL}/series/vintagedates"
        response = requests.get(endpoint, params=params)
        response.raise_for_status()
        return response.json()["vintage_dates"]
