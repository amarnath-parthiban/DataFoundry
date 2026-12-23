"""Detectors, ranking and the `investigate` use case (tickets 205, 209 and 210)."""

import logging
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from pipeline_autopsy import api
from pipeline_autopsy.anomaly_detection.detectors import source_datasets
from pipeline_autopsy.evaluation.harness import BASELINES
from pipeline_autopsy.evaluation.simulator import Injection, load_scenarios, run_pipeline
from pipeline_autopsy.ingestion.openlineage import dump_event
from pipeline_autopsy.root_cause.ranking import above, rank

ALEMBIC_INI = Path(__file__).parents[3] / "alembic.ini"
SCENARIOS = load_scenarios().scenarios
CONFIG = api.InvestigationConfig()


def _run(
    chinook: api.Chinook, *, day: int, seed: int = 0, injection: Injection | None = None
) -> api.WorkflowRun:
    return api.reconstruct(tuple(run_pipeline(chinook, day=day, seed=seed, injection=injection)))


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda scenario: scenario.id)
def test_the_injected_node_ranks_first_with_its_failure_class(
    scenario: api.Scenario, chinook: api.Chinook, healthy: list[api.WorkflowRun]
) -> None:
    injection = Injection(scenario.failure_class, scenario.node, 0.75, seed=0)
    failing = _run(chinook, day=8, injection=injection)

    top = above(rank(failing, healthy, CONFIG), CONFIG)[0]

    assert (top.node, top.failure_class) == (scenario.node, scenario.failure_class)
    assert set(top.evidence.event_ids) <= set(failing.event_times)


@pytest.mark.parametrize("magnitude", [0.25, 0.75])
def test_a_late_start_is_blamed_though_its_symptom_shows_first(
    chinook: api.Chinook, healthy: list[api.WorkflowRun], magnitude: float
) -> None:
    late = api.load_scenarios().get("late-start-invoices").inject(magnitude, seed=0)
    failing = _run(chinook, day=8, injection=late)

    suspects = rank(failing, healthy, CONFIG)
    top = above(suspects, CONFIG)[0]

    assert (top.node, top.failure_class) == ("job:ingest_invoices", "late_input")
    start = top.evidence.observations[0]
    assert start.metric == "startOffsetSeconds"
    assert start.began_at is not None
    assert start.began_at < start.observed_at
    join = next(s for s in suspects if s.node == "job:join_sales")  # explained: under 0.3
    assert min(o.observed_at for o in join.evidence.observations) < start.observed_at
    assert join.evidence.explained_by == ("job:ingest_invoices",)
    earliest = BASELINES["earliest_anomaly"](failing, suspects, CONFIG, 0)
    assert earliest[0] != "job:ingest_invoices"  # by eventTime, the symptom comes first


@pytest.mark.parametrize("day", [8, 9, 10])
def test_a_healthy_run_has_no_suspect_above_the_threshold(
    day: int, chinook: api.Chinook, healthy: list[api.WorkflowRun]
) -> None:
    assert above(rank(_run(chinook, day=day), healthy, CONFIG), CONFIG) == []


def test_fewer_than_five_healthy_runs_is_refused(
    chinook: api.Chinook, healthy: list[api.WorkflowRun]
) -> None:
    with pytest.raises(api.InvestigationError, match="at least 5 healthy runs"):
        rank(_run(chinook, day=8), healthy[:4], CONFIG)


