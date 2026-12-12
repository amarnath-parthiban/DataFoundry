"""A PlanRun's OpenLineage events (issue #187): one Job run per Step that ran, in the order it
ran, under the PlanRun as parent, with no value read from the source."""

import json
from pathlib import Path
from typing import Any

from intent_compiler import api
from intent_compiler.application.lineage import RUN_EVENT_SCHEMA, lineage_events
from intent_compiler.application.ports import Sources

STEPS: list[dict[str, object]] = [
    {"name": "o", "op": "read", "table": "public.orders"},
    {"name": "e", "op": "export", "input": "o", "folder": "all orders"},
    {"name": "f", "op": "filter", "input": "o", "where": "freight > 5"},
    {"name": "c", "op": "check", "input": "f", "rule": "row_count", "max": 2},
    {"name": "s", "op": "select", "input": "c", "columns": ["order_id"]},
]


def _events(
    sources: Sources, tmp_path: Path, steps: list[dict[str, object]], **limits: Any
) -> list[dict[str, Any]]:
    store = api.in_memory()
    intent = api.load_document({"source": "northwind", "steps": steps})
    attempt = api.compile_intent(store, sources, intent, origin="file", trace_id="t")
    api.approve_plan(store, attempt.id, approved_by="ana", trace_id="t")
    run, _ = api.run(
        store,
        sources,
        attempt.id,
        password=None,
        trace_id="t",
        out=tmp_path / "out",
        runs_root=tmp_path / "runs",
        limits=api.Limits(**limits),
    )
    found = lineage_events(api.run_report(store, run.id))
    assert all(e["schemaURL"] == RUN_EVENT_SCHEMA for e in found)
    times = [e["eventTime"] for e in found]
    assert times == sorted(times)
    return found


def _jobs(found: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(e["job"]["name"], e["eventType"]) for e in found]


def test_a_completed_run_lists_its_steps_in_the_order_they_ran(
    sources: Sources, tmp_path: Path
) -> None:
    steps = [*STEPS[:3], {**STEPS[3], "max": 10}, STEPS[4]]
    found = _events(sources, tmp_path, steps)
    # The export runs after every table, as the runner writes it.
    assert _jobs(found) == [
        ("plan_run", "START"),
        *[(name, kind) for name in ("o", "f", "c", "s", "e") for kind in ("START", "COMPLETE")],
        ("plan_run", "COMPLETE"),
    ]
    parent = found[0]["run"]["runId"]
    assert all(e["run"]["facets"]["parent"]["run"]["runId"] == parent for e in found[1:-1])
    assert len({e["job"]["namespace"] for e in found}) == 1
    by_step = {(e["job"]["name"], e["eventType"]): e for e in found}
    assert by_step["o", "START"]["inputs"] == [
        {"namespace": "postgresql://northwind", "name": "public.orders"}
    ]
    assert by_step["c", "START"]["inputs"] == [{"namespace": "duckdb://plan_run", "name": "f"}]
    (export,) = by_step["e", "COMPLETE"]["outputs"]
    assert export == {"namespace": "file://exports", "name": "all orders"}
    (table,) = by_step["f", "COMPLETE"]["outputs"]
    assert table["outputFacets"]["outputStatistics"]["rowCount"] == 4
    assert [f["name"] for f in table["facets"]["schema"]["fields"]][:2] == [
        "order_id",
        "customer_id",
    ]
    text = json.dumps(found)
    assert "Germany" not in text  # no value read from the source
    assert str(tmp_path) not in text  # nor a local path
    assert tmp_path.as_posix() not in text


def test_a_failed_check_is_its_steps_failure_and_the_steps_after_it_have_none(
    sources: Sources, tmp_path: Path
) -> None:
    found = _events(sources, tmp_path, STEPS)
    assert _jobs(found) == [
        ("plan_run", "START"),
        ("o", "START"),
        ("o", "COMPLETE"),
        ("f", "START"),
        ("f", "COMPLETE"),
        ("c", "START"),
        ("c", "FAIL"),
        ("plan_run", "FAIL"),
    ]
    message = "check_failed: the row_count check found 4 rows"
    for failed in found[-2:]:
        assert failed["run"]["facets"]["errorMessage"]["message"] == message


def test_a_changed_source_fails_its_read_step(changed_sources: Sources, tmp_path: Path) -> None:
    found = _events(changed_sources, tmp_path, STEPS[:1])
    assert _jobs(found) == [
        ("plan_run", "START"),
        ("o", "START"),
        ("o", "FAIL"),
        ("plan_run", "FAIL"),
    ]
    assert found[-1]["run"]["facets"]["errorMessage"]["message"] == "source_changed"


def test_a_result_over_the_row_limit_fails_the_run_alone(sources: Sources, tmp_path: Path) -> None:
    found = _events(sources, tmp_path, STEPS[:1], max_rows=2)
    assert _jobs(found) == [
        ("plan_run", "START"),
        ("o", "START"),
        ("o", "COMPLETE"),
        ("plan_run", "FAIL"),
    ]
    assert found[-1]["run"]["facets"]["errorMessage"]["message"] == "row_limit"
