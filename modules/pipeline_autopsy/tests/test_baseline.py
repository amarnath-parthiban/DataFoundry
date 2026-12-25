"""Which earlier runs an Investigation compares with, and what it records of that (S4.2)."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from pipeline_autopsy import api
from pipeline_autopsy.application.investigate import BASELINE_WINDOW, select_baseline
from pipeline_autopsy.evaluation.simulator import run_pipeline
from pipeline_autopsy.infrastructure.repositories import _investigation, _investigation_row
from pipeline_autopsy.ingestion.openlineage import dump_event

NODE = "job:join_sales"


def _completed(count: int) -> list[api.StoredWorkflowRun]:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    return [
        api.StoredWorkflowRun(
            id=uuid.uuid4(),
            namespace="shop",
            job_name="daily",
            openlineage_run_id=uuid.uuid4(),
            state="COMPLETE",
            started_at=start + timedelta(days=day),
            sha256="0" * 64,
            duplicates=0,
            event_count=1,
            ingested_at=start,
            trace_id="a" * 32,
        )
        for day in range(count)
    ]


def _ingest(store: api.Store, chinook: api.Chinook, folder: Path, days: range) -> list[uuid.UUID]:
    found = []
    for day in days:
        path = folder / f"day-{day}.jsonl"
        events = run_pipeline(chinook, day=day, seed=0)
        path.write_text("".join(dump_event(event) + "\n" for event in events), encoding="utf-8")
        found.append(api.ingest(store, path, trace_id="a" * 32).id)
    return found


def test_the_window_holds_the_latest_runs_and_counts_the_older_ones() -> None:
    runs = _completed(BASELINE_WINDOW + 5)
    recent, old = runs[-2], runs[0]
    investigation = uuid.uuid4()

    healthy, policy = select_baseline(
        runs, {recent.id: investigation, old.id: uuid.uuid4()}, minimum=5
    )

    # The left-out run frees a place; an accepted run the window never reaches is only older.
    assert list(healthy) == [run for run in runs[4:] if run is not recent]
    assert (policy.window, policy.minimum, policy.older) == (BASELINE_WINDOW, 5, 4)
    assert [(e.workflow_run_id, e.investigation_id) for e in policy.excluded] == [
        (recent.id, investigation)
    ]


def test_fewer_runs_than_the_window_are_all_compared() -> None:
    runs = _completed(BASELINE_WINDOW)
    healthy, policy = select_baseline(runs, {}, minimum=5)
    assert (list(healthy), policy.excluded, policy.older) == (runs, (), 0)


def test_a_run_with_an_accepted_suspect_leaves_the_baseline_until_it_is_rejected(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    store = api.in_memory()
    runs = _ingest(store, chinook, tmp_path, range(1, 9))
    # Day 7 finished, so it counts as healthy until a person says otherwise.
    bad = api.investigate(store, runs[6], trace_id="b" * 32)
    api.record_verdict(store, bad.id, NODE, "accept", decided_by="ana")

    found = api.investigate(store, runs[7], trace_id="b" * 32)

    assert found.healthy_run_ids == tuple(runs[:6])
    assert found.baseline is not None
    (excluded,) = found.baseline.excluded
    assert (excluded.workflow_run_id, excluded.reason, excluded.investigation_id) == (
        runs[6],
        "accepted_suspect",
        bad.id,
    )
    assert api.get_investigation(store, found.id) == found  # stored with it
    _, page = api.write_investigation_report(api.build_report(store, found.id), tmp_path / "out")
    html = page.read_text("utf-8")
    assert "Left out of the comparison: 1 with an accepted Suspect" in html
    assert str(runs[6]) in html

    api.record_verdict(store, bad.id, NODE, "reject", decided_by="ana")
    assert api.investigate(store, runs[7], trace_id="b" * 32).healthy_run_ids == tuple(runs[:7])
    assert api.get_investigation(store, found.id) == found  # rule 10: the earlier one stands


def test_the_refusal_says_when_left_out_runs_are_the_reason(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    store = api.in_memory()
    runs = _ingest(store, chinook, tmp_path, range(1, 7))
    early = api.InvestigationConfig(min_healthy_runs=1)
    bad = api.investigate(store, runs[4], trace_id="b" * 32, config=early)
    api.record_verdict(store, bad.id, NODE, "accept", decided_by="ana")

    with pytest.raises(api.InvestigationError, match="found 4, after leaving out 1 with"):
        api.investigate(store, runs[5], trace_id="b" * 32)


def test_an_investigation_stored_before_the_policy_still_loads(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    store = api.in_memory()
    runs = _ingest(store, chinook, tmp_path, range(1, 7))
    found = api.investigate(store, runs[5], trace_id="b" * 32)
    row = _investigation_row(found)
    del row["results"]["baseline"]

    assert _investigation(row) == found.model_copy(update={"baseline": None})
