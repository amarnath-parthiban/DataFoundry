"""The HTTP API through FastAPI's TestClient, and the built page over it in a browser, both with
in-memory app state."""

import base64
import re
import sqlite3
import threading
import time
import uuid
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, NamedTuple

import duckdb
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from playwright.sync_api import Browser, Locator, Page, Route, expect, sync_playwright

from contract_breaker import api as contract
from data_mirage import api as mirage
from datafoundry_api import server
from intent_compiler import api as intent
from pipeline_autopsy import api as autopsy
from schema_archaeologist import api

PAGE = Path(__file__).parent / "page"  # stands in for apps/web/dist


def _token(client: TestClient) -> str:
    found = re.search(r'<meta name="csrf-token" content="([^"]+)" />', client.get("/").text)
    assert found is not None
    return found.group(1)


class State:
    def __init__(self) -> None:
        self.adapters = api.in_memory()
        self.datasets = mirage.in_memory()
        self.store = autopsy.in_memory()
        self.intents = intent.in_memory()
        self.contracts = contract.in_memory()


@pytest.fixture
def state() -> State:
    return State()


def _app(state: State, web: Path | None = None) -> FastAPI:
    return server.create_app(
        state.adapters, state.datasets, state.store, state.intents, state.contracts, web
    )


def _client(
    state: State,
    peer: str = "127.0.0.1",
    base_url: str = "http://127.0.0.1:8000",
    raise_server_exceptions: bool = True,
) -> TestClient:
    return TestClient(
        _app(state, PAGE),
        base_url=base_url,
        client=(peer, 50000),
        raise_server_exceptions=raise_server_exceptions,
    )


@pytest.fixture
def client(state: State) -> TestClient:
    return _client(state)


