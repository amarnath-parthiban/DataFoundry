"""Stored ContractRuns: in memory, and on a real PostgreSQL behind migration 0007 (ticket 309)."""

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from contract_breaker import api
from contract_breaker.application.run import local_settings

ALEMBIC_INI = Path(__file__).parents[3] / "alembic.ini"
DOCUMENT = '{"openapi": "3.1.0", "paths": {}}'


def _run(violations: int) -> api.ContractRun:
    request = api.RecordedRequest(
        method="POST",
        url="http://127.0.0.1:9000/books",
        headers={"Authorization": "[Filtered]", "Content-Type": "application/json"},
        body=b'{"title": "\xc3\xa9"}\x00',  # not plain ASCII: it must come back byte for byte
    )
    found = [
        api.Violation(
            check=check,
            code="ST101",
            method="POST",
            path="/books",
            message="Server error",
            reproduction=(request, request),
            response=api.ResponseSummary(status_code=500, content_type=None),
            engine_replay='{"case_id": "a", "sequence": [{"b": 1, "a": 2}]}',  # key order kept
            replays_failed=2,
            failed_at=1,
            replays_failed_with_history=3,
            shortest_history=(1,),
        )
        for check in ("not_a_server_error", "status_code_conformance")[:violations]
    ]
    return api.ContractRun(
        id=uuid4(),
        trace_id="t" * 32,
        started_at=datetime.now(UTC),
        spec="openapi.json",
        contract_sha256="a" * 64,
        target="local",
        base_url="http://127.0.0.1:9000",
        defects=(),
        settings=local_settings(seed=3, filtered_headers=("X-Key",)),
        engine_version="4.35.0",
        code_commit="f" * 40,
        cut_short=False,
        requests=12,
        elapsed_s=0.5,
        violations=tuple(found),
        dropped=1,
        journal_truncated=False,
        # Kept as written: line endings and non-ASCII text come back unchanged.
        reports={"junit": "<testsuites />\r\n", "pytest": "assert body == 'é'\n"}
        if violations
        else {},
    )


def _round_trips(runs: api.ContractRunRepository) -> None:
    first, second = _run(2), _run(0)

    request = first.violations[0].reproduction[0]
    journal = (
        api.JournalEntry(
            sent_by="engine", request=request, status_code=500, response_sha256="b" * 64
        ),
        api.JournalEntry(
            sent_by="own_check",
            request=request.model_copy(update={"body": None}),
            status_code=None,
            response_sha256=None,
        ),
    )
    runs.add(first, DOCUMENT, journal)
    runs.add(second, DOCUMENT)  # the same Contract, stored once

    assert api.get_run(runs, first.id) == first
    assert api.get_run(runs, second.id) == second
    assert runs.journal(first.id) == journal
    assert runs.journal(second.id) == ()
    listed = api.list_runs(runs)
    assert [(r.id, r.violations, r.code_commit) for r in listed] == [
        (second.id, 0, "f" * 40),  # newest first
        (first.id, 2, "f" * 40),
    ]
    assert (listed[1].started_at, listed[1].engine_version) == (first.started_at, "4.35.0")
    assert runs.document(first.contract_sha256) == DOCUMENT
    assert runs.run_of(api.violation_id(first.id, first.violations[1])) == first
    assert runs.run_of(uuid4()) is None
    with pytest.raises(LookupError):
        api.get_run(runs, uuid4())

    judged = api.violation_id(first.id, first.violations[0])
    verdicts = [
        api.record_verdict(runs, judged, "accept", decided_by="ana", note="é, kept as written"),
        api.record_verdict(runs, judged, "reject", decided_by="ana"),
    ]
    assert runs.verdicts(first.id) == tuple(verdicts)  # oldest first
    assert runs.verdicts(second.id) == ()


def test_runs_round_trip_in_memory() -> None:
    _round_trips(api.in_memory())


def test_errors_never_quote_a_note_or_a_name() -> None:
    """The CLI logs a failed command's error: it must not carry the note or the name."""
    with pytest.raises(ValueError, match="decision") as error:
        # Short, so that pydantic would quote the whole input rather than cut its middle.
        api.ContractVerdict.model_validate({"note": "secret", "decided_by": "Zelda"})
    assert "secret" not in str(error.value)
    assert "Zelda" not in str(error.value)
    repository = api.connect("postgresql+psycopg://u@127.0.0.1:1/none")
    assert repository._engine.hide_parameters  # type: ignore[attr-defined]


@pytest.mark.postgres
def test_postgres_stores_runs_it_cannot_change(postgres_url: str) -> None:
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    _round_trips(api.connect(postgres_url))

    engine = create_engine(postgres_url)
    try:
        statements = [
            "UPDATE contract SET document = document",
            "DELETE FROM contract",
            "UPDATE contract_run SET id = id",
            "DELETE FROM contract_run",
            "UPDATE contract_violation SET id = id",
            "DELETE FROM contract_violation",
            "UPDATE contract_verdict SET decision = 'accept'",
            "DELETE FROM contract_verdict",
            "UPDATE contract_run_report SET content = content",
            "DELETE FROM contract_run_report",
            "UPDATE contract_run_request SET position = position",
            "DELETE FROM contract_run_request",
        ] + [
            f"TRUNCATE {table} CASCADE"
            for table in (
                "contract",
                "contract_run",
                "contract_violation",
                "contract_verdict",
                "contract_run_report",
                "contract_run_request",
            )
        ]
        for statement in statements:
            with engine.begin() as connection, pytest.raises(DBAPIError, match="append-only"):
                connection.execute(text(statement))
    finally:
        engine.dispose()
