"""The second simulated pipeline, `chinook_marts`, and retried Jobs (roadmap item S4.3)."""

from collections import Counter
from datetime import timedelta

import pytest

from pipeline_autopsy import api
from pipeline_autopsy.evaluation.harness import evaluate
from pipeline_autopsy.evaluation.simulator import MARTS_JOB, Injection, run_pipeline
from pipeline_autopsy.ingestion.openlineage import RunEvent

MANIFEST = api.load_scenarios(MARTS_JOB)


def _events(
    chinook: api.Chinook, day: int = 8, injection: Injection | None = None
) -> tuple[RunEvent, ...]:
    return tuple(run_pipeline(chinook, day=day, seed=0, injection=injection, workflow=MARTS_JOB))


def _jobs(run: api.WorkflowRun) -> dict[str, api.JobRun]:
    return {job.name: job for job in run.job_runs}


def test_its_scenarios_are_its_own() -> None:
    assert (MANIFEST.version, MANIFEST.workflow, len(MANIFEST.scenarios)) == (1, MARTS_JOB, 21)
    assert Counter(s.mode for s in MANIFEST.scenarios) == {
        None: 15,
        "late_start": 4,
        "partial_retry": 2,
    }
    assert len({s.failure_class for s in MANIFEST.scenarios}) == 6
    assert api.load_scenarios().workflow == "chinook_daily"
    with pytest.raises(LookupError, match="chinook_daily, chinook_marts"):
        api.load_scenarios("no_such_pipeline")


def test_it_fans_out_from_a_shared_dimension(chinook: api.Chinook) -> None:
    run = api.reconstruct(_events(chinook))

    assert (run.job_name, run.state, len(run.job_runs)) == (MARTS_JOB, "COMPLETE", 9)
    readers = [e.downstream for e in run.edges if e.upstream.endswith("warehouse.dim_tracks")]
    assert readers == [
        "job:build_catalog_summary",
        "job:build_composer_sales",
        "job:build_genre_sales",
    ]


def test_a_job_retried_after_a_failure_is_one_job_run(chinook: api.Chinook) -> None:
    scenario = MANIFEST.get("partial-retry-fact-sales")
    events = _events(chinook, injection=scenario.inject(0.75, seed=0))
    attempts = [e for e in events if e.job.name == "build_fact_sales"]
    fact = _jobs(api.reconstruct(events))["build_fact_sales"]

    assert [str(e.eventType) for e in attempts] == ["START", "FAIL", "START", "COMPLETE"]
    assert (fact.state, fact.failed_attempts) == ("COMPLETE", 1)
    assert fact.run_id == attempts[-1].run.runId
    assert fact.event_ids == tuple(e.event_id for e in attempts[2:])


def test_a_job_that_fails_every_attempt_has_failed(chinook: api.Chinook) -> None:
    injection = MANIFEST.get("job-error-dim-tracks").inject(0.25, seed=0)
    dim = _jobs(api.reconstruct(_events(chinook, injection=injection)))["build_dim_tracks"]

    assert (dim.state, dim.failed_attempts) == ("FAIL", 1)


def test_runs_of_one_job_that_are_not_retries_are_refused(chinook: api.Chinook) -> None:
    injection = MANIFEST.get("partial-retry-fact-sales").inject(0.75, seed=0)
    events = _events(chinook, injection=injection)
    failed = next(e for e in events if e.job.name == "build_fact_sales" and e.eventType == "FAIL")

    completed = tuple(
        e.model_copy(update={"eventType": "COMPLETE"}) if e is failed else e for e in events
    )
    overlapping = tuple(
        e.model_copy(update={"eventTime": e.eventTime + timedelta(hours=1)}) if e is failed else e
        for e in events
    )
    unfinished = tuple(e for e in events if e is not failed)
    for changed in (completed, overlapping, unfinished):
        with pytest.raises(api.ReconstructionError, match="more than once"):
            api.reconstruct(changed)


def test_a_late_dimension_shows_its_symptom_in_the_marts_first(chinook: api.Chinook) -> None:
    injection = MANIFEST.get("late-start-dim-tracks").inject(0.75, seed=0)
    jobs = _jobs(api.reconstruct(_events(chinook, injection=injection)))

    mart, dim = jobs["build_genre_sales"], jobs["build_dim_tracks"]
    assert mart.ended_at is not None
    assert dim.started_at is not None
    assert mart.ended_at < dim.started_at
    assert mart.outputs[0].io_facets["outputStatistics"]["rowCount"] == 0


def test_it_is_scored_apart_and_a_slight_fault_can_be_missed(chinook: api.Chinook) -> None:
    keep = {"row-drop-fact-sales", "late-start-dim-tracks"}
    small = MANIFEST.model_copy(
        update={"scenarios": tuple(s for s in MANIFEST.scenarios if s.id in keep)}
    )
    report = evaluate(chinook, small, trace_id="a" * 32, seeds=(0,))

    assert report.workflow == MARTS_JOB
    assert {c.position for c in report.cases if c.magnitude_name == "severe"} == {1}
    missed = {(c.scenario, c.miss) for c in report.cases if c.magnitude_name == "slight"}
    assert missed == {
        ("row-drop-fact-sales", "not_detected"),
        ("late-start-dim-tracks", "symptom"),
    }
