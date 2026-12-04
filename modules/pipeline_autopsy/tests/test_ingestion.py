"""OpenLineage parsing, the JSONL EventSource and WorkflowRun reconstruction (ticket 204)."""

import json
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from pipeline_autopsy import api
from pipeline_autopsy.evaluation.simulator import Injection, run_pipeline
from pipeline_autopsy.ingestion.openlineage import dump_event
from pipeline_autopsy.ingestion.source import batch


def _write(path: Path, lines: list[str]) -> Path:
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    return path


def _healthy_lines(chinook: api.Chinook) -> list[str]:
    return [dump_event(event) for event in run_pipeline(chinook, day=1, seed=0)]


def test_a_healthy_run_makes_one_workflow_run_with_a_fan_in(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    batch, run = api.read_workflow_run(_write(tmp_path / "run.jsonl", _healthy_lines(chinook)))

    assert batch.duplicates == 0
    assert run.state == "COMPLETE"
    assert run.namespace == "datafoundry.autopsy.chinook"
    assert {job.name for job in run.job_runs} == {
        "ingest_customers",
        "ingest_tracks",
        "ingest_invoices",
        "ingest_invoice_lines",
        "join_sales",
        "build_revenue_report",
    }
    into_join = {edge.upstream for edge in run.edges if edge.downstream == "job:join_sales"}
    assert len(into_join) == 3
    order = run.order()
    assert order.index("job:ingest_invoices") < order.index("job:join_sales")
    assert order[-1] == "dataset:duckdb://autopsy/reporting.revenue_by_country"
    assert all(job.state == "COMPLETE" and job.started_at for job in run.job_runs)


def test_events_are_ordered_by_event_time_and_exact_duplicates_dropped(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    lines = _healthy_lines(chinook)
    shuffled = [*reversed(lines), lines[3], lines[3]]

    batch, run = api.read_workflow_run(_write(tmp_path / "run.jsonl", shuffled))

    assert batch.duplicates == 2
    assert len(batch.events) == len(lines)
    times = [event.eventTime for event in batch.events]
    assert times == sorted(times)
    assert run.state == "COMPLETE"


def test_one_invalid_event_rejects_the_whole_file_without_quoting_it(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    lines = _healthy_lines(chinook)
    broken = json.loads(lines[2])
    broken["eventTime"] = "secret-value-not-a-time"
    lines[2] = json.dumps(broken)

    with pytest.raises(api.EventParseError, match="Line 3") as error:
        api.JsonlEventSource(_write(tmp_path / "run.jsonl", lines)).read()
    assert "secret-value" not in str(error.value)


def test_a_job_run_without_a_terminal_event_is_kept_as_unfinished(
    chinook: api.Chinook,
) -> None:
    killed = Injection("job_error", "job:join_sales", 0.75, seed=0)
    events = run_pipeline(chinook, day=8, seed=0, injection=killed)

    run = api.reconstruct(tuple(events))

    states = {job.name: job.state for job in run.job_runs}
    assert states["join_sales"] == "unfinished"
    assert "build_revenue_report" not in states
    assert run.state == "FAIL"


def test_events_of_two_workflow_runs_are_refused(chinook: api.Chinook) -> None:
    first = run_pipeline(chinook, day=1, seed=0)
    second = run_pipeline(chinook, day=2, seed=0)

    with pytest.raises(api.ReconstructionError, match="2 parent runs"):
        api.reconstruct((*first, *second))


# A START and a terminal event per Job and for the WorkflowRun. The fixture is never mutated.
_EVENT_COUNT = 14


@settings(
    max_examples=50, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(st.permutations(range(_EVENT_COUNT)), st.lists(st.integers(0, _EVENT_COUNT - 1)))
def test_any_order_with_any_duplicates_reads_the_same(
    chinook: api.Chinook, order: list[int], repeated: list[int]
) -> None:
    events = run_pipeline(chinook, day=1, seed=0)
    assert len(events) == _EVENT_COUNT
    received = [events[i] for i in order] + [events[i] for i in repeated]

    read = batch(received, sha256="")

    assert read.duplicates == len(repeated)
    assert [event.event_id for event in read.events] == [
        event.event_id for event in batch(events, sha256="").events
    ]
