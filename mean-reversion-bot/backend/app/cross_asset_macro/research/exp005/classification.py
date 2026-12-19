"""Event classification for Experiment 005.

Maps raw event names to a canonical (event_family, component) pair and
provides the documented, reproducible FOMC tone methodology.

Tone classification rule (frozen): a decision is HAWKISH when the target
range is raised, DOVISH when lowered, NEUTRAL when unchanged. Statement and
press-conference text are NOT available in this dataset, so their tone is
recorded as UNKNOWN with an explicit reason. Tone is never inferred from
subsequent gold movements.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class EventClass:
    family: str          # "CPI" | "FOMC" | "NFP" | "OTHER"
    component: str       # e.g. "CPI_HEADLINE_YOY", "FOMC_DECISION", ...


CPI_PATTERNS = ("cpi", "consumer price index", "inflation rate")
CORE_CPI_PATTERNS = ("core cpi", "core consumer price")
NFP_PATTERNS = ("nonfarm", "non-farm", "payrolls", "employment change")
UNEMP_PATTERNS = ("unemployment rate",)
AHE_PATTERNS = ("average hourly earnings", "earnings")
FOMC_PATTERNS = ("fomc", "federal funds rate", "fed interest rate", "fed rate")


def classify_event(name: str) -> EventClass:
    n = (name or "").strip().lower()
    if any(p in n for p in FOMC_PATTERNS):
        if "press" in n or "conference" in n:
            return EventClass("FOMC", "FOMC_PRESS_CONFERENCE")
        if "statement" in n:
            return EventClass("FOMC", "FOMC_STATEMENT")
        return EventClass("FOMC", "FOMC_DECISION")
    if any(p in n for p in UNEMP_PATTERNS):
        return EventClass("NFP", "NFP_UNEMPLOYMENT_RATE")
    if any(p in n for p in AHE_PATTERNS):
        return EventClass("NFP", "NFP_AVG_HOURLY_EARNINGS")
    if any(p in n for p in CORE_CPI_PATTERNS):
        return EventClass("CPI", "CPI_CORE_YOY")
    if any(p in n for p in CPI_PATTERNS):
        return EventClass("CPI", "CPI_HEADLINE_YOY")
    if any(p in n for p in NFP_PATTERNS):
        return EventClass("NFP", "NFP_PAYROLLS")
    return EventClass("OTHER", "UNCLASSIFIED")


def fomc_tone(decision: str, change_bps: float) -> str:
    """Documented tone rule. decisions: HIKE / CUT / HOLD."""
    d = (decision or "").upper()
    if d == "HIKE" or (change_bps or 0) > 0:
        return "HAWKISH"
    if d == "CUT" or (change_bps or 0) < 0:
        return "DOVISH"
    if d == "HOLD":
        return "NEUTRAL"
    return "UNKNOWN"
