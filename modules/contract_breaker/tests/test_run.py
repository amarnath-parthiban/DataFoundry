"""Target safety (ticket 310), deduplication (ticket 303) and the run use case."""

from collections.abc import Sequence

import pytest

from contract_breaker.application.ports import EngineReport, RunSettings
from contract_breaker.application.run import local_settings, run_contract, sample_settings
from contract_breaker.domain.target import TargetError, pinned_loopback
from contract_breaker.domain.violation import (
    RecordedRequest,
    ResponseSummary,
    Violation,
    distinct,
    headline,
    scrub,
)


def test_a_loopback_name_is_pinned_to_its_address() -> None:
    assert (
        pinned_loopback("http://localhost:8000/api", ["127.0.0.1"]) == "http://127.0.0.1:8000/api"
    )
    assert pinned_loopback("http://localhost/x?q=1", ["::1", "127.0.0.1"]) == "http://[::1]/x?q=1"


@pytest.mark.parametrize(
    ("url", "addresses"),
    [
        ("http://example.com", ["93.184.215.14"]),
        ("http://rebind.test", ["127.0.0.1", "10.0.0.5"]),  # one outside address is enough
        ("http://nowhere.test", []),
        ("ftp://localhost", ["127.0.0.1"]),
        ("http://169.254.169.254/latest", ["169.254.169.254"]),
    ],
)
def test_anything_off_this_machine_is_refused(url: str, addresses: list[str]) -> None:
    with pytest.raises(TargetError):
        pinned_loopback(url, addresses)


def _violation(steps: int, body: bytes = b"", check: str = "not_a_server_error") -> Violation:
    request = RecordedRequest(method="POST", url="http://127.0.0.1/books", headers={}, body=body)
    return Violation(
        check=check,
        code="ST101",
        method="POST",
        path="/books",
        message="Server error",
        reproduction=(request,) * steps,
        response=ResponseSummary(status_code=500, content_type=None),
    )


def test_distinct_keeps_the_shortest_reproduction_per_check_and_operation() -> None:
    long, short, big = _violation(3), _violation(1, b"{}"), _violation(1, b'{"a": 1}')
    other = _violation(2, check="status_code_conformance")

    assert distinct([long, big, short, other]) == (short, other)


def test_headline_drops_the_quoted_response() -> None:
    message = '"name" is a required property\n\nValue:\n\n    {"id": 1}'

    assert headline(message) == '"name" is a required property'
    assert len(headline("x" * 5000)) == 1024


def test_scrub_filters_credential_and_listed_headers() -> None:
    request = RecordedRequest(
        method="GET",
        url="http://127.0.0.1/a?token=s3cret",
        headers={"Cookie": "a=b", "X-Key": "k", "Accept": "s3cret"},
        body=b'{"t": "s3cret"}',
    )

    clean = scrub(request, ["x-key"], ["s3cret"])

    assert clean.headers == {"Cookie": "[Filtered]", "X-Key": "[Filtered]", "Accept": "[Filtered]"}
    assert "s3cret" not in clean.url
    assert clean.body == b'{"t": "[Filtered]"}'


class FakeEngine:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, RunSettings]] = []

    def run(self, spec: str, base_url: str, settings: RunSettings) -> EngineReport:
        self.calls.append((spec, base_url, settings))
        return EngineReport(
            engine_version="4.35.0",
            stop_reason="max_time",
            requests=7,
            elapsed_s=1.5,
            violations=(_violation(2), _violation(1)),
        )


def _loopback(host: str) -> Sequence[str]:
    return ["127.0.0.1"] if host in ("localhost", "127.0.0.1") else ["10.1.2.3"]


def test_a_run_pins_its_urls_and_keeps_one_violation_per_key() -> None:
    engine = FakeEngine()

    run = run_contract(
        engine,
        "http://localhost:9000/openapi.json",
        "http://localhost:9000",
        local_settings(seed=1),
        resolve=_loopback,
        trace_id="t-1",
    )

    assert engine.calls[0][:2] == ("http://127.0.0.1:9000/openapi.json", "http://127.0.0.1:9000")
    assert run.target == "local"
    assert run.cut_short
    assert len(run.violations) == 1
    assert len(run.violations[0].reproduction) == 1


def test_a_spec_file_is_not_resolved() -> None:
    engine = FakeEngine()

    run_contract(
        engine,
        r"C:\specs\openapi.json",
        "http://127.0.0.1:9000",
        local_settings(seed=1),
        resolve=_loopback,
        trace_id="t",
    )

    assert engine.calls[0][0] == r"C:\specs\openapi.json"


def test_destructive_methods_go_to_the_sample_only() -> None:
    with pytest.raises(TargetError, match="sample"):
        run_contract(
            FakeEngine(),
            "spec.json",
            "http://127.0.0.1:9000",
            sample_settings(seed=0),
            resolve=_loopback,
            trace_id="t",
        )


def test_a_remote_spec_url_is_refused() -> None:
    with pytest.raises(TargetError):
        run_contract(
            FakeEngine(),
            "http://specs.example/openapi.json",
            "http://127.0.0.1:9000",
            local_settings(seed=0),
            resolve=_loopback,
            trace_id="t",
        )


def test_budgets_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        local_settings(seed=0, rate_per_s=0)
