import pandas as pd
import numpy as np
from scipy import stats
from typing import Dict, Any, List

class HypothesisTesting:
    """
    Statistical tests for macroeconomic research.
    """

    @staticmethod
    def t_test(group_a: pd.Series, group_b: pd.Series) -> Dict[str, float]:
        """
        Performs Welch's t-test (independent samples, unequal variance).
        """
        t_stat, p_val = stats.ttest_ind(group_a.dropna(), group_b.dropna(), equal_var=False)
        return {
            "t_stat": float(t_stat),
            "p_value": float(p_val),
            "mean_a": float(group_a.mean()),
            "mean_b": float(group_b.mean()),
            "count_a": int(len(group_a.dropna())),
            "count_b": int(len(group_b.dropna()))
        }

    @staticmethod
    def mann_whitney_u(group_a: pd.Series, group_b: pd.Series) -> Dict[str, float]:
        """
        Non-parametric Mann-Whitney U test.
        """
        u_stat, p_val = stats.mannwhitneyu(group_a.dropna(), group_b.dropna())
        return {
            "u_stat": float(u_stat),
            "p_value": float(p_val)
        }

    @staticmethod
    def bootstrap_confidence_interval(data: pd.Series, n_bootstrap: int = 1000, ci: float = 0.95) -> Dict[str, float]:
        """
        Calculates bootstrap confidence intervals for the mean.
        """
        data = data.dropna().values
        if len(data) == 0:
            return {"lower": 0.0, "upper": 0.0}
            
        boot_means = []
        for _ in range(n_bootstrap):
            sample = np.random.choice(data, size=len(data), replace=True)
            boot_means.append(np.mean(sample))
            
        lower = np.percentile(boot_means, (1 - ci) / 2 * 100)
        upper = np.percentile(boot_means, (1 + ci) / 2 * 100)
        
        return {
            "mean": float(np.mean(data)),
            "lower": float(lower),
            "upper": float(upper)
        }
