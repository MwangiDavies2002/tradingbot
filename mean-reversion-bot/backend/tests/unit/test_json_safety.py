"""Stage 1 regression: non-finite floats must serialize as null (C12).

Infinity/NaN tokens are not valid JSON (RFC 8259) and break strict parsers.
Every value passing through sanitize_finite must survive
json.dumps(..., allow_nan=False).
"""
import json
import math

import numpy as np
import pytest

from app.api.json_safety import finite_or_none, sanitize_finite


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_finite_or_none_maps_non_finite_to_null(value):
    assert finite_or_none(value) is None


def test_finite_or_none_passthrough():
    assert finite_or_none(1.5) == 1.5
    assert finite_or_none(0.0) == 0.0
    assert finite_or_none(-2) == -2          # ints unchanged
    assert finite_or_none(None) is None      # non-floats unchanged
    assert finite_or_none("1.5") == "1.5"


def test_sanitize_finite_nested_structures():
    payload = {
        "pf": float("inf"),
        "sharpe": float("-inf"),
        "expectancy": float("nan"),
        "equity": [1.0, float("inf"), 2.5],
        "nested": {"max_dd": float("-inf"), "ok": 3},
    }
    clean = sanitize_finite(payload)
    json.dumps(clean, allow_nan=False)  # must not raise
    assert clean["pf"] is None
    assert clean["sharpe"] is None
    assert clean["expectancy"] is None
    assert clean["equity"] == [1.0, None, 2.5]
    assert clean["nested"]["max_dd"] is None
    assert clean["nested"]["ok"] == 3
    # original payload untouched
    assert math.isinf(payload["pf"])


def test_sanitize_finite_numpy_scalars_and_arrays():
    clean = sanitize_finite({
        "a": np.float64(float("inf")),
        "b": np.float32(1.5),
        "c": np.array([1.0, np.nan, np.inf]),
        "d": np.int64(7),
    })
    json.dumps(clean, allow_nan=False)
    assert clean["a"] is None
    assert clean["b"] == 1.5
    assert clean["c"] == [1.0, None, None]
    assert clean["d"] == 7
