"""Ticket 308's scoring, on made-up case runs; the real benchmark is a `benchmark` test."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from contract_breaker.evaluation.benchmark import (
    Case,
    CaseRun,
    Evaluation,
    Result,
    cases,
    evaluate,
    run_case,
    score,
    write_evaluation,
)
from contract_breaker.evaluation.manifest import load_manifest

DEFECTS = {d.id: d for d in load_manifest().defects}


def _found(defect: str, replays: int | None = 3, steps: int | None = None) -> Result:
    d = DEFECTS[defect]
    return Result(
        check=d.check or "none",
        operation=d.operation,
        replays_failed=replays,
        steps=d.shortest_steps if steps is None else steps,
    )


def _perfect(case: Case) -> CaseRun:
    """Finds every defect but the known misses; the baseline misses the own checks."""
    d = DEFECTS.get(case.defect or "")
    finds = d is not None and d.split != "known_miss"
    if d is not None and d.class_ == "own_check" and case.tool == "baseline":
        finds = False
    results = (_found(d.id),) if finds and d is not None else ()
    return CaseRun(case=case, results=results, requests=100, wall_s=1.0)


def _score(runs: list[CaseRun], wall_s: float = 60.0) -> Evaluation:
    return score(
        "development",
        runs,
        seeds=(0, 1, 2),
        workers=1,
        started_at=datetime.now(UTC),
        wall_s=wall_s,
        engine_version="4.35.0",
    )


def test_the_development_run_has_each_defect_and_the_control_for_both_tools() -> None:
    todo = cases("development")

    # 18 defects, 3 known misses and the clean service, 3 seeds, 2 tools.
    assert len(todo) == (18 + 3 + 1) * 3 * 2
    assert {c.defect for c in cases("holdout")} - {None} == {
        d.id for d in DEFECTS.values() if d.split == "holdout"
    }


def test_a_run_that_finds_everything_passes() -> None:
    evaluation = _score([_perfect(c) for c in cases("development")])

    assert evaluation.passed, [c for c in evaluation.criteria if not c.passed]
    assert evaluation.detection["contractbreaker"]["overall"] == 1.0
    assert evaluation.detection["baseline"]["own_check"] == 0.0
    misses = {s.miss for s in evaluation.cases if s.case.defect in DEFECTS and not s.detected}
    assert misses == {"not_detected"}  # the known misses, and the baseline's own checks
    (detection,) = evaluation.decisions
    assert detection.cases == 3 * detection.units  # a defect's three seeds are one unit
    assert detection.decision == "undecided"  # 18 of 18 is too few to settle a bar of 0.90


def test_each_criterion_fails_on_its_own_fault() -> None:
    runs = [_perfect(c) for c in cases("development")]

    def failing(changed: list[CaseRun], wall_s: float = 60.0) -> set[str]:
        return {c.name for c in _score(changed, wall_s).criteria if not c.passed}

    flaky = [
        r.model_copy(update={"results": (_found(r.case.defect, replays=2),)})
        if r.case.defect == "book_title_server_error" and r.case.tool == "contractbreaker"
        else r
        for r in runs
    ]
    assert failing(flaky) == {
        "every reported result reproduces on replay",
        "finds every defect the baseline finds, and the own-check defects",
    }
    assert next(
        s for s in _score(flaky).cases if s.case.defect == "book_title_server_error"
    ).miss == ("not_reproducible")
    noisy = [
        r.model_copy(update={"results": (_found("author_without_name"),)})
        if r.case.defect is None and r.case.tool == "contractbreaker"
        else r
        for r in runs
    ]
    assert failing(noisy) == {"no false positive on the clean service"}
    long = [
        r.model_copy(update={"results": (_found("book_served_after_delete", steps=9),)})
        if r.case.defect == "book_served_after_delete" and r.case.tool == "contractbreaker"
        else r
        for r in runs
    ]
    assert failing(long) == {"every reproduction at most one step longer than the shortest"}
    assert failing(runs, wall_s=300) == {"the run takes under 120 s"}
    broken = [
        r.model_copy(update={"results": (), "error": "Schemathesis reported 1 errors"})
        if r.case.defect is None and r.case.tool == "baseline"
        else r
        for r in runs
    ]
    assert failing(broken) == {"every case ran"}
    assert {s.miss for s in _score(broken).cases if s.error} == {"error"}


def test_a_result_that_needs_its_history_counts_and_is_shown_apart(tmp_path: Path) -> None:
    def with_history(failed: int) -> Evaluation:
        lost = _found("book_title_server_error", replays=0)
        changed = lost.model_copy(update={"replays_failed_with_history": failed})
        return _score(
            [
                r.model_copy(update={"results": (changed,)})
                if r.case.defect == "book_title_server_error" and r.case.tool == "contractbreaker"
                else r
                for r in (_perfect(c) for c in cases("development"))
            ]
        )

    counted = with_history(3)
    assert counted.passed
    assert counted.detection["contractbreaker"]["overall"] == 1.0
    assert counted.detection_alone["contractbreaker"]["overall"] == pytest.approx(51 / 54)
    assert counted.detection_alone["baseline"] == counted.detection["baseline"]
    needed = {s.case.defect for s in counted.cases if s.needed_history}
    assert needed == {"book_title_server_error"}
    details = {c.name: c.detail for c in counted.criteria}
    assert details["detection at least 0.90"] == (
        "1.00 of the development cases; 0.94 without those that need their history"
    )
    _, html_path = write_evaluation(counted, tmp_path / "e")
    assert html_path.read_text("utf-8").count("yes, with its history") == 3

    assert not with_history(2).passed  # intermittent: two of three is not reproduced


def _detects(defect: str, result: Result) -> bool:
    case = Case(tool="contractbreaker", defect=defect, seed=0)
    run = CaseRun(case=case, results=(result,), requests=10, wall_s=1.0)
    return next(s for s in _score([run]).cases).detected


def test_a_stateful_check_counts_when_the_defects_operation_led_to_it() -> None:
    # ensure_resource_availability fails on the request after the POST, the defect's operation.
    after = Result(
        check="ensure_resource_availability",
        operation="DELETE /authors/{author_id}",
        replays_failed=3,
        steps=2,
        chain=("POST /authors", "DELETE /authors/7"),
    )
    elsewhere = after.model_copy(update={"chain": ("PUT /authors/7", "DELETE /authors/7")})

    assert _detects("author_created_not_fetchable", after)
    assert not _detects("author_created_not_fetchable", elsewhere)


def test_use_after_free_counts_on_the_path_of_the_defects_delete() -> None:
    # Schemathesis keeps the DELETE out of the reproduction: only the GET of its path is there.
    found = Result(
        check="use_after_free",
        operation="GET /books/{book_id}",
        replays_failed=3,
        steps=2,
        chain=("POST /books", "GET /books/7"),
    )
    other = found.model_copy(update={"operation": "GET /authors/{author_id}"})

    assert _detects("book_served_after_delete", found)
    assert not _detects("book_served_after_delete", other)


def test_the_evaluation_is_written_once_and_offline(tmp_path: Path) -> None:
    evaluation = _score([_perfect(c) for c in cases("development")])

    json_path, html_path = write_evaluation(evaluation, tmp_path / "e")

    assert Evaluation.model_validate_json(json_path.read_text("utf-8")) == evaluation
    assert json.loads(json_path.read_text("utf-8"))["pass_bar_version"] == 1
    html = html_path.read_text("utf-8")
    assert "default-src 'none'" in html
    assert "<script" not in html
    assert "passes</span> pass bar v1" in html
    assert "Detection 1.00, 95% interval" in html
    with pytest.raises(FileExistsError):
        write_evaluation(evaluation, tmp_path / "e")


def test_a_published_evaluation_still_loads_without_decisions_or_its_commit() -> None:
    path = Path(__file__).parents[3] / "reports/contract/v0.1.0/development"
    published = (path / "contract_evaluation.json").read_text("utf-8")

    old = Evaluation.model_validate_json(published)
    assert (old.decisions, old.code_commit, old.detection_alone) == ((), None, {})


def test_cases_run_one_after_another_with_one_worker() -> None:
    seen: list[Case] = []

    def runner(case: Case) -> CaseRun:
        seen.append(case)
        return _perfect(case)

    evaluation = evaluate("holdout", seeds=(0,), workers=1, runner=runner, code_commit="f" * 40)

    assert evaluation.code_commit == "f" * 40
    assert len(seen) == (6 + 1) * 2
    assert evaluation.split == "holdout"
    assert all(c.name != "the run takes under 120 s" for c in evaluation.criteria)


@pytest.mark.benchmark
def test_one_real_case_scores_its_defect() -> None:
    run = run_case(Case(tool="contractbreaker", defect="book_title_server_error", seed=0))

    assert any(
        r.operation == "POST /books" and r.check == "not_a_server_error" and r.replays_failed == 3
        for r in run.results
    )
