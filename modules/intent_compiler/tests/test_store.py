"""The IntentStore: what it keeps round-trips, in memory and in PostgreSQL, where nothing stored
can be changed (migration 0010, ADR 0003)."""

from collections.abc import Sequence
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from intent_compiler import api
from intent_compiler.application.ports import Sources
from intent_compiler.infrastructure.tables import TABLES

ALEMBIC_INI = Path(__file__).parents[3] / "alembic.ini"
LATE_ORDERS = files("intent_compiler").joinpath("examples/late_orders.yaml").read_text()


def _page(
    title: str, columns: Sequence[str], rows: Sequence[tuple[object, ...]], total: int
) -> str:
    return title


def _round_trips(store: api.IntentStore, sources: Sources, tmp_path: Path) -> None:
    refused = api.compile_intent(
        store,
        sources,
        api.load_document(
            {"source": "nowhere", "steps": [{"name": "o", "op": "read", "table": "x"}]}
        ),
        origin="request",
        request="everything from nowhere",
        trace_id="t",
    )
    assert store.attempt(refused.id) == refused
    attempt = api.compile_intent(
        store, sources, api.load_yaml(LATE_ORDERS), origin="file", trace_id="t"
    )
    assert store.attempt(attempt.id) == attempt
    record = store.intent(attempt.intent_id)
    assert record is not None
    assert record.intent == api.load_yaml(LATE_ORDERS)
    approval = api.approve_plan(store, attempt.id, approved_by="ana", trace_id="t")
    assert store.approvals(attempt.id) == (approval,)
    run, _ = api.run(
        store,
        sources,
        attempt.id,
        password=None,
        trace_id="t",
        code_commit="f" * 40,
        render_report=_page,
        out=tmp_path / "out",
        runs_root=tmp_path / "runs",
    )
    assert run.code_commit == "f" * 40
    assert store.run(run.id) == run
    assert [e.position for e in store.events(run.id)] == list(range(len(store.events(run.id))))
    assert store.runs() == (run,)
    assert sorted(a.id for a in store.attempts()) == sorted([refused.id, attempt.id])
    assert store.attempts()[0].compiled_at >= store.attempts()[1].compiled_at  # newest first
    store.add_invocation(
        api.ModelInvocation(
            id=uuid4(),
            trace_id="t",
            model="qwen3:8b",
            digest="sha256:abc",
            prompt_version=1,
            temperature=0.0,
            latency_ms=10,
            outcome="failed",
            failure_class="invalid_json",
            raw_answer="not json",
            invoked_at=datetime.now(UTC),
        )
    )


def test_records_round_trip_in_memory(sources: Sources, tmp_path: Path) -> None:
    _round_trips(api.in_memory(), sources, tmp_path)


@pytest.mark.postgres
def test_postgres_stores_records_it_cannot_change(
    postgres_url: str, sources: Sources, tmp_path: Path
) -> None:
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    _round_trips(api.connect(postgres_url), sources, tmp_path)

    engine = create_engine(postgres_url)
    try:
        statements = [
            "UPDATE intent SET origin = origin",
            "DELETE FROM intent",
            "UPDATE intent_plan SET outcome = outcome",
            "DELETE FROM intent_plan",
            "UPDATE intent_approval SET approved_by = 'eve'",
            "DELETE FROM intent_approval",
            "UPDATE intent_model_invocation SET outcome = outcome",
            "DELETE FROM intent_model_invocation",
            "UPDATE plan_run SET outcome = outcome",
            "DELETE FROM plan_run",
            "UPDATE plan_run_event SET name = name",
            "DELETE FROM plan_run_event",
        ] + [f"TRUNCATE {table} CASCADE" for table in TABLES]
        for statement in statements:
            with engine.begin() as connection, pytest.raises(DBAPIError, match="append-only"):
                connection.execute(text(statement))
    finally:
        engine.dispose()
