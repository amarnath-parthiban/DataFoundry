import pytest

from report_kit.decisions import decide


@pytest.mark.parametrize(
    ("right", "total", "bar", "low", "high", "decision"),
    [
        # Published counts, with the intervals the audit recomputed from them (finding F-05).
        (113, 142, 0.85, 0.72, 0.85, "undecided"),
        (98, 119, 0.85, 0.75, 0.88, "undecided"),
        (10, 15, 0.70, 0.42, 0.85, "undecided"),
        (5, 11, 0.60, 0.21, 0.72, "undecided"),
        (3, 9, 1.00, 0.12, 0.65, "missed"),
        (21, 21, 0.70, 0.85, 1.00, "met"),
        (142, 142, 0.80, 0.97, 1.00, "met"),
    ],
)
def test_a_rate_is_judged_with_its_wilson_interval(
    right: int, total: int, bar: float, low: float, high: float, decision: str
) -> None:
    judged = decide("rate", right / total, total, bar)

    assert (round(judged.low, 2), round(judged.high, 2)) == (low, high)
    assert judged.decision == decision


def test_a_rate_at_its_bar_is_met_only_once_the_interval_is_narrow() -> None:
    few = decide("rate", 0.8, 20, 0.8)
    assert few.decision == "undecided"
    assert few.units_to_decide is not None

    assert decide("rate", 0.8, few.units_to_decide, 0.8).decision == "met"
    assert decide("rate", 0.8, few.units_to_decide - 1, 0.8).decision == "undecided"


def test_the_interval_is_over_the_independent_units() -> None:
    judged = decide("AC@1", 1.0, 126, 0.7, units=21)

    assert (judged.cases, judged.units, round(judged.low, 3)) == (126, 21, 0.845)


def test_a_maximum_is_judged_from_the_other_side() -> None:
    assert decide("false positives", 0.0, 100, 0.10, at_most=True).decision == "met"
    assert decide("false positives", 0.0, 15, 0.10, at_most=True).decision == "undecided"
    assert decide("false positives", 0.5, 50, 0.10, at_most=True).decision == "missed"


def test_nothing_scored_decides_nothing() -> None:
    judged = decide("rate", 0.0, 0, 0.5)

    assert (judged.low, judged.high, judged.decision) == (0.0, 1.0, "undecided")
    assert judged.units_to_decide is None
