"""Verdicts on Suspects (ticket 217): append-only, never changing the Investigation, shown on
later Investigations of the same node and class as history only."""

import logging
import uuid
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
REPORT = "job:build_revenue_report"


def _ingest(
    store: api.Store, chinook: api.Chinook, path: Path, day: int, seed: int, *, fail: bool
) -> uuid.UUID:
    failing = Injection("job_error", REPORT, 0.25, seed=seed) if fail else None
    events = run_pipeline(chinook, day=day, seed=seed, injection=failing)
    path.write_text("".join(dump_event(event) + "\n" for event in events), encoding="utf-8")
    return api.ingest(store, path, trace_id="a" * 32).id


def _two_investigations(
    store: api.Store, chinook: api.Chinook, tmp_path: Path, *, seed: int, offset: int = 0
) -> tuple[uuid.UUID, uuid.UUID]:
    """Seven healthy days, then two failing ones at the report, each investigated."""
    found = []
    for day in range(offset + 1, offset + 10):
        run_id = _ingest(
            store, chinook, tmp_path / f"day-{day}.jsonl", day, seed, fail=day > offset + 7
        )
        if day > offset + 7:
            found.append(api.investigate(store, run_id, trace_id="a" * 32).id)
    return found[0], found[1]


def _judges_and_shows_history(store: api.Store, chinook: api.Chinook, tmp_path: Path) -> None:
    first, second = _two_investigations(store, chinook, tmp_path, seed=3, offset=200)
    before = api.get_investigation(store, first)

    rejected = api.record_verdict(store, first, REPORT, "reject", decided_by="ana", note="<b>no")
    accepted = api.record_verdict(store, first, REPORT, "accept", decided_by="ana")

    assert api.get_investigation(store, first) == before  # rule 10: the ranking is unchanged
    assert (rejected.failure_class, rejected.namespace) == (
        "job_error",
        before_namespace(store, first),
    )
    report = api.build_report(store, first)
    assert report.verdicts == (accepted,)  # the latest counts
    assert report.history == ()
    later = api.build_report(store, second)
    assert later.verdicts == ()  # no carry-forward as a decision
    assert later.history == (accepted,)
    with pytest.raises(LookupError, match="ranks no such node"):
        api.record_verdict(store, first, "job:nowhere", "accept", decided_by="ana")
    with pytest.raises(LookupError, match="No Investigation"):
        api.record_verdict(store, uuid.uuid4(), REPORT, "accept", decided_by="ana")


def before_namespace(store: api.Store, investigation_id: uuid.UUID) -> str:
    run_id = api.get_investigation(store, investigation_id).workflow_run_id
    return api.get_workflow_run(store, run_id)[0].namespace


def test_a_verdict_judges_one_suspect_and_later_runs_show_it_as_history(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    _judges_and_shows_history(api.in_memory(), chinook, tmp_path)


def test_the_page_shows_verdicts_escaped_and_the_log_keeps_the_note_out(
    chinook: api.Chinook, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = api.in_memory()
    first, second = _two_investigations(store, chinook, tmp_path, seed=0)
    with caplog.at_level(logging.INFO):
        api.record_verdict(store, first, REPORT, "reject", decided_by="ana", note="<script>x")

    (record,) = [r for r in caplog.records if getattr(r, "event", "") == "suspect_verdict.recorded"]
    assert "<script>" not in record.getMessage()
    assert "ana" not in str(record.__dict__)
    _, page = api.write_investigation_report(api.build_report(store, first), tmp_path / "one")
    html = page.read_text("utf-8")
    assert "rejected by ana" in html
    assert "&lt;script&gt;x" in html
    assert "<script>" not in html
    _, later = api.write_investigation_report(api.build_report(store, second), tmp_path / "two")
    assert "History, not a Verdict on this run" in later.read_text("utf-8")


def test_a_verdict_keeps_its_note_short(chinook: api.Chinook, tmp_path: Path) -> None:
    store = api.in_memory()
    first, _ = _two_investigations(store, chinook, tmp_path, seed=0)

    with pytest.raises(ValueError, match="2000"):
        api.record_verdict(store, first, REPORT, "accept", decided_by="ana", note="x" * 2001)


@pytest.mark.postgres
def test_postgres_keeps_verdicts_it_cannot_change(
    postgres_url: str, chinook: api.Chinook, tmp_path: Path
) -> None:
    """On days after every other test's runs, so they never join their healthy history."""
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    _judges_and_shows_history(api.connect(postgres_url), chinook, tmp_path)

    engine = create_engine(postgres_url)
    try:
        for statement in (
            "UPDATE suspect_verdict SET note = 'changed'",
            "DELETE FROM suspect_verdict",
            "TRUNCATE suspect_verdict",
        ):
            with engine.begin() as connection, pytest.raises(DBAPIError, match="append-only"):
                connection.execute(text(statement))
    finally:
        engine.dispose()


def test_errors_never_quote_a_note_or_a_name(chinook: api.Chinook, tmp_path: Path) -> None:
    """The CLI logs a failed command's error: it must not carry the note or the name."""
    store = api.in_memory()
    first, _ = _two_investigations(store, chinook, tmp_path, seed=0)

    with pytest.raises(ValueError, match="2000") as error:
        api.record_verdict(store, first, REPORT, "accept", decided_by="ana", note="secret " * 300)
    assert "secret" not in str(error.value)
    postgres = api.connect("postgresql+psycopg://u@127.0.0.1:1/none")
    assert postgres.suspect_verdicts._engine.hide_parameters  # type: ignore[attr-defined]
