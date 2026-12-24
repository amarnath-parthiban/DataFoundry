"""Target safety (ticket 310), deduplication (ticket 303) and the run use case."""

import hashlib
from collections.abc import Sequence
from contextlib import nullcontext
from itertools import count
from uuid import UUID, uuid4

import pytest

from contract_breaker.application.ports import ContractRun, EngineReport, ReplayResult, RunSettings
from contract_breaker.application.replay import (
    SHORTEN_LIMIT_S,
    ReplayError,
    replay_results,
    replay_violation,
    shortest_history,
)
from contract_breaker.application.run import local_settings, run_contract, sample_settings
from contract_breaker.domain.target import TargetError, pinned_loopback
from contract_breaker.domain.violation import (
    REPLAYS,
    JournalEntry,
    RecordedRequest,
    ResponseSummary,
    Violation,
    distinct,
    headline,
    history,
    scrub,
    violation_id,
)
from contract_breaker.infrastructure.repositories import InMemoryContractRunRepository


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


def _violation(
    steps: int,
    body: bytes = b"",
    check: str = "not_a_server_error",
    replay: str | None = None,
    method: str = "POST",
) -> Violation:
    request = RecordedRequest(method=method, url="http://127.0.0.1/books", headers={}, body=body)
    return Violation(
        check=check,
        code="ST101",
        method=method,
        path="/books",
        message="Server error",
        reproduction=(request,) * steps,
        response=ResponseSummary(status_code=500, content_type=None),
        engine_replay=replay,
    )


def test_distinct_keeps_the_shortest_reproduction_per_check_and_operation() -> None:
    long, short, big = _violation(3), _violation(1, b"{}"), _violation(1, b'{"a": 1}')
    other = _violation(2, check="status_code_conformance")

    assert distinct([long, big, short, other]) == (short, other)
    replayable = _violation(3, replay="{}")
    assert distinct([short, replayable]) == (replayable,)  # one that can be replayed comes first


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


DOCUMENT = '{"openapi": "3.1.0"}'


class FakeEngine:
    def __init__(self, *results: ReplayResult) -> None:
        self.calls: list[tuple[str, str, RunSettings]] = []
        self.replays: list[tuple[str, str]] = []
        self.histories: list[tuple[JournalEntry, ...]] = []
        self.results = list(results or ("reproduced", "not_reproduced", "reproduced"))

    def run(self, document: str, base_url: str, settings: RunSettings) -> EngineReport:
        self.calls.append((document, base_url, settings))
        return EngineReport(
            engine_version="4.35.0",
            stop_reason="max_time",
            requests=7,
            elapsed_s=1.5,
            violations=(
                _violation(2, method="GET"),
                _violation(1, replay='{"case_id": "a"}', method="GET"),
            ),
        )

    def replay(
        self,
        document: str,
        base_url: str,
        settings: RunSettings,
        engine_replay: str,
        history: Sequence[JournalEntry] = (),
        *,
        exact: bool = True,
    ) -> ReplayResult:
        self.replays.append((document, base_url))
        self.histories.append(tuple(history))
        return self.results[(len(self.replays) - 1) % len(self.results)]


def _loopback(host: str) -> Sequence[str]:
    return ["127.0.0.1"] if host in ("localhost", "127.0.0.1") else ["10.1.2.3"]


def _run(
    spec: str,
    settings: RunSettings,
    engine: FakeEngine | None = None,
    runs: InMemoryContractRunRepository | None = None,
    read: list[str] | None = None,
) -> ContractRun:
    def read_spec(location: str) -> str:
        if read is not None:
            read.append(location)
        return DOCUMENT

    return run_contract(
        engine or FakeEngine(),
        spec,
        "http://localhost:9000",
        settings,
        resolve=_loopback,
        read_spec=read_spec,
        runs=runs or InMemoryContractRunRepository(),
        trace_id="t-1",
    )


