"""
json_safety.py
────────────────────────────────────────────────────────────────────────────────
Non-finite float handling for API responses.

WHY:
    Python's json encoder emits Infinity/NaN tokens for non-finite floats by
    default. Those tokens are not valid JSON (RFC 8259) and break strict
    parsers, including browser JSON.parse. Financial metrics are exactly
    where they appear: profit factors with zero losses, Sharpe ratios over
    zero-variance return series, expectancy over empty samples.

POLICY:
    Non-finite values are serialized as an explicit null — "unknown", not a
    misleading finite number. Callers that need to distinguish "no losses"
    from "not computed" must carry a separate flag (see BacktestReport's
    profit_factor_defined).

USAGE:
    return sanitize_finite({...metric dict...})
────────────────────────────────────────────────────────────────────────────────
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np


def finite_or_none(value: Any) -> Any:
    """Return value if it is a finite float, else None for non-finite floats.
    Non-float inputs are returned unchanged."""
    if isinstance(value, (float, np.floating)) and not math.isfinite(float(value)):
        return None
    return value


def sanitize_finite(obj: Any) -> Any:
    """Recursively replace non-finite floats with None inside dicts/lists/tuples.
    Handles numpy scalars and arrays so metric payloads composed from numpy
    results are safe to serialize."""
    if isinstance(obj, np.generic):
        return sanitize_finite(obj.item())
    if isinstance(obj, np.ndarray):
        return sanitize_finite(obj.tolist())
    if isinstance(obj, float):
        return finite_or_none(obj)
    if isinstance(obj, dict):
        return {key: sanitize_finite(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize_finite(value) for value in obj]
    return obj
