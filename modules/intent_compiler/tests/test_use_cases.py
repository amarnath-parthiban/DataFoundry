"""Compile, approve and run (tickets 406, 407 and 410), over the in-memory store."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from uuid import uuid4

import pytest

from intent_compiler import api
from intent_compiler.application.ports import Sources
from intent_compiler.ir.model import Intent

LATE_ORDERS = files("intent_compiler").joinpath("examples/late_orders.yaml").read_text()


def _page(
    title: str, columns: Sequence[str], rows: Sequence[tuple[object, ...]], total: int
) -> str:
    return title


def _intent(*steps: dict[str, object]) -> Intent:
    return api.load_document({"source": "northwind", "steps": list(steps)})


def _run(
    store: api.IntentStore, sources: Sources, attempt: api.PlanAttempt, tmp_path: Path
) -> tuple[api.PlanRun, api.Outcome]:
    return api.run(
        store,
        sources,
        attempt.id,
        password=None,
        trace_id="t-run",
        render_report=_page,
        out=tmp_path / "out",
        runs_root=tmp_path / "runs",
    )


def test_a_refusal_is_stored_with_its_issues(sources: Sources) -> None:
    store = api.in_memory()
    intent = _intent({"name": "o", "op": "read", "table": "public.nope"})
    attempt = api.compile_intent(store, sources, intent, origin="file", trace_id="t")
    assert attempt.outcome == "refused"
    assert [i.code for i in attempt.issues] == ["unknown_table"]
    assert store.attempt(attempt.id) == attempt
    stored = store.intent(attempt.intent_id)
    assert stored is not None
    assert stored.intent == intent
    with pytest.raises(api.IntentRefusedError, match="not_planned"):
        api.approve_plan(store, attempt.id, approved_by="ana", trace_id="t")


def test_an_export_runs_only_after_an_approval_of_its_hash(
    sources: Sources, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = api.in_memory()
    attempt = api.compile_intent(
        store, sources, api.load_yaml(LATE_ORDERS), origin="file", trace_id="t"
    )
    assert attempt.plan is not None
    assert attempt.plan.approval_needed
    with pytest.raises(api.IntentRefusedError, match="approval_missing"):
        _run(store, sources, attempt, tmp_path)
    assert not (tmp_path / "runs").exists()

    approval = api.approve_plan(store, attempt.id, approved_by="ana", trace_id="t")
    assert approval.plan_hash == attempt.plan_hash
    with caplog.at_level(logging.INFO, logger="intent_compiler"):
        run, outcome = _run(store, sources, attempt, tmp_path)
    assert outcome.succeeded
    assert (run.outcome, run.approval_id, run.result_rows) == ("completed", approval.id, 3)
    assert run.exports == (str(tmp_path / "out" / "late_orders_by_country"),)
    assert store.run(run.id) == run
    names = [e.name for e in store.events(run.id)]
    assert names[0] == "plan_run.started"
    assert names[-1] == "plan_run.completed"
    assert names.count("plan_run.step_finished") == len(attempt.plan.steps)
    logged = {r.__dict__["event"] for r in caplog.records}
    assert {"plan_run.started", "plan_run.completed"} <= logged

    with pytest.raises(api.IntentRefusedError, match="export_folder_exists"):
        _run(store, sources, attempt, tmp_path)


def test_a_request_needs_approval_even_with_no_export(sources: Sources, tmp_path: Path) -> None:
    store = api.in_memory()
    intent = _intent({"name": "o", "op": "read", "table": "public.customers"})
    by_hand = api.compile_intent(store, sources, intent, origin="file", trace_id="t")
    assert _run(store, sources, by_hand, tmp_path)[0].approval_id is None
    asked = api.compile_intent(
        store, sources, intent, origin="request", request="all customers", trace_id="t"
    )
    with pytest.raises(api.IntentRefusedError, match="approval_missing"):
        _run(store, sources, asked, tmp_path)
    stored = store.intent(asked.intent_id)
    assert stored is not None
    assert stored.request == "all customers"


def test_an_approval_of_another_hash_does_not_count(sources: Sources, tmp_path: Path) -> None:
    store = api.in_memory()
    attempt = api.compile_intent(
        store, sources, api.load_yaml(LATE_ORDERS), origin="file", trace_id="t"
    )
    # A stored Approval that names another hash, as if the Plan had changed under it.
    store.add_approval(
        api.Approval(
            id=uuid4(),
            plan_id=attempt.id,
            plan_hash="f" * 64,
            approved_by="ana",
            approved_at=datetime.now(UTC),
        )
    )
    with pytest.raises(api.IntentRefusedError, match="approval_for_other_plan"):
        _run(store, sources, attempt, tmp_path)


def test_an_export_needs_out(sources: Sources, tmp_path: Path) -> None:
    store = api.in_memory()
    attempt = api.compile_intent(
        store, sources, api.load_yaml(LATE_ORDERS), origin="file", trace_id="t"
    )
    api.approve_plan(store, attempt.id, approved_by="ana", trace_id="t")
    with pytest.raises(api.IntentRefusedError, match="export_needs_out"):
        api.run(
            store,
            sources,
            attempt.id,
            password=None,
            trace_id="t",
            render_report=_page,
            runs_root=tmp_path / "runs",
        )


def test_a_changed_source_fails_the_run_before_it_reads(
    changed_sources: Sources, tmp_path: Path
) -> None:
    store = api.in_memory()
    intent = _intent({"name": "o", "op": "read", "table": "public.orders"})
    attempt = api.compile_intent(store, changed_sources, intent, origin="file", trace_id="t")
    run, outcome = _run(store, changed_sources, attempt, tmp_path)
    assert (run.outcome, run.failed_step, run.failure_class) == ("failed", "o", "source_changed")
    assert not outcome.succeeded
    assert not (tmp_path / "runs").exists()
    assert [e.name for e in store.events(run.id)] == ["plan_run.started", "plan_run.failed"]
