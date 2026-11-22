"""Unit tests for the GER40 asian-study second-pass audit (P1 strict retest).

Synthetic candles only — no MT5, no data files, deterministic.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ger40_asian_audit import strict_walk_inner  # noqa: E402

HORIZON = 17 * 60 + 30


def walk(o, h, l, c, brk_i, hi, lo, direction=1, atr=4.0, disp_atr=0.5,
         tol_atr=0.25, cont_target_atr=1.0):
    n = len(c)
    mod = np.arange(540, 540 + n, dtype=int)          # minutes-of-day, rising
    bt = np.array([pd.Timestamp("2026-09-07 09:00", tz="Europe/Berlin")
                   + pd.Timedelta(minutes=i) for i in range(n)], dtype=object)
    boundary = hi + 0.02 if direction == 1 else lo - 0.02   # 2-tick buffer
    return strict_walk_inner(mod, bt, np.array(h, float), np.array(l, float),
                             np.array(c, float), brk_i, boundary, direction,
                             hi, lo, atr, disp_atr, tol_atr, cont_target_atr,
                             HORIZON)


def test_marginal_breakout_immediate_touch_is_not_a_strict_retest():
    # breakout close barely beyond the boundary; next candle dips into the
    # tolerance zone with no prior displacement, then runs to target -> C
    o = [100.0, 100.4, 100.9, 102.0]
    h = [100.2, 100.5, 101.0, 104.5]
    l = [99.8, 99.8, 100.3, 101.9]
    c = [100.4, 100.9, 102.0, 104.5]   # hi=99.9 -> boundary 100.0... use hi=99.98
    res = walk(o, h, l, c, brk_i=0, hi=99.98, lo=95.0)
    assert res["outcome"] == "C_no_retest_continuation"
    assert res["retest_confirmed"] is False


def test_displacement_then_return_closes_on_side_then_target_is_strict_A():
    # displacement beyond boundary at candle 1, return+side-close at candle 2,
    # continuation target at candle 3 -> strict A at every threshold <= 0.75
    o = [100.0, 102.0, 100.9, 101.5]
    h = [100.5, 103.0, 100.9, 104.6]
    l = [99.8, 100.9, 100.5, 101.4]
    c = [100.4, 102.9, 100.8, 104.6]
    for d in (0.25, 0.5, 0.75):
        res = walk(o, h, l, c, brk_i=0, hi=99.98, lo=95.0, disp_atr=d)
        assert res["outcome"] == "A_retest_continuation", d
        assert res["displacement_confirmed"] and res["retest_confirmed"]
        assert res["displacement_j"] < res["retest_j"]


def test_displacement_grid_is_binding_above_achieved_excursion():
    # same path but the pre-return excursion only reaches 0.75 ATR:
    # d=0.75 still qualifies, d=0.9 does not
    o = [100.0, 102.0, 100.9, 101.5]
    h = [100.5, 103.0, 100.9, 104.6]
    l = [99.8, 100.9, 100.5, 101.4]
    c = [100.4, 102.9, 100.8, 104.6]
    assert walk(o, h, l, c, brk_i=0, hi=99.98, lo=95.0,
                disp_atr=0.75)["outcome"] == "A_retest_continuation"
    assert walk(o, h, l, c, brk_i=0, hi=99.98, lo=95.0,
                disp_atr=0.9)["outcome"] == "C_no_retest_continuation"


def test_retest_candle_must_be_strictly_after_displacement():
    # displacement and zone-touch on the SAME candle (wide-range bar) must NOT
    # qualify (same-bar ambiguity); a later touch does
    o = [100.0, 101.5, 100.9, 101.5]
    h = [100.5, 103.0, 100.9, 104.6]
    l = [99.8, 100.5, 100.9, 101.4]     # candle 1: disp(low exc? touch via low 100.5)
    c = [100.4, 102.9, 100.9, 104.6]
    res = walk(o, h, l, c, brk_i=0, hi=99.98, lo=95.0, disp_atr=0.5)
    assert res["retest_j"] is not None and res["retest_j"] > res["displacement_j"]
    assert res["retest_j"] == 2


def test_zone_touch_closing_inside_core_is_a_failure_not_a_retest():
    # breakout long, then a candle closes back inside the range core -> failure;
    # with the opposite boundary reached -> B_reversal
    o = [100.0, 100.2, 99.4]
    h = [100.5, 100.6, 99.6]
    l = [99.8, 99.4, 95.0]
    c = [100.4, 99.5, 95.0]             # hi=99.98, lo=95.0
    res = walk(o, h, l, c, brk_i=0, hi=99.98, lo=95.0, disp_atr=0.5)
    assert res["failed_j"] == 1
    assert res["outcome"] == "B_reversal"


def test_short_side_symmetry():
    # mirrored short case: displacement 0.5 ATR down, return, side close, target
    o = [100.0, 98.0, 99.1, 98.5]
    h = [99.5, 99.1, 99.5, 95.4]
    l = [99.8, 97.0, 99.1, 95.4]
    c = [99.6, 97.1, 99.2, 95.4]        # lo=100.02 -> boundary 100.0
    res = walk(o, h, l, c, brk_i=0, hi=100.0, lo=100.02, direction=-1, disp_atr=0.5)
    assert res["outcome"] == "A_retest_continuation"
    assert res["displacement_j"] < res["retest_j"]


def test_deterministic_repeat():
    o = [100.0, 102.0, 100.9, 101.5]
    h = [100.5, 103.0, 100.9, 104.6]
    l = [99.8, 100.9, 100.5, 101.4]
    c = [100.4, 102.9, 100.8, 104.6]
    a = walk(o, h, l, c, brk_i=0, hi=99.98, lo=95.0)
    b = walk(o, h, l, c, brk_i=0, hi=99.98, lo=95.0)
    assert a == b


@pytest.mark.parametrize("n_candles", [1])
def test_walk_handles_horizon_truncation(n_candles):
    o = [100.0]; h = [100.5]; l = [99.8]; c = [100.4]
    res = walk(o, h, l, c, brk_i=0, hi=99.98, lo=95.0)
    assert res["outcome"] == "D_inconclusive"
