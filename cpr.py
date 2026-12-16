"""Central Pivot Range levels from the previous day's high, low and close."""
from dataclasses import dataclass


@dataclass(frozen=True)
class CPR:
    pivot: float
    bc: float  # bottom of the range
    tc: float  # top of the range


def compute_cpr(prev_high: float, prev_low: float, prev_close: float) -> CPR:
    pivot = (prev_high + prev_low + prev_close) / 3
    bc = (prev_high + prev_low) / 2
    tc = 2 * pivot - bc
    # The formula can put "tc" below "bc"; the range is the same either way.
    if tc < bc:
        tc, bc = bc, tc
    return CPR(pivot=pivot, bc=bc, tc=tc)
