"""The adapter: its command, its config, and its parser on reports and crash files recorded from
the pinned Schemathesis (ADR 0017: the module is accepted once this passes)."""

import base64
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

from contract_breaker.application.ports import RunSettings
from contract_breaker.application.run import local_settings, sample_settings
from contract_breaker.domain.violation import JournalEntry, RecordedRequest, distinct
from contract_breaker.infrastructure import schemathesis_cli
from contract_breaker.infrastructure.schemathesis_cli import (
    EngineError,
    SchemathesisCli,
    _call,
    _command,
    _config,
    kept_reports,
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


def _own_request(timestamp: float, headers: dict[str, list[str]] | None = None) -> str:
    """A line of the own checks' request log."""
    return json.dumps(
        {
            "sent_by": "own_check",
            "timestamp": timestamp,
            "request": {
                "method": "GET",
                "uri": "http://127.0.0.1:9000/authors",
                "headers": headers or {},
                "body": None,
            },
            "response": {"status_code": 200, "content": {"$base64": ""}},
        }
    )


def _crashes() -> list[dict[str, Any]]:
    crashes: list[dict[str, Any]] = json.loads(
        (FIXTURES / "st_4.35.0_crashes.json").read_text(encoding="utf-8")
    )
    return crashes


def test_the_recorded_report_parses_to_one_violation_per_check_and_operation() -> None:
    report = parse_reports(_summary(), _events(), (), SECRETS, _crashes())

    assert report.engine_version == "4.35.0"
    assert report.stop_reason == "completed"
    found = distinct(report.violations)
    assert {v.key for v in found} == {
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
    assert all(v.engine_replay is not None for v in found)  # each kept the case of its crash file


def test_a_violation_keeps_its_request_and_no_response_body() -> None:
    report = parse_reports(_summary(), _events(), (), SECRETS, _crashes())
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
    crash = json.loads(schema.engine_replay or "")
    assert crash["code_sample"] == ""
    for step in crash["sequence"]:
        assert step["response"]["body"] == ""
        assert step["response"]["headers"] == {}
        assert all("Value:" not in check["message"] for check in step["checks"])


def test_the_journal_holds_every_request_in_order_and_where_each_failure_is() -> None:
    interactions = [
        one
        for line in _events()
        for one in json.loads(line)
        .get("ScenarioFinished", {})
        .get("recorder", {})
        .get("interactions", {})
        .values()
    ]
    # An own check's request, sent between the first two.
    own = _own_request((interactions[0]["timestamp"] + interactions[1]["timestamp"]) / 2)

    report = parse_reports(_summary(), _events(), (), SECRETS, _crashes(), [own])

    assert len(report.journal) == len(interactions) + 1 == report.requests + 1
    assert [e.sent_by for e in report.journal[:3]] == ["engine", "own_check", "engine"]
    assert not report.journal_truncated
    first = report.journal[0]
    body = base64.b64decode(interactions[0]["response"]["content"]["$base64"])
    assert first.response_sha256 == hashlib.sha256(body).hexdigest()
    for violation in report.violations:
        assert violation.failed_at is not None
        entry = report.journal[violation.failed_at - 1]
        assert entry.request == violation.reproduction[-1]
        assert entry.status_code == violation.response.status_code


@pytest.mark.parametrize(
    ("limit", "value"), [("MAX_JOURNAL_REQUESTS", 5), ("MAX_JOURNAL_BYTES", 1500)]
)
def test_a_journal_past_its_limit_keeps_a_prefix_and_says_so(
    monkeypatch: pytest.MonkeyPatch, limit: str, value: int
) -> None:
    whole = parse_reports(_summary(), _events(), (), SECRETS)
    monkeypatch.setattr(schemathesis_cli, limit, value)

    cut = parse_reports(_summary(), _events(), (), SECRETS)

    assert cut.journal_truncated
    assert 0 < len(cut.journal) < len(whole.journal)
    assert cut.journal == whole.journal[: len(cut.journal)]
    assert len(cut.violations) == len(whole.violations)  # the failures are all still there
    assert {v.failed_at for v in cut.violations if (v.failed_at or 0) > len(cut.journal)} == set()
    assert None in {v.failed_at for v in cut.violations}


def test_no_credential_survives_parsing() -> None:
    """The recording holds the raw token, as Schemathesis's own masking is off; add it
    everywhere else it could be, and check the filter removes it."""
    secret_body = base64.b64encode(json.dumps({"title": TOKEN}).encode()).decode()
    events = [
        re.sub(r'"\$base64": "[^"]*"', f'"$base64": "{secret_body}"', line, count=1)
        .replace('"uri": "http://', f'"uri": "http://user:{SECRETS[1]}@')
        .replace('"headers": {}', '"headers": {"X-Api-Key": ["key-123"]}')
        for line in _events()
    ]
    crashes = [
        {
            **crash,
            "sequence": [
                {
                    **step,
                    "url": f"{step['url']}?token={SECRETS[1]}",
                    "headers": {**step["headers"], "x-api-key": "key-123"},
                }
                for step in crash["sequence"]
            ],
        }
        for crash in _crashes()
    ]
    assert any(TOKEN in line for line in events)
    assert TOKEN in json.dumps(crashes)

    own = _own_request(0.0, headers={"Authorization": [TOKEN], "X-Api-Key": ["key-123"]})

    report = parse_reports(_summary(), events, ("X-Api-Key",), SECRETS, crashes, [own])

    assert report.journal[0].sent_by == "own_check"
    assert all(TOKEN.encode() not in (e.request.body or b"") for e in report.journal)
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
    config = _config(settings, Path("cache"))

    excluded = {command[i + 1] for i, part in enumerate(command) if part == "--exclude-method"}
    assert excluded == {"POST", "PUT", "PATCH", "DELETE", "TRACE"}
    assert "unexpected-methods = []" in config  # else coverage sends DELETE to every path
    assert command[command.index("--max-redirects") + 1] == "0"
    assert command[command.index("--rate-limit") + 1] == "600/m"
    assert command[command.index("--max-time") + 1] == "100"  # 1,000 requests at 10 a second
    assert 'Authorization = "${MY_TOKEN}"' in config  # named, never written
    # In the file as well, so `st replay`, which has no such flags, keeps them too.
    assert config.startswith('max-redirects = 0\nrate-limit = "600/m"\n')


def test_a_sample_run_sends_every_method_without_a_budget() -> None:
    settings = sample_settings(seed=0)
    command = _command("spec.json", "http://127.0.0.1:8000", settings, Path("c"), Path("r"))

    assert "--exclude-method" not in command
    assert "--max-time" not in command
    assert "unexpected-methods" not in _config(settings, Path("cache"))


def test_a_missing_credential_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CB_TEST_MISSING", raising=False)
    settings = local_settings(seed=0, auth_header_env="CB_TEST_MISSING")

    with pytest.raises(EngineError, match="not set"):
        SchemathesisCli().run("spec.json", "http://127.0.0.1:1", settings)


def test_the_subprocess_gets_the_credential_and_nothing_else_of_the_shell(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CB_TEST_TOKEN", TOKEN)
    monkeypatch.setenv("CB_TEST_UNRELATED", "marked")
    monkeypatch.setenv("HTTP_PROXY", "http://192.0.2.1:3128")
    print_environment = "import json, os; print(json.dumps(dict(os.environ)))"

    def child(settings: RunSettings) -> dict[str, str]:
        done = _call([sys.executable, "-c", print_environment], tmp_path, 60, settings)
        environment: dict[str, str] = json.loads(done.stdout)
        return environment

    chosen = child(local_settings(seed=0, auth_header_env="CB_TEST_TOKEN"))
    assert chosen["CB_TEST_TOKEN"] == TOKEN
    assert chosen["NO_PROXY"] == "*"
    assert not {"CB_TEST_UNRELATED", "HTTP_PROXY"} & set(chosen)
    assert "CB_TEST_TOKEN" not in child(local_settings(seed=0))  # set, but not chosen


def test_a_failure_whose_request_got_no_response_is_dropped() -> None:
    # Schemathesis records no response when the request itself failed (seen in `contract eval`).
    lines = []
    for line in _events():
        event = json.loads(line)
        finished = event.get("ScenarioFinished", {})
        for interaction in finished.get("recorder", {}).get("interactions", {}).values():
            interaction.pop("response", None)
        lines.append(json.dumps(event))

    report = parse_reports(_summary(), lines, (), SECRETS, _crashes())

    assert report.violations == ()
    whole = parse_reports(_summary(), _events(), (), SECRETS, _crashes())
    assert (whole.dropped, report.dropped) == (0, len(whole.violations))  # none lost silently
    assert {e.status_code for e in report.journal} == {None}  # still sent, so still kept


def test_kept_reports_blank_the_secret_however_it_is_quoted(tmp_path: Path) -> None:
    secret = "Bearer a'b\\c&d"  # noqa: S105 - made up, with characters each format escapes
    (tmp_path / "junit-1.xml").write_text(
        "<failure>curl -H 'Authorization: Bearer a&apos;b\\c&amp;d' [200] OK: `{\"id\": 1}`"
        "</failure>",
        encoding="utf-8",
    )
    (tmp_path / "test_schemathesis_1.py").write_text(
        f"headers={ {'Authorization': secret}!r}\nassert response.json() == {{'id': 1}}\n",
        encoding="utf-8",
    )
    (tmp_path / "json-1.json").write_text("{}", encoding="utf-8")  # not kept

    kept = kept_reports(tmp_path, [secret, secret.split(" ", 1)[1]])

    assert set(kept) == {"junit", "pytest"}
    assert "a&apos;b" not in kept["junit"]
    assert "'Authorization: [Filtered]'" in kept["junit"]
    assert "a'b" not in kept["pytest"]  # a Python literal: the backslash doubled
    assert "'Authorization': \"[Filtered]\"" in kept["pytest"]
    assert '{"id": 1}' in kept["junit"]  # response bodies stay (ticket 309)
    assert "assert response.json() == {'id': 1}" in kept["pytest"]


def test_a_failed_engine_run_is_an_error() -> None:
    with pytest.raises(EngineError, match="exited with"):
        SchemathesisCli().run("{not openapi", "http://127.0.0.1:1", sample_settings(seed=0))


def test_an_unsafe_step_is_never_replayed_to_a_users_service() -> None:
    delete = next(c for c in _crashes() if c["method"] == "DELETE")

    with pytest.raises(EngineError, match="GET, HEAD and OPTIONS"):
        SchemathesisCli().replay(
            "{}", "http://127.0.0.1:1", local_settings(seed=0), json.dumps(delete)
        )
    get = delete | {"sequence": [step | {"method": "GET"} for step in delete["sequence"]]}
    request = RecordedRequest(method="POST", url="http://127.0.0.1:1/a", headers={}, body=None)
    entry = JournalEntry(sent_by="engine", request=request, status_code=201, response_sha256="a")
    with pytest.raises(EngineError, match="GET, HEAD and OPTIONS"):
        SchemathesisCli().replay(
            "{}", "http://127.0.0.1:1", local_settings(seed=0), json.dumps(get), [entry]
        )
