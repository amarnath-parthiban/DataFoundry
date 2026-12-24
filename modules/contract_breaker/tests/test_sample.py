"""Real runs of the pinned Schemathesis against the sample service (about 10 s each)."""

import pytest
from starlette.types import Message, Receive, Scope, Send

from contract_breaker import api
from contract_breaker.application.ports import EngineReport, RunSettings
from contract_breaker.application.replay import replay_violation
from contract_breaker.application.run import local_settings, run_contract, sample_settings
from contract_breaker.domain.violation import history
from contract_breaker.evaluation.sample_service import SPEC_PATH, create_app, serve
from contract_breaker.infrastructure.network import resolve
from contract_breaker.infrastructure.repositories import InMemoryContractRunRepository
from contract_breaker.infrastructure.schemathesis_cli import SchemathesisCli
from contract_breaker.infrastructure.spec import read_spec


def test_the_clean_sample_breaks_no_check() -> None:
    run = api.run(api.in_memory(), "sample", trace_id="t")

    assert run.violations == ()
    assert run.engine_version == "4.35.0"
    assert run.requests > 500
    assert not run.cut_short


def test_one_defect_is_found_on_its_operation_and_nothing_else() -> None:
    runs = api.in_memory()

    run = api.run(runs, "sample", trace_id="t", defects=["author_without_name"])

    assert [v.key for v in run.violations] == [
        ("response_schema_conformance", "GET", "/authors/{author_id}")
    ]
    assert run.defects == ("author_without_name",)
    assert api.get_run(runs, run.id) == run
    # Its crash is one GET of an author made, and later deleted, by other scenarios, so
    # replayed after the run it does not reproduce (ADR 0017's replay spike).
    assert run.violations[0].replays_failed == 0


def test_own_checks_run_and_replay_inside_schemathesis() -> None:
    """Class 6 (ticket 303): the custom checks load in `st run` and in `st replay`."""
    run = api.run(
        api.in_memory(),
        "sample",
        trace_id="t",
        defects=["authors_list_creates_author", "author_delete_orphans_books"],
    )

    by_key = {v.key: v for v in run.violations}
    changed = by_key[("safe_method_changes_nothing", "GET", "/authors")]
    assert changed.replays_failed == api.REPLAYS  # every GET makes another visitor
    assert ("declared_invariant", "DELETE", "/authors/{author_id}") in by_key
    # The invariant names the DELETE that broke it, not the requests that saw it broken later.
    assert {path for check, _, path in by_key if check == "declared_invariant"} == {
        "/authors/{author_id}"
    }