def test_a_run_pins_its_urls_and_keeps_one_violation_per_key() -> None:
    engine, read = FakeEngine(), list[str]()

    run = _run("http://localhost:9000/openapi.json", local_settings(seed=1), engine, read=read)

    assert read == ["http://127.0.0.1:9000/openapi.json"]
    assert engine.calls[0][:2] == (DOCUMENT, "http://127.0.0.1:9000")
    assert run.target == "local"
    assert run.cut_short
    assert len(run.violations) == 1
    assert len(run.violations[0].reproduction) == 1


def test_each_violation_is_replayed_three_times_right_after_the_run() -> None:
    engine = FakeEngine()

    run = _run("spec.json", local_settings(seed=1), engine)

    assert engine.replays == [(DOCUMENT, "http://127.0.0.1:9000")] * REPLAYS
    assert run.violations[0].replays_failed == 2  # reproduced, not, reproduced


def _entry(method: str, name: str) -> JournalEntry:
    return JournalEntry(
        sent_by="engine",
        request=RecordedRequest(
            method=method, url=f"http://127.0.0.1/{name}", headers={}, body=None
        ),
        status_code=200,
        response_sha256="a",
    )


def test_history_is_what_came_before_the_reproduction() -> None:
    first, made, between, failing = (_entry("GET", name) for name in ("a", "b", "c", "d"))
    journal = [first, made, between, failing]
    alone = _violation(1).model_copy(update={"reproduction": (failing.request,), "failed_at": 4})
    chain = alone.model_copy(update={"reproduction": (made.request, failing.request)})

    assert history(alone, journal) == [first, made, between]
    assert history(chain, journal) == [first]  # the reproduction sends `made` itself
    assert history(alone.model_copy(update={"failed_at": 1}), [failing]) == []
    # Cut short, stored before the journal, or a step it does not hold: no history to send.
    assert history(alone, journal[:3]) is None
    assert history(alone.model_copy(update={"failed_at": None}), journal) is None
    assert history(chain, [first, between, between, failing]) is None


class StatefulEngine(FakeEngine):
    """The failure shows only after every request in `needs`, at most `times` times."""

    def __init__(self, needs: Sequence[str], times: int = 1_000) -> None:
        super().__init__()
        self.needs, self.times = needs, times

    def replay(
        self,
        document: str,
        base_url: str,
        settings: RunSettings,
        engine_replay: str,
        history: Sequence[JournalEntry] = (),
        *,
        exact: bool = True,
    ) -> ReplayResult:
        assert not exact  # a part of the history gets other answers than the run did
        self.histories.append(tuple(history))
        sent = [entry.request.url.rsplit("/", 1)[1] for entry in history]
        if self.times and all(name in sent for name in self.needs):
            self.times -= 1
            return "reproduced"
        return "not_reproduced"


def _shortest(engine: FakeEngine, seconds_a_look: float = 0.0) -> tuple[int, ...] | None:
    """Of 40 requests: every fourth one a POST, the others reads."""
    journal = [_entry("GET" if at % 4 else "POST", f"r{at}") for at in range(1, 41)]
    failing = _entry("GET", "failing")
    violation = _violation(1, replay="{}").model_copy(
        update={"reproduction": (failing.request,), "failed_at": 41}
    )
    ticks = count(step=seconds_a_look)
    return shortest_history(
        engine,
        DOCUMENT,
        sample_settings(seed=0),
        violation,
        [*journal, failing],
        lambda: nullcontext("http://127.0.0.1:1"),
        clock=lambda: next(ticks),
    )


def test_the_shortest_history_keeps_only_what_the_failure_needs() -> None:
    assert _shortest(StatefulEngine(["r8", "r36"])) == (8, 36)
    assert _shortest(StatefulEngine(["r8", "r9"])) == (8, 9)  # a read can matter too
    assert _shortest(StatefulEngine([])) == ()  # a service started anew is enough


