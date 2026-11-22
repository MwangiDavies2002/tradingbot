"""Unit tests for the P5-addendum depth extension (fetch paging).

Synthetic structured arrays only — no MT5, no data files, deterministic.
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ger40_asian_study import merge_rate_pages  # noqa: E402

_dtypes = np.dtype([("time", "<i8"), ("open", "<f8"), ("high", "<f8"),
                    ("low", "<f8"), ("close", "<f8"), ("tick_volume", "<i8"),
                    ("spread", "<i8"), ("real_volume", "<i8")])


def _page(t0, n, step=60):
    return np.array([(t0 + i * step, 1.0, 2.0, 0.5, 1.5, 10, 0, 0)
                     for i in range(n)], dtype=_dtypes)


def test_merge_returns_empty_for_no_pages():
    assert merge_rate_pages([]) is None


def test_merge_dedupes_and_sorts_overlapping_pages():
    p1 = _page(1000, 90)              # newer page: 1000..1000+89*60, step 60
    p2 = _page(1000 + 30 * 60, 90)    # older page: starts 30 bars into p1
    merged = merge_rate_pages([p1, p2])
    times = merged["time"]
    assert np.all(np.diff(times) > 0), "merged pages must be strictly ascending"
    expected = len(set(p1["time"]) | set(p2["time"]))
    assert len(merged) == expected, "overlapping bars counted once"
    # the union's last bar is the latest bar across both pages
    assert times[-1] == max(p1["time"][-1], p2["time"][-1])


def test_merge_orders_pages_given_out_of_order():
    p_new = _page(5000, 10)
    p_old = _page(1000, 10)
    m1 = merge_rate_pages([p_new, p_old])
    m2 = merge_rate_pages([p_old, p_new])
    assert np.array_equal(m1["time"], m2["time"])
    assert m1["time"][0] == 1000 and m1["time"][-1] == p_new["time"][-1]


def test_merge_exact_duplicate_pages():
    p = _page(0, 50)
    merged = merge_rate_pages([p, p, p])
    assert len(merged) == 50