@pytest.fixture
def run_id(state: State, tmp_path: Path) -> uuid.UUID:
    """A run of a source with 9 owners, 30 pets and 60 visits. `visit` has no Key, and its link to
    a pet scores just too low to be selected."""
    path = tmp_path / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE owner (owner_id INTEGER PRIMARY KEY, name TEXT)")
        connection.execute(
            "CREATE TABLE pet (pet_id INTEGER PRIMARY KEY,"
            " owner_id INTEGER REFERENCES owner (owner_id))"
        )
        connection.executemany("INSERT INTO owner VALUES (?, ?)", [(i, f"o{i}") for i in range(9)])
        connection.execute("CREATE TABLE visit (pet_ref INTEGER, minutes INTEGER)")
        connection.executemany("INSERT INTO pet VALUES (?, ?)", [(i, i % 9) for i in range(30)])
        visits = [(i % 11, 10 + i % 3) for i in range(60)]
        connection.executemany("INSERT INTO visit VALUES (?, ?)", visits)
    connection.close()
    source = api.add_source(state.adapters, name="shop", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(state.adapters, source, None)
    return api.analyze(state.adapters, source, None, trace_id=uuid.uuid4().hex).id


def _dataset(state: State, run_id: uuid.UUID, out: Path) -> str:
    generation = mirage.generate(
        state.adapters,
        run_id,
        datasets=state.datasets,
        password_of=lambda name: None,
        trace_id=uuid.uuid4().hex,
        out=out,
    )
    return str(generation.dataset.id)


def test_a_production_source_is_listed_as_one_and_its_records_stay_readable(
    state: State, client: TestClient, run_id: uuid.UUID
) -> None:
    api.mark_source(state.adapters, "shop", production=True)
    assert [(s["name"], s["production"]) for s in client.get("/api/sources").json()] == [
        ("shop", True)
    ]
    assert client.get(f"/api/runs/{run_id}").status_code == 200
    assert client.get("/api/snapshots", params={"source": "shop"}).status_code == 200


def test_lists_and_reports_are_the_cli_rows_and_report_json(
    state: State, client: TestClient, run_id: uuid.UUID, tmp_path: Path
) -> None:
    api.add_source(
        state.adapters, name="pg", url="postgresql://reader@127.0.0.1/db?sslmode=require"
    )
    sources = client.get("/api/sources").json()
    assert [(s["name"], s["url"]) for s in sources] == [
        ("pg", "postgresql://reader@127.0.0.1/db"),
        ("shop", sources[1]["url"]),
    ]
    assert [s["production"] for s in sources] == [False, False]
    (snapshot,) = client.get("/api/snapshots", params={"source": "shop"}).json()
    assert (snapshot["assets"], snapshot["unchanged"]) == (3, False)
    (run,) = client.get("/api/runs").json()
    assert (run["id"], run["source"], run["status"]) == (str(run_id), "shop", "completed")
    assert client.get("/api/runs", params={"source": "pg"}).json() == []

    report = client.get(f"/api/runs/{run_id}").json()
    built = api.build_report(state.adapters, run_id)
    assert report == built.model_dump(mode="json")
    assert report["source_name"] == "shop"

    dataset_id = _dataset(state, run_id, tmp_path / "copy.sqlite")
    assert [d["id"] for d in client.get("/api/datasets").json()] == [dataset_id]
    assert client.get("/api/datasets", params={"run": str(uuid.uuid4())}).json() == []
    assert client.get(f"/api/datasets/{dataset_id}").json()["id"] == dataset_id


def test_a_run_diff_is_the_diff_json(
    state: State, client: TestClient, run_id: uuid.UUID, tmp_path: Path
) -> None:
    source = api.get_source(state.adapters, "shop")
    api.take_snapshot(state.adapters, source, None)
    later = api.analyze(state.adapters, source, None, trace_id=uuid.uuid4().hex).id
    diff = client.get(f"/api/runs/{run_id}/diff/{later}")
    assert diff.status_code == 200
    assert diff.json() == api.diff_runs(state.adapters, run_id, later).model_dump(mode="json")
    assert diff.json()["claims"]["added"] == []  # the same source, analyzed again

    other_path = tmp_path / "other.db"
    sqlite3.connect(other_path).close()
    other = api.add_source(state.adapters, name="other", url=f"sqlite:///{other_path.as_posix()}")
    api.take_snapshot(state.adapters, other, None)
    elsewhere = api.analyze(state.adapters, other, None, trace_id=uuid.uuid4().hex).id
    refused = client.get(f"/api/runs/{run_id}/diff/{elsewhere}")
    assert refused.status_code == 404
    assert "different sources" in refused.json()["detail"]
    assert client.get(f"/api/runs/{run_id}/diff/{uuid.uuid4()}").status_code == 404
    assert client.get(f"/api/runs/{run_id}/diff/not-a-uuid").status_code == 422


def test_an_export_is_the_cli_text_and_never_touches_a_database(
    state: State, client: TestClient, run_id: uuid.UUID
) -> None:
    exported = api.export_run(state.adapters, run_id)
    for name in ("sql", "dbml", "mermaid"):
        found = client.get(f"/api/runs/{run_id}/export", params={"format": name}).json()
        assert found["format"] == name
        assert found["text"] == api.render(exported, api.ExportFormat(name))
    assert client.get(f"/api/runs/{run_id}/export").json()["format"] == "sql"
    confident = client.get(f"/api/runs/{run_id}/export", params={"min_confidence": 0.0}).json()
    expected = api.render(
        api.export_run(state.adapters, run_id, min_confidence=0.0), api.ExportFormat.SQL
    )
    assert confident["text"] == expected
    for wrong in ({"format": "xml"}, {"min_confidence": 2}, {"validate": "postgresql://x"}):
        answer = client.get(f"/api/runs/{run_id}/export", params=wrong)
        assert answer.status_code == (200 if "validate" in wrong else 422)
    assert client.get(f"/api/runs/{uuid.uuid4()}/export").status_code == 404


def test_investigation_report_is_the_stored_report(
    state: State, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = uuid.uuid4()

    class Report:
        def model_dump_json(self) -> str:
            return '{"investigation": {"id": "x"}}'

    def build_report(store: autopsy.Store, investigation_id: uuid.UUID) -> Report:
        assert (store, investigation_id) == (state.store, found)
        return Report()

    assert client.get(f"/api/investigations/{found}").status_code == 404
    monkeypatch.setattr(autopsy, "build_report", build_report)
    assert client.get(f"/api/investigations/{found}").json() == {"investigation": {"id": "x"}}


def _investigation(day: int) -> autopsy.Investigation:
    return autopsy.Investigation(
        id=uuid.uuid4(),
        workflow_run_id=uuid.uuid4(),  # not stored: its Workflow is unknown
        healthy_run_ids=(),
        created_at=datetime(2026, 12, day, tzinfo=UTC),
        trace_id="a" * 32,
        algorithm_version="2",
        config=autopsy.InvestigationConfig(),
        suspects=(),
    )


def test_investigations_are_listed_newest_first(state: State, client: TestClient) -> None:
    assert client.get("/api/investigations").json() == []
    older, newer = _investigation(1), _investigation(2)
    state.store.investigations.add(older)
    state.store.investigations.add(newer)
    listed = client.get("/api/investigations").json()
    assert [i["id"] for i in listed] == [str(newer.id), str(older.id)]
    assert listed[0] == {
        "id": str(newer.id),
        "workflow": None,
        "workflow_run": str(newer.workflow_run_id),
        "created": "2026-12-02T00:00:00+00:00",
        "algorithm_version": "2",
        "suspects": 0,
        "top_suspect": None,
        "failure_class": None,
        "code_commit": "not recorded",
    }


def _plan_run(state: State, runs_root: Path) -> tuple[intent.PlanAttempt, intent.PlanRun]:
    """A Plan that reads every pet, and its completed PlanRun."""
    sources = intent.SchemaArchaeologistSources(state.adapters)
    steps = [{"name": "p", "op": "read", "table": "main.pet"}]
    planned = intent.compile_intent(
        state.intents,
        sources,
        intent.load_document({"source": "shop", "steps": steps}),
        origin="file",
        trace_id="t",
    )
    if planned.plan is not None and planned.plan.approval_needed:
        intent.approve_plan(state.intents, planned.id, approved_by="ana", trace_id="t")
    run, outcome = intent.run(
        state.intents,
        sources,
        planned.id,
        password=None,
        trace_id="t",
        code_commit="f" * 40,
        runs_root=runs_root,
    )
    assert outcome.succeeded
    return planned, run


def test_plans_and_plan_runs_are_listed_and_their_reports_served(
    state: State, client: TestClient, run_id: uuid.UUID, tmp_path: Path
) -> None:
    refused = intent.compile_intent(
        state.intents,
        intent.SchemaArchaeologistSources(state.adapters),
        intent.load_document(
            {"source": "shop", "steps": [{"name": "x", "op": "read", "table": "main.nope"}]}
        ),
        origin="file",
        trace_id="t",
    )
    planned, run = _plan_run(state, tmp_path / "runs")

    plans = {p["id"]: p for p in client.get("/api/plans").json()}
    assert plans[str(refused.id)]["outcome"] == "refused"
    assert plans[str(planned.id)] | {"compiled": None} == {
        "id": str(planned.id),
        "source": "shop",
        "origin": "file",
        "outcome": "planned",
        "compiled": None,
        "steps": 1,
        "approval_needed": planned.plan.approval_needed if planned.plan else None,
        "approved": planned.plan is not None and planned.plan.approval_needed,
    }
    (listed,) = client.get("/api/plan-runs").json()
    assert (listed["id"], listed["plan"], listed["outcome"]) == (
        str(run.id),
        str(planned.id),
        "completed",
    )
    assert (listed["result_rows"], listed["code_commit"]) == (30, "f" * 40)
    report = client.get(f"/api/plans/{planned.id}").json()
    assert report == intent.plan_report(state.intents, planned.id).model_dump(mode="json")
    run_report = client.get(f"/api/plan-runs/{run.id}").json()
    assert run_report == intent.run_report(state.intents, run.id).model_dump(mode="json")
    for path in (f"/api/plans/{run.id}", f"/api/plan-runs/{planned.id}"):
        response = client.get(path)  # each id is the other kind's
        assert response.status_code == 404
        assert "No " in response.json()["detail"]
    assert client.get("/api/plan-runs/not-a-run").status_code == 422


MARKER = "body-or-credential"


def _contract_run(
    day: int, target: Literal["sample", "local"], violations: int, code_commit: str | None = None
) -> contract.ContractRun:
    """A run with MARKER in every stored field that can hold a credential or a body."""
    request = contract.RecordedRequest(
        method="GET",
        url=f"http://127.0.0.1:9000/books?key={MARKER}",
        headers={"X-Tenant": MARKER},
        body=MARKER.encode(),
    )
    found = [
        contract.Violation(
            check=check,
            code="ST101",
            method="GET",
            path="/books/{book_id}",
            message=f'{{"token":"{MARKER}"}} is not of type "array"',  # as jsonschema words it
            reproduction=(request,),
            response=contract.ResponseSummary(status_code=500, content_type=f"text/{MARKER}"),
            engine_replay=replay,
            replays_failed=None if replay is None else 2,
            shortest_history=None if replay is None else (1,),
        )
        for check, replay in (("not_a_server_error", MARKER), ("status_code_conformance", None))
    ]
    return contract.ContractRun(
        id=uuid.uuid4(),
        trace_id="a" * 32,
        started_at=datetime(2026, 12, day, tzinfo=UTC),
        spec=f"http://127.0.0.1:9000/openapi.json?key={MARKER}",
        contract_sha256="b" * 64,
        target=target,
        base_url=f"http://127.0.0.1:9000/v1?key={MARKER}",
        defects=(),
        settings=contract.RunSettings(
            seed=0,
            destructive=False,
            max_requests=None,
            max_time_s=None,
            rate_per_s=None,
            auth_header_env=MARKER,
            filtered_headers=(MARKER,),
        ),
        engine_version="4.35.0",
        code_commit=code_commit,
        cut_short=True,
        requests=12,
        elapsed_s=0.5,
        violations=tuple(found[:violations]),
        reports={"junit": MARKER, "pytest": MARKER},
    )


def _journal(run: contract.ContractRun) -> list[contract.JournalEntry]:
    request = run.violations[0].reproduction[0]
    return [
        contract.JournalEntry(
            sent_by="engine", request=request, status_code=200, response_sha256="a" * 64
        )
    ]


def test_contract_runs_are_listed_with_their_violations_and_replay_commands(
    state: State, client: TestClient
) -> None:
    assert client.get("/api/contract-runs").json() == []
    older = _contract_run(1, "sample", 1, code_commit="c" * 40)
    newer = _contract_run(2, "local", 2)
    for run in (older, newer):
        state.contracts.add(run, "{}", _journal(run))
    first, second = (contract.violation_id(newer.id, v) for v in newer.violations)
    contract.record_verdict(state.contracts, first, "reject", decided_by="ana")
    contract.record_verdict(state.contracts, first, "accept", decided_by="ben", note=MARKER)

    listed = client.get("/api/contract-runs").json()
    shown = {
        "id": str(newer.id),
        "target": "http://127.0.0.1:9000/v1",
        "spec": "http://127.0.0.1:9000/openapi.json",
        "started": "2026-12-02T00:00:00+00:00",
        "engine_version": "4.35.0",
        "requests": 12,
        "cut_short": True,
        "code_commit": "not recorded",
    }
    assert listed[0] == {**shown, "violations": 2}  # newest first
    assert (listed[1]["id"], listed[1]["target"]) == (str(older.id), "sample")
    assert (listed[1]["violations"], listed[1]["code_commit"]) == (1, "c" * 40)

    one = {"method": "GET", "path": "/books/{book_id}", "status_code": 500}
    assert client.get(f"/api/contract-runs/{newer.id}").json() == {
        **shown,
        "violations": [
            {
                **one,
                "id": str(first),
                "check": "not_a_server_error",
                "reproduced": "2/3, 1 earlier request needed",
                "history": ["GET /books"],  # neither its query nor its headers
                # A service by URL is replayed only behind the flag, so the command has it.
                "replay": f"datafoundry contract replay {first} --allow-local",
                "verdict": "accept",  # the latest one
                "decided_by": "ben",
            },
            {
                **one,
                "id": str(second),
                "check": "status_code_conformance",
                "reproduced": None,
                "history": None,
                "replay": None,  # the engine wrote no replay file, so the command would fail
                "verdict": None,
                "decided_by": None,
            },
        ],
    }
    (violation,) = client.get(f"/api/contract-runs/{older.id}").json()["violations"]
    assert violation["replay"] == f"datafoundry contract replay {violation['id']}"


def test_contract_runs_never_return_a_credential_or_a_body(
    state: State, client: TestClient
) -> None:
    run = _contract_run(1, "local", 2)
    state.contracts.add(run, MARKER, _journal(run))
    judged = contract.violation_id(run.id, run.violations[0])
    contract.record_verdict(state.contracts, judged, "accept", decided_by="ana", note=MARKER)
    encoded = base64.b64encode(MARKER.encode()).decode()
    stored = contract.build_report(state.contracts, run.id).model_dump_json()
    assert MARKER in stored
    assert encoded in stored
    for path in ("/api/contract-runs", f"/api/contract-runs/{run.id}"):
        response = client.get(path)
        assert response.status_code == 200
        assert MARKER not in response.text
        assert encoded not in response.text


def test_contract_runs_are_refused_as_every_other_record_is(state: State) -> None:
    run = _contract_run(1, "sample", 1)
    state.contracts.add(run, "{}", _journal(run))
    client = _client(state)
    token = {"X-CSRF-Token": _token(client)}
    foreign = {"Origin": "http://attacker.example"}
    for path in ("/api/contract-runs", f"/api/contract-runs/{run.id}"):
        assert _client(state, base_url="http://attacker.example:8000").get(path).status_code == 403
        assert _client(state, peer="192.168.1.20").get(path).status_code == 403
        assert "access-control-allow-origin" not in client.get(path, headers=foreign).headers
        asked = {**foreign, "Access-Control-Request-Method": "GET"}
        preflight = client.options(path, headers=asked)
        assert "access-control-allow-origin" not in preflight.headers
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            assert client.request(method, path, json={}).status_code == 403
            refused = client.request(method, path, json={}, headers={**token, **foreign})
            assert refused.status_code == 403
            # The page's own token opens no write here either.
            assert client.request(method, path, json={}, headers=token).status_code == 405
    assert contract.get_run(state.contracts, run.id) == run


def test_unknown_records_are_404_and_malformed_ids_422(client: TestClient) -> None:
    missing = uuid.uuid4()
    for path in (
        f"/api/runs/{missing}",
        f"/api/datasets/{missing}",
        f"/api/contract-runs/{missing}",
    ):
        response = client.get(path)
        assert response.status_code == 404
        assert str(missing) in response.json()["detail"]
    assert client.get("/api/snapshots", params={"source": "nope"}).status_code == 404
    assert client.get("/api/intent-catalog", params={"source": "nope"}).status_code == 404
    assert client.get("/api/runs/not-a-run").status_code == 422
    assert client.get("/api/contract-runs/not-a-run").status_code == 422


@pytest.mark.parametrize("error", [KeyError("main.secret_table"), IndexError("main.secret_table")])
def test_a_key_or_index_error_is_a_plain_500_not_a_404_with_the_key(
    state: State, monkeypatch: pytest.MonkeyPatch, error: LookupError
) -> None:
    def build_report(adapters: api.Adapters, run_id: uuid.UUID) -> None:
        raise error

    monkeypatch.setattr(api, "build_report", build_report)
    response = _client(state, raise_server_exceptions=False).get(f"/api/runs/{uuid.uuid4()}")
    assert response.status_code == 500
    assert "secret_table" not in response.text


def test_a_verdict_needs_the_csrf_token(
    state: State, client: TestClient, run_id: uuid.UUID
) -> None:
    claim = api.get_claims(state.adapters, run_id)[0]
    body = {"claim_id": str(claim.id), "decision": "reject", "note": "not a key"}

    assert client.post("/api/verdicts", json=body).status_code == 403
    wrong = {"X-CSRF-Token": "guess"}
    assert client.post("/api/verdicts", json=body, headers=wrong).status_code == 403
    # Refused before the body is read: an invalid body is not even validated (no 422).
    assert client.post("/api/verdicts", content=b"not json", headers=wrong).status_code == 403
    token = {"X-CSRF-Token": _token(client)}
    other = _token(_client(state))
    assert other != token["X-CSRF-Token"]  # one secret per process, never a constant
    assert client.get(f"/api/runs/{run_id}").json()["verdicts"] == {}

    # A page from another origin, or a sandboxed one ("null"), cannot write.
    for origin in ("http://attacker.example", "null", "https://localhost:5173"):
        refused = client.post("/api/verdicts", json=body, headers={**token, "Origin": origin})
        assert refused.status_code == 403
    too_long = {**token, "Content-Type": "application/json"}
    oversized = client.post("/api/verdicts", content=b" " * (server.MAX_BODY + 1), headers=too_long)
    assert oversized.status_code == 413
    chunked = client.post("/api/verdicts", content=iter([b"{}"]), headers=too_long)
    assert chunked.status_code == 411
    assert client.get(f"/api/runs/{run_id}").json()["verdicts"] == {}

    response = client.post("/api/verdicts", json={**body, "decided_by": "ana"}, headers=token)
    assert response.status_code == 201
    verdict = client.get(f"/api/runs/{run_id}").json()["verdicts"][str(claim.id)]
    assert (verdict["id"], verdict["decision"], verdict["note"], verdict["decided_by"]) == (
        response.json()["id"],
        "reject",
        "not a key",
        "ana",
    )

    unknown = {**body, "claim_id": str(uuid.uuid4())}
    assert client.post("/api/verdicts", json=unknown, headers=token).status_code == 404
    for invalid in (
        {**body, "decision": "maybe"},
        {**body, "note": "x" * 2001},
        {**body, "decided_by": ""},
        {**body, "score": 1},
    ):
        assert client.post("/api/verdicts", json=invalid, headers=token).status_code == 422
    local = {**token, "Origin": "http://localhost:5173"}  # the page, through Vite's proxy
    assert client.post("/api/verdicts", json=body, headers=local).status_code == 201


def test_only_this_machine_is_answered_and_no_origin_is_allowed(state: State) -> None:
    assert _client(state).get("/api/sources").status_code == 200
    assert _client(state, base_url="http://localhost:8000").get("/api/sources").status_code == 200
    # DNS rebinding: a page on another name resolved to 127.0.0.1 sends its own name as Host.
    rebound = _client(state, base_url="http://attacker.example:8000")
    assert rebound.get("/").status_code == 403
    assert _client(state, base_url="http://127.0.0.1.attacker.example").get("/").status_code == 403
    # A peer that is not a loopback address, as if the app were served on another address.
    assert _client(state, peer="192.168.1.20").get("/").status_code == 403
    assert _client(state, peer="testclient").get("/").status_code == 403

    cross = _client(state).get("/", headers={"Origin": "http://attacker.example"})
    assert "access-control-allow-origin" not in cross.headers
    preflight = _client(state).options(
        "/api/verdicts",
        headers={"Origin": "http://attacker.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in preflight.headers
    assert _client(state).get("/docs").status_code == 404


def test_every_response_forbids_sniffing_caching_and_framing(state: State) -> None:
    hardening = {
        "x-content-type-options",
        "cache-control",
        "x-frame-options",
        "cross-origin-resource-policy",
        "cross-origin-opener-policy",
    }
    for response in (
        _client(state).get("/api/sources"),  # 200
        _client(state).get(f"/api/runs/{uuid.uuid4()}"),  # 404
        _client(state, peer="192.168.1.20").get("/api/sources"),  # 403, refused early
        _client(state).post("/api/verdicts", json={}),  # 403, no token
    ):
        assert {k: response.headers[k] for k in hardening} == {
            "x-content-type-options": "nosniff",
            "cache-control": "no-store",
            "x-frame-options": "DENY",
            "cross-origin-resource-policy": "same-origin",
            "cross-origin-opener-policy": "same-origin",
        }


def test_the_page_is_served_with_the_token_and_the_api_no_longer_hands_it_out(
    state: State,
) -> None:
    client = _client(state)
    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert page.headers["content-security-policy"] == server.CONTENT_SECURITY_POLICY
    assert "script-src 'self';" in server.CONTENT_SECURITY_POLICY  # no inline script
    assert page.text.count('name="csrf-token"') == 1
    assert len(_token(client)) >= 43  # 32 random bytes
    script = client.get("/assets/app.js")
    assert script.status_code == 200
    assert script.headers["x-content-type-options"] == "nosniff"
    assert script.headers["content-type"].startswith("text/javascript")  # else refused
    # Encoded, so the client sends them as written and StaticFiles resolves the dot segments:
    # inside the assets folder they still find the file, and nothing outside it is served.
    assert client.get("/assets/sub/%2e%2e/app.js").status_code == 200
    for escape in ("/assets/%2e%2e/index.html", "/assets/..%5Cindex.html", "/assets/%2e%2e%2fx"):
        assert client.get(escape).status_code == 404, escape
    assert client.get("/api/csrf").status_code == 404
    # Without a built page nothing hands the token out, so nothing can post a Verdict.
    local = TestClient(_app(state), base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
    assert local.get("/").status_code == 404


def test_a_page_folder_without_assets_is_refused(state: State, tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html><head></head></html>", encoding="utf-8")
    with pytest.raises(RuntimeError):
        _app(state, tmp_path)


def test_a_page_without_one_head_is_refused() -> None:
    with pytest.raises(ValueError, match="</head>"):
        server.with_token("<html><body></body></html>", "t")


# The built page in Chromium (roadmap decision MD-11), left out of a plain `pytest`: these need
# `npm run build` in apps/web and `playwright install chromium`.

NEAR_MISS = "Verdict on main.visit (pet_ref) → main.pet (pet_id)"
# Controls that end outside the window or outside a box that clips or scrolls sideways.
CUT_OFF = """() => [
  ...document.querySelectorAll("a:not(.skip), button, input, select")
].filter((c) => {
  let [left, right] = [0, document.documentElement.clientWidth];
  for (let box = c.parentElement; box; box = box.parentElement)
    if (getComputedStyle(box).overflowX !== "visible") {
      left = Math.max(left, box.getBoundingClientRect().left);
      right = Math.min(right, box.getBoundingClientRect().right);
    }
  const { left: start, right: end, width } = c.getBoundingClientRect();
  return width === 0 || start < left - 1 || end > right + 1;
}).map((c) => c.outerHTML)"""


class Desk(NamedTuple):
    page: Page
    examples: dict[str, str]  # an address of the page, and what a stored record shows there


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as driver:
        chromium = driver.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def desk(
    state: State, run_id: uuid.UUID, tmp_path: Path, repo_root: Path, browser: Browser
) -> Iterator[Desk]:
    """The built page, over a stored record of every kind."""
    web = repo_root / "apps" / "web"
    built = web / "dist" / "index.html"
    newest = max(p.stat().st_mtime for p in (web / "src").iterdir())
    if not built.exists() or built.stat().st_mtime < newest:
        pytest.fail("Build the page first: `npm ci` and `npm run build` in apps/web.")
    dataset = _dataset(state, run_id, tmp_path / "copy.sqlite")
    investigation = _investigation(1)
    state.store.investigations.add(investigation)
    contract_run = _contract_run(1, "sample", 2)
    state.contracts.add(contract_run, "{}", _journal(contract_run))
    plan, plan_run = _plan_run(state, tmp_path / "runs")

    app = uvicorn.Server(uvicorn.Config(_app(state, web / "dist"), port=0, log_level="warning"))
    thread = threading.Thread(target=app.run, daemon=True)
    thread.start()
    while not app.started:
        assert thread.is_alive()
        time.sleep(0.01)
    port = app.servers[0].sockets[0].getsockname()[1]
    page = browser.new_page(base_url=f"http://127.0.0.1:{port}", reduced_motion="reduce")
    yield Desk(
        page,
        {
            "overview": "Latest work",
            "review": str(run_id),
            "sources": "shop",
            "sources/shop": "shop",
            "runs": str(run_id)[:8],
            "datasets": dataset[:8],
            f"datasets/{dataset}": dataset,
            "investigations": str(investigation.id)[:8],
            "contracts": str(contract_run.id),
            "plans": str(plan_run.id)[:8],
            f"plans/{plan.id}": str(plan.id),
            f"plan-runs/{plan_run.id}": str(plan_run.id),
        },
    )
    page.close()
    app.should_exit = True
    thread.join(10)


def _open(desk: Desk, address: str) -> None:
    """Every claim and its controls, on the Review tab; every row, elsewhere."""
    desk.page.goto(f"/#{address}")
    expect(desk.page.locator("main")).to_contain_text(desk.examples[address])
    expect(desk.page.locator(".skeleton")).to_have_count(0)
    if address == "review":
        desk.page.get_by_role("radio", name="All").check()


@pytest.mark.browser
def test_every_tab_renders_its_stored_examples_without_a_console_error(desk: Desk) -> None:
    errors: list[str] = []
    desk.page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    desk.page.on("pageerror", lambda error: errors.append(str(error)))
    desk.page.goto("/")
    tabs = desk.page.get_by_role("navigation", name="Sections").get_by_role("link").all()
    assert {t.get_attribute("href") for t in tabs} <= {f"#{address}" for address in desk.examples}
    for address in desk.examples:
        _open(desk, address)
        expect(desk.page.get_by_role("alert")).to_have_count(0)
    assert errors == []


@pytest.mark.browser
def test_a_production_source_is_shown_as_one(desk: Desk, state: State) -> None:
    api.mark_source(state.adapters, "shop", production=True)
    _open(desk, "sources")
    expect(desk.page.get_by_role("columnheader", name="Production")).to_be_visible()
    expect(desk.page.get_by_role("row").filter(has_text="shop")).to_contain_text("yes")
    _open(desk, "sources/shop")
    flag = desk.page.get_by_text("Production", exact=True)  # the source's URL may hold the word
    expect(desk.page.locator(".facts > div").filter(has=flag)).to_contain_text("yes")


@pytest.mark.browser
def test_a_verdict_is_asked_for_only_under_its_evidence_least_certain_first(
    desk: Desk, state: State, run_id: uuid.UUID
) -> None:
    report = api.build_report(state.adapters, run_id)
    assert report.undecided
    desk.page.set_viewport_size({"width": 375, "height": 812})
    _open(desk, "review")
    blocks = desk.page.locator(".blocks > li")
    ranks = {"key": 0, "relationship": 0, "finding": 1, "role": 2}
    queue = sorted(
        [*report.claims, *report.undecided],
        key=lambda c: (ranks[c.kind], abs(c.confidence - 0.5)),
    )
    assert queue[0] in report.undecided
    expect(blocks).to_have_count(len(queue))
    for block, claim in zip(blocks.all(), queue, strict=True):
        expect(block.locator("p").first).to_contain_text(re.compile(claim.kind, re.IGNORECASE))
        expect(block.locator("p").first).to_contain_text(f"{claim.confidence:.2f}")
        evidence, verdict = block.locator(".facts"), block.get_by_role("group")
        expect(evidence.locator("dd").first).to_have_text(re.compile(r"\w"))
        # Both fit on a phone's screen at once.
        assert 0 < _bottom(verdict) - _bottom(evidence) < 60
        assert _bottom(verdict) - _top(evidence) < 812
    expect(blocks.first).to_contain_text(report.undecided[0].reason or "no reason")
    expect(blocks.first).to_contain_text("11 of 11 distinct values are in the referenced columns")

    def without_evidence(route: Route) -> None:
        answer = route.fetch()
        body = answer.json()
        body["claims"][0]["evidence"] = {
            "features": {},
            "contributions": {},
            "rivals": [],
            "observations": {},
        }
        route.fulfill(response=answer, json=body)

    desk.page.route(f"**/api/runs/{run_id}", without_evidence)
    desk.page.reload()
    _open(desk, "review")
    bare = blocks.filter(has_text="No Evidence is stored")
    expect(bare).to_have_count(1)
    expect(bare.get_by_role("button")).to_have_count(0)


def _top(element: Locator) -> float:
    box = element.bounding_box()
    assert box is not None
    return box["y"]


def _bottom(element: Locator) -> float:
    box = element.bounding_box()
    assert box is not None
    return box["y"] + box["height"]


@pytest.mark.browser
def test_a_verdict_given_on_the_page_is_saved_shown_and_survives_a_reload(
    desk: Desk, state: State, run_id: uuid.UUID
) -> None:
    desk.page.goto("/#review")
    near_miss = desk.page.get_by_role("group", name=NEAR_MISS)
    near_miss.get_by_role("button", name="Reject").click()
    expect(near_miss).to_have_count(0)  # it left the claims with no Verdict yet
    report = api.build_report(state.adapters, run_id)
    (verdict,) = report.verdicts.values()
    assert (verdict.claim_id, verdict.decision) == (report.undecided[0].id, "reject")
    for _ in range(2):
        _open(desk, "review")
        rejected = near_miss.get_by_role("button", name="Reject")
        expect(rejected).to_have_attribute("aria-pressed", "true")
        expect(desk.page.get_by_text(f"by {verdict.decided_by}", exact=True)).to_be_visible()
        desk.page.reload()


@pytest.mark.browser
def test_no_control_is_cut_off_at_any_width(desk: Desk) -> None:
    for width in (375, 768, 1024, 1440):
        desk.page.set_viewport_size({"width": width, "height": 900})
        for address in desk.examples:
            _open(desk, address)
            assert desk.page.evaluate(CUT_OFF) == [], (width, address)


@pytest.mark.browser
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_an_accessibility_scan_finds_nothing_serious(
    desk: Desk, repo_root: Path, scheme: Literal["light", "dark"]
) -> None:
    axe = repo_root / "apps" / "web" / "node_modules" / "axe-core" / "axe.min.js"
    desk.page.emulate_media(color_scheme=scheme)
    desk.page.goto("/#review")
    desk.page.evaluate(axe.read_text(encoding="utf-8"))
    accept = desk.page.get_by_role("group", name=NEAR_MISS).get_by_role("button", name="Accept")
    accept.click()  # so that a given Verdict is scanned too
    expect(accept).to_have_count(0)
    for address in desk.examples:
        _open(desk, address)
        serious = [
            (v["id"], [n["html"] for n in v["nodes"]])
            for v in desk.page.evaluate("axe.run()")["violations"]
            if v["impact"] in ("serious", "critical")
        ]
        assert serious == [], address


@pytest.mark.browser
def test_from_the_overview_an_accepted_relationship_reaches_the_exported_schema(
    desk: Desk, state: State, repo_root: Path
) -> None:
    """The first journey of `datafoundry demo`, on the database it bundles."""
    chinook = repo_root / "apps/cli/src/datafoundry_cli/demo/chinook.db"
    source = api.add_source(state.adapters, name="music", url=f"sqlite:///{chinook.as_posix()}")
    api.take_snapshot(state.adapters, source, None)
    api.analyze(state.adapters, source, None, trace_id=uuid.uuid4().hex)

    desk.page.goto("/")
    row = desk.page.get_by_role("row").filter(has=desk.page.get_by_role("link", name="music"))
    row.get_by_role("link", name=re.compile(r"Review \d+ claims")).click()
    exported = desk.page.locator(".export")
    exported.locator("summary").click()
    expect(exported).to_contain_text("Accept a Key or a Relationship")
    link = "Verdict on main.Album (ArtistId) → main.Artist (ArtistId)"
    desk.page.get_by_role("group", name=link).get_by_role("button", name="Accept").click()
    expect(exported.locator("pre")).to_contain_text("main_Album }o--|| main_Artist")
    exported.get_by_label("Format").select_option("sql")
    expect(exported.locator("pre")).to_contain_text("FOREIGN KEY")


@pytest.mark.browser
def test_an_accepted_undecided_claim_is_not_counted_as_exported(desk: Desk) -> None:
    desk.page.goto("/#review")
    near_miss = desk.page.get_by_role("group", name=NEAR_MISS)
    near_miss.get_by_role("button", name="Accept").click()
    expect(near_miss).to_have_count(0)
    expect(desk.page.locator(".export summary")).to_have_text("Exported schema: 0 accepted claims")


def test_the_overview_lists_what_waits_and_the_latest_work(
    state: State, client: TestClient, run_id: uuid.UUID, tmp_path: Path
) -> None:
    assert _client(State()).get("/api/overview").json() == {"sources": [], "executions": []}
    dataset = _dataset(state, run_id, tmp_path / "copy.sqlite")
    investigation = _investigation(1)
    state.store.investigations.add(investigation)

    report = api.build_report(state.adapters, run_id)
    total = len(report.claims) + len(report.undecided)
    overview = client.get("/api/overview").json()
    (shop,) = overview["sources"]
    assert (shop["name"], shop["run"], shop["status"]) == ("shop", str(run_id), "completed")
    assert (shop["waiting"], shop["datasets"]) == (total, 1)
    assert {(e["place"], e["id"]) for e in overview["executions"]} == {
        ("review", str(run_id)),
        ("datasets", dataset),
        ("investigations", str(investigation.id)),
    }
    started = [e["started"] for e in overview["executions"]]
    assert started == sorted(started, reverse=True)

    api.record_verdict(state.adapters, report.claims[0].id, "accept", decided_by="ana")
    assert client.get("/api/overview").json()["sources"][0]["waiting"] == total - 1


def test_an_intent_catalog_holds_what_the_validator_uses(
    state: State, client: TestClient, run_id: uuid.UUID
) -> None:
    def catalog() -> dict[str, object]:
        found: dict[str, object] = client.get(
            "/api/intent-catalog", params={"source": "shop"}
        ).json()
        return found

    expected = intent.SchemaArchaeologistSources(state.adapters).source("shop")
    assert expected is not None
    assert expected.joins
    assert catalog() == expected.model_dump(mode="json")
    api.mark_source(state.adapters, "shop", production=True)
    refused = catalog()
    assert "production" in str(refused["refusal"])
    assert refused["tables"] == []


def _build(desk: Desk, source: str, table: str) -> None:
    desk.page.goto("/#plans")
    desk.page.get_by_role("combobox", name="Source", exact=True).select_option(source)
    desk.page.get_by_role("combobox", name="Rows of").select_option(table)


def _built(desk: Desk, state: State) -> intent.PlanAttempt:
    """The form's text, saved as a file and compiled as `intent compile --file` does it."""
    with desk.page.expect_download() as saved:
        desk.page.get_by_role("button", name="Save intent.yaml").click()
    assert saved.value.suggested_filename == "intent.yaml"
    text = saved.value.path().read_text(encoding="utf-8")
    assert text == desk.page.get_by_role("region", name="Intent text").text_content()
    return intent.compile_intent(
        state.intents,
        intent.SchemaArchaeologistSources(state.adapters),
        intent.load_yaml(text),
        origin="file",
        trace_id="t",
    )


@pytest.mark.browser
def test_a_form_with_joins_filters_and_measures_gives_an_intent_that_runs(
    desk: Desk, state: State, repo_root: Path, tmp_path: Path
) -> None:
    """Track, Artist and Genre each have a Name, so two of the joins must rename it."""
    chinook = repo_root / "apps/cli/src/datafoundry_cli/demo/chinook.db"
    source = api.add_source(state.adapters, name="music", url=f"sqlite:///{chinook.as_posix()}")
    api.take_snapshot(state.adapters, source, None)
    api.analyze(state.adapters, source, None, trace_id=uuid.uuid4().hex)

    page = desk.page
    _build(desk, "music", "main.Track")
    for join in (
        "main.Album, by AlbumId of main.Track",
        "main.Artist, by ArtistId of main.Album",
        "main.Genre, by GenreId of main.Track",
    ):
        page.get_by_label("Add a joined table").select_option(label=join)
    page.get_by_label("Add a filter").select_option("Genre_Name")
    page.get_by_label("Value for Genre_Name").fill("Rock")
    page.get_by_label("Add a filter").select_option("Milliseconds")
    page.get_by_label("Comparison for Milliseconds").select_option(">=")
    page.get_by_label("Add a group").select_option("Artist_Name")
    # The text is held back, and the form says why, until every part is complete.
    expect(page.get_by_role("status")).to_contain_text("Milliseconds needs a number")
    expect(page.get_by_role("status")).to_contain_text("Add a measure")
    expect(page.get_by_role("button", name="Save intent.yaml")).to_have_count(0)
    page.get_by_label("Value for Milliseconds").fill("200000")
    page.get_by_label("Add a measure").select_option("count")
    page.get_by_label("Add a measure").select_option("sum")
    page.get_by_label("Column for measure 2").select_option("Milliseconds")

    planned = _built(desk, state)
    assert planned.plan is not None, planned.issues
    assert not planned.plan.approval_needed
    # Chinook's copy declares no Key and none is accepted yet, which the Plan rightly says.
    assert {w.code for w in planned.plan.warnings} <= {"join_may_multiply", "finding"}
    _, outcome = intent.run(
        state.intents,
        intent.SchemaArchaeologistSources(state.adapters),
        planned.id,
        password=None,
        trace_id="t",
        runs_root=tmp_path / "built",
    )
    assert outcome.succeeded
    (result,) = (tmp_path / "built").rglob("result.parquet")
    found = duckdb.execute(f"SELECT * FROM '{result.as_posix()}' ORDER BY 1").fetchall()  # noqa: S608
    with closing(sqlite3.connect(chinook)) as db:
        expected = db.execute(
            "SELECT r.Name, count(*), sum(t.Milliseconds) FROM Track t"
            " JOIN Album a USING (AlbumId) JOIN Artist r USING (ArtistId)"
            " JOIN Genre g ON g.GenreId = t.GenreId"
            " WHERE g.Name = 'Rock' AND t.Milliseconds >= 200000 GROUP BY r.Name ORDER BY 1"
        ).fetchall()
    assert len(expected) > 10
    assert sorted(found) == sorted(expected)

    axe = repo_root / "apps" / "web" / "node_modules" / "axe-core" / "axe.min.js"
    page.evaluate(axe.read_text(encoding="utf-8"))
    violations = page.evaluate("axe.run()")["violations"]
    assert [v["id"] for v in violations if v["impact"] in ("serious", "critical")] == []
    for width in (320, 375, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate(CUT_OFF) == [], width

    # Taking the last join away takes the filter on its column with it.
    page.get_by_role("button", name="Remove main.Genre, by GenreId").click()
    expect(page.get_by_label("Value for Genre_Name")).to_have_count(0)
    assert _built(desk, state).plan is not None


@pytest.mark.browser
def test_a_form_keeps_awkward_names_and_values_as_they_are(
    desk: Desk, state: State, tmp_path: Path
) -> None:
    """Names and values that would end a string, a line or a mapping in YAML or in the filter."""
    names = ['say "hi"', "a: b, {c}", "no", "line\u2028break", "10", "<img src=x>"]
    value = 'O\'Brien \\ "x" # : \u2028 é -- ;'
    path = tmp_path / "awkward.db"
    with closing(sqlite3.connect(path)) as db, db:
        columns = ", ".join('"' + n.replace('"', '""') + '" TEXT' for n in names)
        db.execute(f'CREATE TABLE "odd: ""t""" ({columns})')
        for row in ([value] * len(names), ["other"] * len(names)):
            db.execute(f'INSERT INTO "odd: ""t""" VALUES ({", ".join("?" * len(row))})', row)  # noqa: S608
    source = api.add_source(state.adapters, name="awkward", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(state.adapters, source, None)

    page = desk.page
    _build(desk, "awkward", 'main.odd: "t"')
    expect(page.locator("main")).to_contain_text("No completed analysis says")
    filters = page.get_by_label("Add a filter")
    for index in range(len(names)):
        filters.select_option(index=index + 1)
    values = page.locator("fieldset").filter(has_text="Every filter").locator("input")
    expect(values).to_have_count(len(names))
    for index in range(len(names)):
        values.nth(index).fill(value)
    planned = _built(desk, state)
    assert planned.plan is not None, planned.issues
    _, outcome = intent.run(
        state.intents,
        intent.SchemaArchaeologistSources(state.adapters),
        planned.id,
        password=None,
        trace_id="t",
        runs_root=tmp_path / "built",
    )
    assert outcome.succeeded
    assert (outcome.result_rows, outcome.preview) == (1, ((value,) * len(names),))


@pytest.mark.browser
def test_a_form_joins_a_table_to_itself_and_filters_dates_and_booleans(
    desk: Desk, state: State, tmp_path: Path
) -> None:
    path = tmp_path / "staff.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE staff (id INTEGER PRIMARY KEY, boss INTEGER REFERENCES staff (id),"
            " name TEXT, hired DATE, active BOOLEAN)"
        )
        people = [
            (i, None if i < 3 else i % 3, f"p{i}", f"20{10 + i % 12}-05-01", i % 2)
            for i in range(60)
        ]
        db.executemany("INSERT INTO staff VALUES (?, ?, ?, ?, ?)", people)
    source = api.add_source(state.adapters, name="staff", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(state.adapters, source, None)
    api.analyze(state.adapters, source, None, trace_id=uuid.uuid4().hex)

    page = desk.page
    _build(desk, "staff", "main.staff")
    page.get_by_label("Add a joined table").select_option(label="main.staff, by boss of main.staff")
    add = page.get_by_label("Add a filter")
    add.select_option("hired")
    page.get_by_label("Value for hired").fill("2015-01-01")
    add.select_option("active")
    page.get_by_label("Comparison for active").select_option("is true")
    add.select_option("staff_name")
    page.get_by_label("Comparison for staff_name").select_option("is not empty")
    page.get_by_label("Add a group").select_option("staff_name")
    page.get_by_label("Add a measure").select_option("count")
    planned = _built(desk, state)
    assert planned.plan is not None, planned.issues
    assert {w.code for w in planned.plan.warnings} <= {"finding"}
    _, outcome = intent.run(
        state.intents,
        intent.SchemaArchaeologistSources(state.adapters),
        planned.id,
        password=None,
        trace_id="t",
        runs_root=tmp_path / "built",
    )
    assert outcome.succeeded
    kept = [p for p in people if p[1] is not None and p[3] >= "2015" and p[4]]
    expected = Counter(f"p{p[1]}" for p in kept)
    assert dict(outcome.preview) == expected  # type: ignore[arg-type]