def test_a_defect_reproduces_on_replay_against_the_same_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With a credential, which the stored crash file holds only as `[Filtered]`: replay must
    take it from the environment again, or the outcome would be inconclusive."""
    monkeypatch.setenv("CB_SAMPLE_TOKEN", "Bearer sample-secret-41")
    runs = api.in_memory()
    settings = sample_settings(seed=0).model_copy(update={"auth_header_env": "CB_SAMPLE_TOKEN"})
    with serve(create_app(frozenset({"book_title_server_error"}))) as url:
        run = run_contract(
            SchemathesisCli(),
            str(SPEC_PATH),
            url,
            settings,
            resolve=resolve,
            read_spec=read_spec,
            runs=runs,
            trace_id="t",
            defects=("book_title_server_error",),
            sample=True,
        )
        server_error = next(v for v in run.violations if v.check == "not_a_server_error")
        assert server_error.replays_failed == api.REPLAYS
        assert "sample-secret-41" not in (server_error.engine_replay or "")
        # Ticket 303's regression test and CI report are kept, the credential blanked.
        assert set(run.reports) == {"junit", "pytest"}
        assert all("sample-secret-41" not in text for text in run.reports.values())
        assert "def test_" in run.reports["pytest"]
        assert "'Authorization': '[Filtered]'" in run.reports["pytest"]
        found = api.violation_id(run.id, server_error)

        again = replay_violation(SchemathesisCli(), runs, found, url, resolve=resolve, sample=True)

    assert again.results == ("reproduced",) * api.REPLAYS
    # A fresh sample has no author: the stored POST names one the run had made, so there the
    # same reproduction does not show the defect, until the run's earlier requests are sent.
    replayed = api.replay(runs, found)
    assert replayed.reproduced == 0
    assert replayed.history_results == ("reproduced",) * api.REPLAYS


def test_a_violation_that_lost_its_state_reproduces_with_its_history() -> None:
    runs = api.in_memory()
    defect = "book_put_unknown_author_server_error"

    run = api.run(runs, "sample", trace_id="t", defects=[defect])

    found = next(v for v in run.violations if v.check == "not_a_server_error")
    assert (found.replays_failed, found.replays_failed_with_history) == (0, api.REPLAYS)
    # The author and the book it puts, and the authors whose IDs come before (2026-12-24: 6).
    assert found.shortest_history
    needed = len(found.shortest_history)
    assert needed < 10
    assert api.outcome(found) == (
        "reproduced 0/3 alone, 3/3 from a clean start with its history,"
        f" {needed} earlier requests needed"
    )
    # The defect is what fails, not the history: with it off, the same requests pass.
    document = runs.document(run.contract_sha256)
    before = history(found, runs.journal(run.id))
    assert document
    assert before
    assert found.engine_replay
    with serve(create_app()) as url:
        result = SchemathesisCli().replay(document, url, run.settings, found.engine_replay, before)
    assert result == "not_reproduced"
    # A service that answers the history otherwise is not in the run's state: undecided.
    other = [before[0].model_copy(update={"response_sha256": "0" * 64}), *before[1:]]
    with serve(create_app(frozenset({defect}))) as url:
        result = SchemathesisCli().replay(document, url, run.settings, found.engine_replay, other)
    assert result == "inconclusive"


def test_the_journal_is_what_the_service_received() -> None:
    """The own checks' extra requests included: Schemathesis's report leaves them out, and a
    repeated DELETE changes the service (roadmap item S2.1)."""
    sample = create_app(frozenset({"book_delete_repeated_removes_another"}))
    received: list[tuple[str, str, bytes, int]] = []

    async def recording(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await sample(scope, receive, send)
            return
        messages = [await receive()]  # whole, as the sample refuses some requests unread
        while messages[-1].get("more_body"):
            messages.append(await receive())
        body = b"".join(message.get("body", b"") for message in messages)
        target = scope["raw_path"] + (
            b"?" + scope["query_string"] if scope["query_string"] else b""
        )

        async def replayed() -> Message:
            return messages.pop(0) if messages else await receive()

        async def answered(message: Message) -> None:
            if message["type"] == "http.response.start":
                received.append((scope["method"], target.decode(), body, message["status"]))
            await send(message)

        await sample(scope, replayed, answered)

    runs = InMemoryContractRunRepository()
    ended: list[int] = []

    class Engine(SchemathesisCli):
        def run(self, document: str, base_url: str, settings: RunSettings) -> EngineReport:
            report = super().run(document, base_url, settings)
            ended.append(len(received))  # the replays that follow are not the run's
            return report

    with serve(recording) as url:
        run = run_contract(
            Engine(),
            str(SPEC_PATH),
            url,
            sample_settings(seed=0),
            resolve=resolve,
            read_spec=read_spec,
            runs=runs,
            trace_id="t",
            sample=True,
        )

    journal = runs.journal(run.id)
    probe, *sent = received[: ended[0]]
    assert probe[1].startswith("/schemathesis-probe")  # the engine's own, which it reports nowhere
    kept = [
        (e.request.method, e.request.url.removeprefix(url), e.request.body or b"", e.status_code)
        for e in journal
    ]
    assert kept == sent
    assert {e.request.method for e in journal if e.sent_by == "own_check"} >= {"PUT", "DELETE"}
    assert run.violations
    assert all(v.failed_at is not None for v in run.violations)


def test_a_users_service_receives_no_unsafe_method() -> None:
    """Counted by the service itself, not from the engine's own report."""
    sample = create_app(frozenset())
    methods: set[str] = set()

    async def counting(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            methods.add(scope["method"])
        await sample(scope, receive, send)

    with serve(counting) as url:
        run_contract(
            SchemathesisCli(),
            str(SPEC_PATH),
            url,
            local_settings(seed=0, rate_per_s=1000, max_time_s=20),
            resolve=resolve,
            read_spec=read_spec,
            runs=InMemoryContractRunRepository(),
            trace_id="t",
        )

    assert "GET" in methods
    assert methods <= {"GET", "HEAD", "OPTIONS"}
