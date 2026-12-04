"""`ingest` and the stored WorkflowRuns: in memory, and on a real PostgreSQL (ticket 209)."""

import logging
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from pipeline_autopsy import api
from pipeline_autopsy.evaluation.simulator import Injection, run_pipeline
from pipeline_autopsy.ingestion.openlineage import dump_event

ALEMBIC_INI = Path(__file__).parents[3] / "alembic.ini"


def _file(
    path: Path, chinook: api.Chinook, *, day: int, injection: Injection | None = None
) -> Path:
    events = run_pipeline(chinook, day=day, seed=0, injection=injection)
    path.write_text("".join(dump_event(event) + "\n" for event in events), encoding="utf-8")
    return path


def _round_trips(store: api.Store, chinook: api.Chinook, tmp_path: Path) -> None:
    killed = Injection("job_error", "job:join_sales", 0.25, seed=0)
    path = _file(tmp_path / "failing.jsonl", chinook, day=8, injection=killed)
    lines = path.read_text("utf-8").splitlines()
    path.write_text("\n".join([*lines, lines[0]]) + "\n", encoding="utf-8")

    run = api.ingest(store, path, trace_id="a" * 32)

    stored, workflow_run = api.get_workflow_run(store, run.id)
    assert stored == run
    assert (run.state, run.duplicates, run.event_count) == ("FAIL", 1, len(lines))
    assert workflow_run == api.read_workflow_run(path)[1]
    assert store.workflow_runs.events(run.id) == api.JsonlEventSource(path).read().events
    with pytest.raises(api.IngestError, match="already stored"):
        api.ingest(store, path, trace_id="b" * 32)


def test_a_file_becomes_one_stored_workflow_run(chinook: api.Chinook, tmp_path: Path) -> None:
    _round_trips(api.in_memory(), chinook, tmp_path)


def test_an_invalid_file_stores_nothing(chinook: api.Chinook, tmp_path: Path) -> None:
    store = api.in_memory()
    path = _file(tmp_path / "run.jsonl", chinook, day=1)
    path.write_text(path.read_text("utf-8") + '{"eventType": "START"}\n', encoding="utf-8")

    with pytest.raises(api.EventParseError):
        api.ingest(store, path, trace_id="a" * 32)

    two = tmp_path / "two.jsonl"
    two.write_text(
        _file(tmp_path / "a.jsonl", chinook, day=1).read_text("utf-8")
        + _file(tmp_path / "b.jsonl", chinook, day=2).read_text("utf-8"),
        encoding="utf-8",
    )
    with pytest.raises(api.ReconstructionError):
        api.ingest(store, two, trace_id="a" * 32)
    (tmp_path / "empty.jsonl").write_text("\n", encoding="utf-8")
    with pytest.raises(api.IngestError, match="no events"):
        api.ingest(store, tmp_path / "empty.jsonl", trace_id="a" * 32)


def test_ingest_logs_counts_and_never_the_error_message(
    chinook: api.Chinook, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    failed = Injection("job_error", "job:ingest_tracks", 0.25, seed=0)
    path = _file(tmp_path / "run.jsonl", chinook, day=8, injection=failed)
    caplog.set_level(logging.INFO)

    run = api.ingest(api.in_memory(), path, trace_id="a" * 32)

    (record,) = [r for r in caplog.records if getattr(r, "event", None) == "ingest.completed"]
    assert record.__dict__["workflow_run_id"] == str(run.id)
    assert "connection reset" not in caplog.text
    assert "connection reset" in path.read_text("utf-8")  # stored as received


@pytest.mark.postgres
def test_postgres_stores_workflow_runs_it_cannot_change(
    postgres_url: str, chinook: api.Chinook, tmp_path: Path
) -> None:
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    _round_trips(api.connect(postgres_url), chinook, tmp_path)

    engine = create_engine(postgres_url)
    try:
        statements = [
            # Row triggers fire only where rows exist: these two tables have some.
            f"{verb} {table}"
            for table in ("workflow_run", "execution_event")
            for verb in ("UPDATE", "DELETE FROM")
        ]
        statements = [s + " SET id = id" if s.startswith("UPDATE") else s for s in statements]
        statements += [
            f"TRUNCATE {table} CASCADE"
            for table in (
                "workflow_run",
                "execution_event",
                "investigation",
                "model_invocation",
                "narration",
            )
        ]
        for statement in statements:
            with engine.begin() as connection, pytest.raises(DBAPIError, match="append-only"):
                connection.execute(text(statement))
    finally:
        engine.dispose()
