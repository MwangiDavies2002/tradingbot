"""Frozen configuration for Experiment 005.

Every trading rule below was fixed BEFORE evaluating any test-period result.
Changing any value invalidates reproducibility and requires a new experiment
identifier (e.g. EXP005B).
"""

from dataclasses import dataclass, field, asdict
from typing import Dict, List

EXP_ID = "EXP005"
CODE_VERSION = "1.0.0"

# Broker-specific XAUUSD contract specification (verified against the app's
# DollarCalculator INSTRUMENT_SPECS: 1 lot = 100 oz, pip = 0.01, $1/pip/lot).
XAUUSD_SPEC = {
    "contract_size": 100,
    "pip_size": 0.01,
    "pip_value": 1.0,
    "min_lot": 0.01,
}

# Trading cost assumptions (per round trip, applied to every simulation).
COSTS = {
    "spread_pips": 2.0,          # 2 pips = 0.02 price units on XAUUSD
    "commission_per_lot": 5.0,   # $5 per 1.0 lot, round turn
    "slippage_pips": 0.5,        # 0.5 pip adverse execution
}

# Reaction horizons (minutes after the scheduled release).
HORIZONS_MIN = [5, 15, 30, 60, 240, 1440]

# Risk/reward variants. Stop distance is frozen as max(1x ATR(20h), $2.00);
# take-profit = stop_distance * R.
R_MULTIPLES = [1, 2, 3]

# Entry variants (both frozen before evaluation):
#   "at_release"  - market order at the first post-release tick/M1 open.
#   "confirm_15m" - enter only if silver AND (2y yield proxy) moved in the
#                   hypothesis direction within 15 minutes of release; entry
#                   at that minute's close. No trade if no confirmation.
ENTRY_VARIANTS = ["at_release", "confirm_15m"]

# Fixed position size for the base simulation (dollar scenarios scale it).
BASE_LOTS = 0.1

# Time stop: exit at market 24 hours after entry if neither SL nor TP hit.
TIME_STOP_MIN = 1440

# Chronological splits on the intersection of event data and candle coverage.
# Development: 2021-11-23 .. 2023-06-30, Validation: .. 2024-03-31,
# Out-of-sample test: .. 2024-12-31. Fixed before evaluation.
SPLITS = {
    "development": ("2021-11-23", "2023-06-30"),
    "validation": ("2023-07-01", "2024-03-31"),
    "test": ("2024-04-01", "2024-12-31"),
}

# Hypothesis direction mapping, frozen from the standard macro transmission
# hypothesis (NOT from observed outcomes):
#   Hotter-than-expected inflation  -> higher yields / stronger USD -> short gold.
#   Cooler-than-expected inflation  -> long gold.
#   Hawkish FOMC decision (hike)    -> short gold. Dovish (cut) -> long gold.
#   Stronger-than-expected labour data -> short gold (when data exists).
DIRECTION_RULES = {
    "CPI": lambda surprise: "short" if surprise > 0 else ("long" if surprise < 0 else None),
    "FOMC": lambda decision: {"HIKE": "short", "CUT": "long", "HOLD": None}.get(decision),
    "NFP": lambda surprise: "short" if surprise > 0 else ("long" if surprise < 0 else None),
}

DATA_DIR = "data/exp005"


def as_dict() -> Dict:
    return {
        "exp_id": EXP_ID,
        "code_version": CODE_VERSION,
        "xauusd_spec": XAUUSD_SPEC,
        "costs": COSTS,
        "horizons_min": HORIZONS_MIN,
        "r_multiples": R_MULTIPLES,
        "entry_variants": ENTRY_VARIANTS,
        "base_lots": BASE_LOTS,
        "time_stop_min": TIME_STOP_MIN,
        "splits": SPLITS,
        "direction_rules": {k: "frozen-lambda (see config.py source)" for k in DIRECTION_RULES},
    }
