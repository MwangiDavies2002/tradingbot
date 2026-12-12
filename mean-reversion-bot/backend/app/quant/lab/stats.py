"""stats.py
────────────────────────────────────────────────────────────────────────────────
Statistical evaluation for lab runs. Framework-level: every experiment gets
the same machinery, so results are comparable across families.

  * per-cohort metrics: expectancy (R), profit factor, win rate, max DD,
    Sharpe / Sortino (per-event), Wilson CI on the win rate
  * mean-R t-test (Welch) vs 0, optional stationary-block bootstrap CI
    (seeded — reproducible)
  * Bonferroni correction across the full tested hypothesis grid
  * independent-event counting and overlapping-trade detection live in
    simulation.py; this module only consumes the resulting cohorts.

No live trading: these functions are pure.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

try:
    from scipy import stats as st
except Exception:                       # scipy optional at runtime
    st = None


def mean_r(rs: list | np.ndarray) -> float | None:
    a = np.asarray([r for r in np.asarray(rs, dtype=float) if np.isfinite(r)]) if len(rs) else np.array([])
    return float(a.mean()) if len(a) else None


def profit_factor(rs) -> float | None:
    a = np.asarray([r for r in np.asarray(rs, dtype=float) if np.isfinite(r)])
    gains = a[a > 0].sum()
    losses = -a[a < 0].sum()
    if losses <= 0:
        # Zero losses makes the ratio mathematically infinite; report None
        # ("no losses observed") so results stay valid, strict JSON.
        return None
    return float(gains / losses)


def win_rate(rs) -> float | None:
    a = np.asarray([r for r in np.asarray(rs, dtype=float) if np.isfinite(r)])
    return float((a > 0).mean()) if len(a) else None


def max_drawdown_r(rs) -> float | None:
    a = np.asarray([r for r in np.asarray(rs, dtype=float) if np.isfinite(r)])
    if len(a) == 0:
        return None
    eq = np.cumsum(a)
    peak = np.maximum.accumulate(eq)
    dd = peak - eq
    return float(dd.max())


def sharpe_sortino(rs) -> tuple[float | None, float | None]:
    a = np.asarray([r for r in np.asarray(rs, dtype=float) if np.isfinite(r)])
    if len(a) < 2 or a.std(ddof=1) == 0:
        return None, None
    sh = float(a.mean() / a.std(ddof=1) * math.sqrt(len(a)))
    downside = a[a < 0]
    ds = downside.std(ddof=1) if len(downside) > 1 else (a.std(ddof=1) if a.std(ddof=1) else None)
    so = float(a.mean() / ds * math.sqrt(len(a))) if ds else None
    return sh, so


def wilson_ci(k: int, n: int, z: float = 1.959964) -> tuple[float, float] | tuple[None, None]:
    if n <= 0:
        return None, None
    p = k / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    spread = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (centre - spread) / denom, (centre + spread) / denom


def ttest_mean(rs) -> tuple[float | None, float | None]:
    """(t_stat, two-sided p) of mean(R) vs 0."""
    if st is None:
        return None, None
    a = np.asarray([r for r in np.asarray(rs, dtype=float) if np.isfinite(r)])
    if len(a) < 2:
        return None, None
    t, p = st.ttest_1samp(a, 0.0)
    if not np.isfinite(t):
        return None, None
    return float(t), float(p)


def block_bootstrap_mean_ci(rs, n_boot=2000, block=10, seed=1234,
                            alpha=0.05) -> tuple[float, float] | tuple[None, None]:
    """Stationary-block bootstrap CI of mean(R) (seeded → deterministic)."""
    a = np.asarray([r for r in np.asarray(rs, dtype=float) if np.isfinite(r)])
    if len(a) < 5:
        return None, None
    rng = np.random.default_rng(int(seed))
    n = len(a)
    # block length shrinks for short series so the resample still varies
    bl = max(2, min(int(block), n // 2))
    n_blocks = int(math.ceil(n / bl))
    means = np.empty(int(n_boot))
    for b in range(int(n_boot)):
        starts = rng.integers(0, max(1, n - bl), size=n_blocks)
        sample = np.concatenate([a[s:s + bl] for s in starts])[:n]
        means[b] = sample.mean()
    lo = float(np.quantile(means, alpha / 2))
    hi = float(np.quantile(means, 1 - alpha / 2))
    return lo, hi


def bonferroni_alpha(n_hypotheses: int, alpha: float = 0.05) -> float:
    n = max(1, int(n_hypotheses))
    return alpha / n


def cohort_metrics(rs, n_events: int | None = None, seed: int = 1234,
                   bootstrap: bool = False) -> dict:
    """Full metric block for one cohort of R-multiples."""
    a = np.asarray([r for r in np.asarray(rs, dtype=float) if np.isfinite(r)]) if rs is not None else np.array([])
    n = len(a)
    sh, so = sharpe_sortino(rs)
    k = int((a > 0).sum()) if n else 0
    wr = win_rate(rs) if n else None
    wl, wh = (None, None) if wr is None else wilson_ci(k, n)
    t, p = (None, None) if n < 2 else ttest_mean(rs)
    bl = bh = None
    if bootstrap and n >= 5:
        bl, bh = block_bootstrap_mean_ci(rs, seed=seed)
    return {
        "n": n,
        "n_events_reported": n if n_events is None else int(n_events),
        "expectancy_R": mean_r(rs),
        "profit_factor": profit_factor(rs),
        "win_rate": wr,
        "win_rate_ci": [wl, wh],
        "max_dd_R": max_drawdown_r(rs),
        "sharpe_per_event": sh,
        "sortino_per_event": so,
        "t_stat": t,
        "p_value": p,
        "bootstrap_ci": [bl, bh],
        "median_R": float(np.median(a)) if n else None,
        "best_R": float(a.max()) if n else None,
        "worst_R": float(a.min()) if n else None,
    }


def sign_consistency(struct: dict[str, dict]) -> dict:
    """Which configs are sign-consistent (same expectancy sign) across the
    dev/validation/OOS cohorts."""
    pos, neg, insufficient = [], [], []
    for key, by_cohort in struct.items():
        exps = {c: m.get("expectancy_R") for c, m in by_cohort.items()
                if isinstance(m, dict)}
        vals = [v for v in exps.values() if v is not None]
        if len(vals) < 3:
            insufficient.append(key)
        elif all(v > 0 for v in vals):
            pos.append(key)
        elif all(v < 0 for v in vals):
            neg.append(key)
        else:
            insufficient.append(key)
    return {"positive": pos, "negative": neg, "insufficient": insufficient}
