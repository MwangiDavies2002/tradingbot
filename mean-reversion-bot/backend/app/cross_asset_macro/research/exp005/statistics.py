"""Statistical evaluation for Experiment 005.

- Wilson score confidence intervals for proportions (directional accuracy).
- Exact binomial test p-value vs the 50% baseline (no scipy dependency).
- Benjamini-Hochberg false-discovery-rate correction across the family of
  horizon x model tests (multiple comparisons).
- Expectancy, profit factor, max drawdown on the chronological net-P/L curve.

Dependence caveat: macro events cluster roughly monthly and share regime
exposure; tests treat events as approximately independent, which is
documented as a limitation rather than corrected with block methods.
"""

import math
from typing import Dict, List, Optional, Tuple


def wilson_ci(wins: int, n: int, z: float = 1.959963984540054) -> Tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = wins / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def binomial_p_value(wins: int, n: int, p0: float = 0.5) -> float:
    """Two-sided exact binomial test p-value."""
    if n == 0:
        return float("nan")
    def pmf(k):
        return math.comb(n, k) * (p0 ** k) * ((1 - p0) ** (n - k))
    observed = pmf(wins)
    total = 0.0
    for k in range(n + 1):
        if pmf(k) <= observed * (1 + 1e-9):
            total += pmf(k)
    return min(1.0, total)


def benjamini_hochberg(pvals: List[float]) -> List[float]:
    """BH q-values. Preserves input order."""
    n = len(pvals)
    if n == 0:
        return []
    order = sorted(range(n), key=lambda i: pvals[i])
    ranked = [0.0] * n
    prev_q = 1.0
    for rank in range(n, 0, -1):
        idx = order[rank - 1]
        q = pvals[idx] * n / rank
        prev_q = min(prev_q, q)
        ranked[idx] = min(1.0, prev_q)
    return ranked


def trade_metrics(net_pnls: List[float]) -> Dict:
    closed = [p for p in net_pnls if p is not None]
    n = len(closed)
    wins = [p for p in closed if p > 0]
    losses = [p for p in closed if p <= 0]
    gross_win = sum(wins)
    gross_loss = -sum(losses)
    equity, peak, max_dd = 0.0, 0.0, 0.0
    for p in closed:
        equity += p
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    return {
        "trades": n,
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate": round(len(wins) / n, 4) if n else None,
        "avg_win": round(sum(wins) / len(wins), 2) if wins else 0.0,
        "avg_loss": round(sum(losses) / len(losses), 2) if losses else 0.0,
        "expectancy": round(sum(closed) / n, 2) if n else None,
        "profit_factor": round(gross_win / gross_loss, 4) if gross_loss > 0 else (None if not wins else float("inf")),
        "max_drawdown": round(max_dd, 2),
        "net_pnl": round(sum(closed), 2),
    }


def accuracy_metrics(correct: List[bool], baseline: float = 0.5) -> Dict:
    n = len(correct)
    wins = sum(1 for c in correct if c)
    lo, hi = wilson_ci(wins, n)
    return {
        "predictions": n,
        "correct": wins,
        "accuracy": round(wins / n, 4) if n else None,
        "baseline": baseline,
        "ci95_low": round(lo, 4),
        "ci95_high": round(hi, 4),
        "p_value": binomial_p_value(wins, n, baseline) if n else None,
    }