def test_a_search_out_of_time_keeps_what_it_has_proved() -> None:
    engine = StatefulEngine(["r8"])
    found = _shortest(engine, seconds_a_look=SHORTEN_LIMIT_S / 3)
    assert found is not None
    assert 8 in found
    assert 1 < len(found) <= 10  # not down to one, and already without the reads
    assert [len(sent) for sent in engine.histories[-3:]] == [len(found)] * 3


def test_a_history_that_does_not_hold_up_is_not_reported() -> None:
    assert _shortest(StatefulEngine(["r8"], times=3)) is None


def test_only_the_sample_service_is_started_afresh() -> None:
    with pytest.raises(ValueError, match="sample"):
        run_contract(
            FakeEngine(),
            "spec.json",
            "http://localhost:9000",
            local_settings(seed=1),
            resolve=_loopback,
            read_spec=lambda _: DOCUMENT,
            runs=InMemoryContractRunRepository(),
            trace_id="t-1",
            fresh=lambda: nullcontext("http://127.0.0.1:1"),
        )


def _stored(engine: FakeEngine | None = None) -> tuple[InMemoryContractRunRepository, UUID]:
    runs = InMemoryContractRunRepository()
    run = _run("spec.json", local_settings(seed=1), engine, runs=runs)
    return runs, violation_id(run.id, run.violations[0])


def test_a_stored_violation_is_replayed_against_its_service() -> None:
    runs, found = _stored()
    engine = FakeEngine("reproduced")

    report = replay_violation(
        engine, runs, found, "http://localhost:9000", resolve=_loopback, sample=False
    )

    assert report.contract_violation_id == found
    assert report.reproduced == REPLAYS
    assert engine.replays == [(DOCUMENT, "http://127.0.0.1:9000")] * REPLAYS


def test_a_replay_goes_only_where_the_run_went() -> None:
    runs, found = _stored()

    with pytest.raises(TargetError, match="local"):
        replay_violation(
            FakeEngine(), runs, found, "http://localhost:1", resolve=_loopback, sample=True
        )
    with pytest.raises(TargetError):
        replay_violation(
            FakeEngine(), runs, found, "http://example.com", resolve=_loopback, sample=False
        )
    with pytest.raises(ReplayError, match="No Violation"):
        replay_violation(
            FakeEngine(), runs, uuid4(), "http://localhost:1", resolve=_loopback, sample=False
        )


def test_an_unsafe_or_unreplayable_violation_is_not_replayed() -> None:
    settings = local_settings(seed=0)
    with pytest.raises(TargetError, match="GET, HEAD and OPTIONS"):
        replay_results(
            FakeEngine(),
            DOCUMENT,
            "http://127.0.0.1:1",
            settings,
            _violation(1, replay="{}", method="DELETE"),
        )
    with pytest.raises(ReplayError, match="no replay file"):
        replay_results(FakeEngine(), DOCUMENT, "http://127.0.0.1:1", settings, _violation(1))


def test_a_run_is_stored_with_the_contract_it_tested() -> None:
    runs = InMemoryContractRunRepository()

    run = _run("spec.json", local_settings(seed=1), runs=runs)

    assert runs.get(run.id) == run
    assert runs.document(run.contract_sha256) == DOCUMENT
    assert run.contract_sha256 == hashlib.sha256(DOCUMENT.encode()).hexdigest()
    with pytest.raises(ValueError, match="already exists"):
        runs.add(run, DOCUMENT)


def test_a_spec_file_is_not_resolved() -> None:
    read: list[str] = []

    _run(r"C:\specs\openapi.json", local_settings(seed=1), read=read)

    assert read == [r"C:\specs\openapi.json"]


def test_destructive_methods_go_to_the_sample_only() -> None:
    with pytest.raises(TargetError, match="sample"):
        _run("spec.json", sample_settings(seed=0))


def test_a_remote_spec_url_is_refused() -> None:
    read: list[str] = []

    with pytest.raises(TargetError):
        _run("http://specs.example/openapi.json", local_settings(seed=0), read=read)

    assert read == []


def test_budgets_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        local_settings(seed=0, rate_per_s=0)
