"""Surprise calculation with strict no-look-ahead standardisation.

Standardised surprise for event i uses the expanding mean/std of surprises
from events STRICTLY BEFORE i (chronological). Never a rolling window that
includes the current or future events.

Consensus integrity: an observation is surprise-eligible only if BOTH actual
and forecast are present and the forecast came from a documented historical
consensus source (reviewed CSV or provider) - never from a government
agency's actual-only series.
"""

from typing import Dict, List, Optional


def raw_surprise(actual: Optional[float], forecast: Optional[float]) -> Optional[float]:
    if actual is None or forecast is None:
        return None
    return actual - forecast


def standardized_surprises(surprises: List[Optional[float]]) -> List[Optional[float]]:
    """Expanding, past-only z-scores. First event has no history -> None.

    Uses population std (ddof=0) with a floor of 1e-9; if history std is 0
    (identical prior surprises), the z-score is None (undefined) rather than
    inf.
    """
    out: List[Optional[float]] = []
    past = []
    for s in surprises:
        if len(past) < 2:
            out.append(None)
        else:
            mean = sum(past) / len(past)
            var = sum((x - mean) ** 2 for x in past) / len(past)
            std = var ** 0.5
            if std < 1e-9:
                out.append(None)
            else:
                out.append((s - mean) / std)
        if s is not None:
            past.append(s)
    return out


def surprise_eligible(actual, forecast, consensus_source: Optional[str]) -> (bool, str):
    if actual is None or forecast is None:
        return False, "missing_actual_or_forecast"
    if not consensus_source:
        return False, "consensus_source_undocumented"
    if "actual_only" in consensus_source:
        # Spec rule: never substitute an actuals-only series for consensus.
        return False, "consensus_source_is_actuals_not_consensus"
    return True, "ok"