@settings(
    max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(scenario=st.sampled_from(SCENARIOS), magnitude=st.floats(0.05, 1.0))
def test_every_node_is_ranked_once_with_evidence_from_the_run(
    scenario: api.Scenario,
    magnitude: float,
    chinook: api.Chinook,
    healthy: list[api.WorkflowRun],
) -> None:
    failing = _run(
        chinook,
        day=8,
        injection=Injection(scenario.failure_class, scenario.node, magnitude, seed=0),
    )

    suspects = rank(failing, healthy, CONFIG)

    jobs = {job.node for job in failing.job_runs}
    assert {suspect.node for suspect in suspects} == jobs | set(source_datasets(failing))
    assert len(suspects) == len({suspect.node for suspect in suspects})
    assert [suspect.rank for suspect in suspects] == list(range(1, len(suspects) + 1))
    assert [s.score for s in suspects] == sorted((s.score for s in suspects), reverse=True)
    for suspect in suspects:
        assert set(suspect.evidence.event_ids) <= set(failing.event_times)
        assert set(suspect.evidence.explained_by) <= failing.ancestors(suspect.node)
        discount = CONFIG.discount if suspect.evidence.explained_by else 1.0
        assert suspect.score == pytest.approx(suspect.raw_score * discount)
        for observation in suspect.evidence.observations:
            assert set(observation.event_ids) <= set(failing.event_times)


def _ingest_history(
    store: api.Store, chinook: api.Chinook, tmp_path: Path, *, seed: int, failing: Injection
) -> tuple[list[api.StoredWorkflowRun], api.StoredWorkflowRun]:
    def ingest(name: str, events: list[api.RunEvent]) -> api.StoredWorkflowRun:
        path = tmp_path / name
        path.write_text("".join(dump_event(event) + "\n" for event in events), encoding="utf-8")
        return api.ingest(store, path, trace_id="a" * 32)

    healthy = [
        ingest(f"healthy-{day}.jsonl", run_pipeline(chinook, day=day, seed=seed))
        for day in range(1, 8)
    ]
    return healthy, ingest(
        "failing.jsonl", run_pipeline(chinook, day=8, seed=seed, injection=failing)
    )


def _investigates(store: api.Store, chinook: api.Chinook, tmp_path: Path, *, seed: int) -> None:
    killed = Injection("job_error", "job:ingest_tracks", 0.25, seed=seed)
    healthy, failing = _ingest_history(store, chinook, tmp_path, seed=seed, failing=killed)

    found = api.investigate(store, failing.id, trace_id="b" * 32, code_commit="f" * 40)

    assert found.code_commit == "f" * 40
    assert found.healthy_run_ids == tuple(run.id for run in healthy)
    assert (found.counted()[0].node, found.counted()[0].failure_class) == (
        "job:ingest_tracks",
        "job_error",
    )
    assert (found.algorithm_version, found.config) == ("2", CONFIG)
    assert found.blind == ()  # the simulator emits every facet a detector reads
    assert api.get_investigation(store, found.id) == found
    with pytest.raises(LookupError):
        api.get_investigation(store, failing.id)

    assert found in api.list_investigations(store)  # a shared database may hold others
    again = api.investigate(store, failing.id, trace_id="c" * 32)
    listed = api.list_investigations(store)
    assert {found.id, again.id} <= {i.id for i in listed}
    created = [i.created_at for i in listed]
    assert created == sorted(created, reverse=True)  # newest first


def test_an_investigation_is_stored_and_read_back(chinook: api.Chinook, tmp_path: Path) -> None:
    _investigates(api.in_memory(), chinook, tmp_path, seed=0)


def test_investigate_logs_ids_and_counts_and_refuses_a_short_history(
    chinook: api.Chinook, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = api.in_memory()
    killed = Injection("job_error", "job:ingest_tracks", 0.25, seed=0)
    healthy, failing = _ingest_history(store, chinook, tmp_path, seed=0, failing=killed)
    caplog.set_level(logging.INFO)

    found = api.investigate(store, failing.id, trace_id="b" * 32)
    with pytest.raises(api.InvestigationError, match="found 4"):
        api.investigate(store, healthy[4].id, trace_id="c" * 32)
    with pytest.raises(LookupError):
        api.investigate(store, found.id, trace_id="d" * 32)

    events = [getattr(record, "event", None) for record in caplog.records]
    assert events == [
        "investigation.started",
        "investigation.completed",
        "investigation.started",
        "investigation.failed",
    ]
    completed = caplog.records[1].__dict__
    assert (completed["investigation_id"], completed["healthy_runs"]) == (str(found.id), 7)
    assert "connection reset" not in caplog.text  # the failed Job's errorMessage


@pytest.mark.postgres
def test_postgres_stores_investigations_it_cannot_change(
    postgres_url: str, chinook: api.Chinook, tmp_path: Path
) -> None:
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    # Seed 1: the session's database may hold seed 0's runs from other tests.
    _investigates(api.connect(postgres_url), chinook, tmp_path, seed=1)

    engine = create_engine(postgres_url)
    try:
        for statement in ("UPDATE investigation SET id = id", "DELETE FROM investigation"):
            with engine.begin() as connection, pytest.raises(DBAPIError, match="append-only"):
                connection.execute(text(statement))
    finally:
        engine.dispose()
