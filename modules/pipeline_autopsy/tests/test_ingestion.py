"""OpenLineage parsing, the JSONL EventSource and WorkflowRun reconstruction (ticket 204)."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from pipeline_autopsy import api
from pipeline_autopsy.anomaly_detection.detectors import blind_detectors
from pipeline_autopsy.evaluation.simulator import LANDING, Injection, run_pipeline
from pipeline_autopsy.ingestion.openlineage import OutputDataset, dump_event, parse_event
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


def _with_error_message(chinook: api.Chinook, message: object) -> list[str]:
    failed = Injection("job_error", "job:ingest_tracks", 0.25, seed=0)
    lines = [dump_event(event) for event in run_pipeline(chinook, day=8, seed=0, injection=failed)]
    for number, line in enumerate(lines):
        event = json.loads(line)
        if "errorMessage" in event["run"]["facets"]:
            event["run"]["facets"]["errorMessage"] = message
            lines[number] = json.dumps(event, ensure_ascii=False)
    return lines


def test_a_line_break_character_inside_a_string_stays_in_its_line(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    message = {"message": "a\u2028b\u2029c\x85d\x0ce"}
    lines = _with_error_message(chinook, message)

    events = api.JsonlEventSource(_write(tmp_path / "run.jsonl", lines)).read().events

    assert any(event.error_message == "a\u2028b\u2029c\x85d\x0ce" for event in events)


def test_a_byte_order_mark_and_crlf_are_read_and_other_encodings_refused(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    lines = _healthy_lines(chinook)
    path = tmp_path / "bom.jsonl"
    path.write_bytes("\r\n".join(lines).encode("utf-8-sig"))

    assert len(api.JsonlEventSource(path).read().events) == len(lines)
    path.write_bytes(b"\xff\xfe" + "\n".join(lines).encode("utf-16-le"))
    with pytest.raises(api.EventParseError, match="not UTF-8"):
        api.JsonlEventSource(path).read()


def test_an_error_message_that_is_not_an_object_reads_as_none(chinook: api.Chinook) -> None:
    events = [parse_event(line, number=1) for line in _with_error_message(chinook, "boom")]

    assert all(event.error_message is None for event in events)


def test_two_different_events_with_one_key_reject_the_file(chinook: api.Chinook) -> None:
    events = run_pipeline(chinook, day=1, seed=0)
    changed = events[0].model_copy(update={"producer": "someone-else"})

    with pytest.raises(api.EventParseError, match="differ"):
        batch([*events, changed], sha256="")


def test_a_workflow_run_that_ended_before_any_job_is_read(chinook: api.Chinook) -> None:
    own = [event for event in run_pipeline(chinook, day=1, seed=0) if event.parent_run_id is None]

    run = api.reconstruct(tuple(own))

    assert (run.state, run.job_runs, run.edges) == ("COMPLETE", (), ())


def test_sibling_datasets_have_one_order_in_every_process(chinook: api.Chinook) -> None:
    """The order breaks ties in the ranking and lays out the report. It once followed a set, so
    it changed with the hash seed; ten siblings come out sorted by chance once in 3.6 million."""
    run = api.reconstruct(tuple(run_pipeline(chinook, day=1, seed=0)))
    job = run.job_runs[0]
    sources = [f"dataset:s/{letter}" for letter in "abcdefghij"]
    fan_in = replace(
        run, job_runs=(job,), edges=tuple(api.LineageEdge(s, job.node) for s in reversed(sources))
    )

    assert fan_in.order() == (*sources, job.node)


def test_a_cycle_in_the_lineage_is_refused(chinook: api.Chinook) -> None:
    events = list(run_pipeline(chinook, day=1, seed=0))
    for number, event in enumerate(events):
        if event.job.name == "ingest_tracks" and event.outputs:
            back = OutputDataset(namespace=LANDING, name="tracks")
            events[number] = event.model_copy(update={"outputs": (*event.outputs, back)})

    with pytest.raises(api.ReconstructionError, match="cycle"):
        api.reconstruct(tuple(events))


def test_an_airflow_dag_run_reconstructs_and_says_which_detectors_are_blind() -> None:
    # Hand-built in the shape Airflow's OpenLineage provider emits (ticket 212), not recorded:
    # a DAG run with task runs whose `parent` facet names it, and no statistics facets.
    path = Path(__file__).parent / "fixtures" / "airflow_dag_run.jsonl"
    run = api.reconstruct(api.JsonlEventSource(path).read().events)

    assert (run.namespace, run.state) == ("airflow", "COMPLETE")
    assert [job.name for job in run.job_runs] == [
        "daily_sales.extract_orders",
        "daily_sales.load_sales",
    ]
    assert run.ancestors("dataset:bigquery/analytics.sales.daily") >= {
        "job:daily_sales.extract_orders",
        "dataset:postgres://shop-db:5432/shop.public.orders",
    }
    blind = blind_detectors(run, [run] * 5, api.InvestigationConfig())
    assert blind == ("row_count_drop", "broken_references", "null_shift")
    # Start offsets need 5 healthy values; a schema diff needs only the last healthy run.
    assert blind_detectors(run, [run] * 4, api.InvestigationConfig()) == ("late_input", *blind)
