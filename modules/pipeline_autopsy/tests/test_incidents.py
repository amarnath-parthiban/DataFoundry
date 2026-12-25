"""Incidents: a Workflow's failures grouped by their top Suspect (ticket 215, option A)."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from pipeline_autopsy import api
from pipeline_autopsy.evaluation.simulator import Injection, run_pipeline
from pipeline_autopsy.infrastructure import repositories
from pipeline_autopsy.ingestion.openlineage import dump_event
from pipeline_autopsy.root_cause.incidents import Failure, group

ALEMBIC_INI = Path(__file__).parents[3] / "alembic.ini"
NAMESPACE = "datafoundry.autopsy.chinook"
REPORT, TRACKS = "job:build_revenue_report", "job:ingest_tracks"


def _member(position: int) -> api.IncidentMember:
    return api.IncidentMember(
        investigation_id=uuid.uuid4(),
        workflow_run_id=uuid.uuid4(),
        started_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=position),
        position=position,
    )


def test_a_streak_joins_within_the_window_and_breaks_past_it() -> None:
    join, tracks = "job:join_sales", "job:ingest_tracks"
    members = {position: _member(position) for position in (7, 9, 12, 13, 8)}
    failures: list[Failure] = [
        (members[12], join, "job_error"),  # 3 runs after 9: a new Incident
        (members[7], join, "job_error"),
        (members[9], join, "job_error"),  # 2 runs after 7: joins it
        (members[13], join, "job_error"),  # joins 12
        (members[8], tracks, "null_shift"),  # another top Suspect: its own Incident
    ]

    found = group(NAMESPACE, "daily", failures)

    assert [(i.node, [m.position for m in i.members]) for i in found] == [
        ("job:join_sales", [7, 9]),
        ("job:ingest_tracks", [8]),
        ("job:join_sales", [12, 13]),
    ]
    assert {incident.window_runs for incident in found} == {3}
    assert [len(i.members) for i in group(NAMESPACE, "daily", failures, window_runs=1)] == [
        1,
        1,
        1,
        1,
        1,
    ]
    with pytest.raises(ValueError, match="at least 1"):
        group(NAMESPACE, "daily", failures, window_runs=0)


def _days(
    store: api.Store, chinook: api.Chinook, tmp_path: Path, *, seed: int, offset: int = 0
) -> tuple[dict[int, uuid.UUID], dict[int, uuid.UUID]]:
    """16 daily runs; days 8, 9, 11 and 15 fail at the report, day 16 at the tracks' ingest.
    Each failure is investigated, day 8 twice. Returns the runs and the latest Investigations."""
    failing = {8: REPORT, 9: REPORT, 11: REPORT, 15: REPORT, 16: TRACKS}
    runs, investigated = {}, {}
    for day in range(1, 17):
        injection = (
            Injection("job_error", failing[day], 0.25, seed=seed) if day in failing else None
        )
        path = tmp_path / f"day-{day:02d}.jsonl"
        events = run_pipeline(chinook, day=offset + day, seed=seed, injection=injection)
        path.write_text("".join(dump_event(event) + "\n" for event in events), encoding="utf-8")
        runs[day] = api.ingest(store, path, trace_id="a" * 32).id
        if day in failing:
            investigated[day] = api.investigate(store, runs[day], trace_id="a" * 32).id
    investigated[8] = api.investigate(store, runs[8], trace_id="b" * 32).id
    return runs, investigated


def test_incidents_are_computed_from_stored_investigations(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    store = api.in_memory()
    _, investigated = _days(store, chinook, tmp_path, seed=0)

    found = api.incidents(store, NAMESPACE)

    assert [(i.node, i.failure_class, [m.investigation_id for m in i.members]) for i in found] == [
        (REPORT, "job_error", [investigated[8], investigated[9], investigated[11]]),
        (REPORT, "job_error", [investigated[15]]),
        (TRACKS, "job_error", [investigated[16]]),
    ]
    assert [m.position for m in found[0].members] == [7, 8, 10]
    assert [i.members[0].position for i in api.incidents(store, NAMESPACE, window_runs=2)] == [
        7,
        10,
        14,
        15,
    ]
    with pytest.raises(LookupError, match="No WorkflowRun"):
        api.incidents(store, "elsewhere")


@pytest.mark.postgres
def test_postgres_finds_a_workflows_runs_and_their_investigations(
    postgres_url: str, chinook: api.Chinook, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The session's database holds other tests' runs of the same Workflow, so this checks
    the two queries Incidents read, on its own seed and days after every other test's runs,
    so its runs never join their healthy history."""
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    store = api.connect(postgres_url)
    monkeypatch.setattr(repositories, "_IDS_PER_QUERY", 4)  # several queries for 16 ids
    runs, investigated = _days(store, chinook, tmp_path, seed=7, offset=100)

    ordered = [run.id for run in store.workflow_runs.runs(NAMESPACE) if run.id in runs.values()]
    found = store.investigations.for_workflow_runs(list(runs.values()))

    assert ordered == [runs[day] for day in range(1, 17)]
    assert len(found) == 6  # five failures, day 8 twice
    assert set(investigated.values()) <= {f.id for f in found}
    assert store.investigations.for_workflow_runs([]) == ()
