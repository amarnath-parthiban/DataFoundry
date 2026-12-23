"""How sure an evaluation is about a rate it holds against a pass bar.

A bar's own pass or miss is decided by the evaluation and is not changed here. This adds the 95%
Wilson interval of the rate and whether the cases can tell it from the bar.
"""

from bisect import bisect_left
from dataclasses import dataclass
from math import sqrt
from typing import Literal

__all__ = ["RateDecision", "decide", "wilson"]

Decision = Literal["met", "missed", "undecided"]
MARGIN = 0.05  # how far below the bar a met rate's interval may reach
MOST_UNITS = 100_000


@dataclass(frozen=True)
class RateDecision:
    """`cases` were scored, but only `units` of them are independent, such as one scenario run
    with several seeds; the interval is over the units."""

    name: str
    rate: float
    cases: int
    units: int
    bar: float
    at_most: bool
    low: float
    high: float
    decision: Decision
    # The units at which this same rate would be decided; None when already decided, when
    # nothing was scored, or when it takes more than MOST_UNITS.
    units_to_decide: int | None

    def __str__(self) -> str:
        more = f", {self.units_to_decide} needed to decide" if self.units_to_decide else ""
        return (
            f"{self.name} {self.rate:.2f}, 95% interval {self.low:.2f} to {self.high:.2f}"
            f" over {self.units}: {self.decision}{more}"
        )


def decide(
    name: str,
    rate: float,
    cases: int,
    bar: float,
    *,
    units: int | None = None,
    at_most: bool = False,
) -> RateDecision:
    """Judge `rate` against `bar`, a minimum or, with `at_most`, a maximum."""
    units = cases if units is None else units
    low, high = wilson(rate, units)
    # A maximum is a minimum on the opposite share.
    share, minimum = (1 - rate, 1 - bar) if at_most else (rate, bar)
    decision = _decision(share, units, minimum)
    enough = None
    if units and decision == "undecided":
        sizes = range(units, MOST_UNITS + 1)
        found = bisect_left(sizes, True, key=lambda n: _decision(share, n, minimum) != "undecided")
        enough = sizes[found] if found < len(sizes) else None
    return RateDecision(name, rate, cases, units, bar, at_most, low, high, decision, enough)


def _decision(share: float, units: int, minimum: float) -> Decision:
    low, high = wilson(share, units)
    if high < minimum:
        return "missed"
    if share >= minimum and low >= minimum - MARGIN:
        return "met"
    return "undecided"


def wilson(share: float, units: int, z: float = 1.96) -> tuple[float, float]:
    """The interval around a share of `units` cases, for a rate that is held against no bar."""
    if units == 0:
        return 0.0, 1.0
    scale = 1 + z * z / units
    center = (share + z * z / (2 * units)) / scale
    half = z / scale * sqrt(share * (1 - share) / units + z * z / (4 * units * units))
    return max(0.0, center - half), min(1.0, center + half)
