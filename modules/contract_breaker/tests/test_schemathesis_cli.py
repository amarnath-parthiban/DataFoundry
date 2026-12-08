"""The adapter: its command, its config, and its parser on reports recorded from the pinned
Schemathesis (ADR 0017: the module is accepted once this passes)."""

import base64
import json
import re
from pathlib import Path
from typing import Any

import pytest

from contract_breaker.application.run import local_settings, sample_settings
from contract_breaker.domain.violation import distinct
from contract_breaker.infrastructure.schemathesis_cli import (
    EngineError,
    SchemathesisCli,
    _command,
    _config,
    parse_reports,
)

FIXTURES = Path(__file__).parent / "fixtures"
TOKEN = "Bearer fixture-secret-7f3a9c"  # noqa: S105 - made up, as in the recording
SECRETS = [TOKEN, "fixture-secret-7f3a9c"]


def _summary() -> dict[str, Any]:
    summary: dict[str, Any] = json.loads(
        (FIXTURES / "st_4.35.0_report.json").read_text(encoding="utf-8")
    )
    return summary


def _events() -> list[str]:
    return (FIXTURES / "st_4.35.0_events.ndjson").read_text(encoding="utf-8").splitlines()


def test_the_recorded_report_parses_to_one_violation_per_check_and_operation() -> None:
    report = parse_reports(_summary(), _events(), (), SECRETS)

    assert report.engine_version == "4.35.0"
    assert report.stop_reason == "completed"
    assert {v.key for v in distinct(report.violations)} == {
        ("response_schema_conformance", "GET", "/authors/{author_id}"),  # author_without_name
        ("not_a_server_error", "POST", "/books"),  # book_title_server_error
        ("status_code_conformance", "POST", "/books"),  # its 500 is undocumented too
        ("status_code_conformance", "DELETE", "/books/{book_id}"),  # 200 for a 204
        ("negative_data_rejection", "POST", "/books"),  # book_negative_year_accepted
        # The negative year it stored then breaks every response that returns the book.
        ("response_schema_conformance", "POST", "/books"),
        ("response_schema_conformance", "GET", "/books"),
        ("response_schema_conformance", "GET", "/books/{book_id}"),
    }


def test_a_violation_keeps_its_request_and_no_response_body() -> None:
    report = parse_reports(_summary(), _events(), (), SECRETS)
    by_key = {v.key: v for v in distinct(report.violations)}

    server_error = by_key[("not_a_server_error", "POST", "/books")]
    request = server_error.reproduction[-1]
    assert request.method == "POST"
    assert request.url.endswith("/books")
    assert len(json.loads(request.body or b"")["title"]) > 40
    assert server_error.response.status_code == 500
    schema = by_key[("response_schema_conformance", "GET", "/authors/{author_id}")]
    assert schema.message == '"name" is a required property'  # the quoted body is cut off
    assert schema.response.content_type == "application/json"


def test_no_credential_survives_parsing() -> None:
    """Schemathesis already masks Authorization; put the raw secret back everywhere it could
    be, and check our own filter removes it."""
    secret_body = base64.b64encode(json.dumps({"title": TOKEN}).encode()).decode()
    events = [
        re.sub(r'"\$base64": "[^"]*"', f'"$base64": "{secret_body}"', line, count=1)
        .replace('"[Filtered]"', json.dumps(TOKEN))
        .replace('"uri": "http://', f'"uri": "http://user:{SECRETS[1]}@')
        .replace('"headers": {}', '"headers": {"X-Api-Key": ["key-123"]}')
        for line in _events()
    ]
    assert any(TOKEN in line for line in events)

    report = parse_reports(_summary(), events, ("X-Api-Key",), SECRETS)

    dumped = report.model_dump_json()
    assert "fixture-secret" not in dumped
    assert "key-123" not in dumped
    for violation in report.violations:
        for request in violation.reproduction:
            assert request.headers.get("Authorization", "[Filtered]") == "[Filtered]"
            assert TOKEN.encode() not in (request.body or b"")


def test_a_run_on_a_users_service_sends_only_safe_methods() -> None:
    settings = local_settings(seed=3, auth_header_env="MY_TOKEN")
    command = _command("spec.json", "http://127.0.0.1:8000", settings, Path("c"), Path("r"))
    config = _config(settings)

    excluded = {command[i + 1] for i, part in enumerate(command) if part == "--exclude-method"}
    assert excluded == {"POST", "PUT", "PATCH", "DELETE", "TRACE"}
    assert "unexpected-methods = []" in config  # else coverage sends DELETE to every path
    assert command[command.index("--max-redirects") + 1] == "0"
    assert command[command.index("--rate-limit") + 1] == "600/m"
    assert command[command.index("--max-time") + 1] == "100"  # 1,000 requests at 10 a second
    assert 'Authorization = "${MY_TOKEN}"' in config  # named, never written


def test_a_sample_run_sends_every_method_without_a_budget() -> None:
    settings = sample_settings(seed=0)
    command = _command("spec.json", "http://127.0.0.1:8000", settings, Path("c"), Path("r"))

    assert "--exclude-method" not in command
    assert "--max-time" not in command
    assert "unexpected-methods" not in _config(settings)


def test_a_missing_credential_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CB_TEST_MISSING", raising=False)
    settings = local_settings(seed=0, auth_header_env="CB_TEST_MISSING")

    with pytest.raises(EngineError, match="not set"):
        SchemathesisCli().run("spec.json", "http://127.0.0.1:1", settings)


def test_a_failed_engine_run_is_an_error(tmp_path: Path) -> None:
    missing = str(tmp_path / "missing.json")

    with pytest.raises(EngineError, match="exited with"):
        SchemathesisCli().run(missing, "http://127.0.0.1:1", sample_settings(seed=0))
