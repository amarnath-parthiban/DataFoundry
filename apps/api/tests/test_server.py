"""The HTTP API through FastAPI's TestClient, with in-memory app state."""

import sqlite3
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from data_mirage import api as mirage
from datafoundry_api import server
from pipeline_autopsy import api as autopsy
from schema_archaeologist import api


class State:
    def __init__(self) -> None:
        self.adapters = api.in_memory()
        self.datasets = mirage.in_memory()
        self.store = autopsy.in_memory()


@pytest.fixture
def state() -> State:
    return State()


def _client(
    state: State, peer: str = "127.0.0.1", base_url: str = "http://127.0.0.1:8000"
) -> TestClient:
    app = server.create_app(state.adapters, state.datasets, state.store)
    return TestClient(app, base_url=base_url, client=(peer, 50000))


@pytest.fixture
def client(state: State) -> TestClient:
    return _client(state)


@pytest.fixture
def run_id(state: State, tmp_path: Path) -> uuid.UUID:
    """A run of a source with 9 owners and 30 pets."""
    path = tmp_path / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE owner (owner_id INTEGER PRIMARY KEY, name TEXT)")
        connection.execute(
            "CREATE TABLE pet (pet_id INTEGER PRIMARY KEY,"
            " owner_id INTEGER REFERENCES owner (owner_id))"
        )
        connection.executemany("INSERT INTO owner VALUES (?, ?)", [(i, f"o{i}") for i in range(9)])
        connection.executemany("INSERT INTO pet VALUES (?, ?)", [(i, i % 9) for i in range(30)])
    connection.close()
    source = api.add_source(state.adapters, name="shop", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(state.adapters, source, None)
    return api.analyze(state.adapters, source, None, trace_id=uuid.uuid4().hex).id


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
    (snapshot,) = client.get("/api/snapshots", params={"source": "shop"}).json()
    assert (snapshot["assets"], snapshot["unchanged"]) == (2, False)
    (run,) = client.get("/api/runs").json()
    assert (run["id"], run["source"], run["status"]) == (str(run_id), "shop", "completed")
    assert client.get("/api/runs", params={"source": "pg"}).json() == []

    report = client.get(f"/api/runs/{run_id}").json()
    built = api.build_report(state.adapters, run_id)
    assert report == built.model_dump(mode="json")
    assert report["source_name"] == "shop"

    generation = mirage.generate(
        state.adapters,
        run_id,
        datasets=state.datasets,
        password_of=lambda name: None,
        trace_id=uuid.uuid4().hex,
        out=tmp_path / "copy.sqlite",
    )
    dataset_id = str(generation.dataset.id)
    assert [d["id"] for d in client.get("/api/datasets").json()] == [dataset_id]
    assert client.get("/api/datasets", params={"run": str(uuid.uuid4())}).json() == []
    assert client.get(f"/api/datasets/{dataset_id}").json()["id"] == dataset_id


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


def test_unknown_records_are_404_and_malformed_ids_422(client: TestClient) -> None:
    missing = uuid.uuid4()
    for path in (f"/api/runs/{missing}", f"/api/datasets/{missing}"):
        response = client.get(path)
        assert response.status_code == 404
        assert str(missing) in response.json()["detail"]
    assert client.get("/api/snapshots", params={"source": "nope"}).status_code == 404
    assert client.get("/api/runs/not-a-run").status_code == 422


def test_a_verdict_needs_the_csrf_token(
    state: State, client: TestClient, run_id: uuid.UUID
) -> None:
    claim = api.get_claims(state.adapters, run_id)[0]
    body = {"claim_id": str(claim.id), "decision": "reject", "note": "not a key"}

    assert client.post("/api/verdicts", json=body).status_code == 403
    wrong = {"X-CSRF-Token": "guess"}
    assert client.post("/api/verdicts", json=body, headers=wrong).status_code == 403
    token = {"X-CSRF-Token": client.get("/api/csrf").json()["token"]}
    other = _client(state).get("/api/csrf").json()["token"]
    assert other != token["X-CSRF-Token"]  # one secret per process, never a constant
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


def test_only_this_machine_is_answered_and_no_origin_is_allowed(state: State) -> None:
    assert _client(state).get("/api/sources").status_code == 200
    assert _client(state, base_url="http://localhost:8000").get("/api/sources").status_code == 200
    # DNS rebinding: a page on another name resolved to 127.0.0.1 sends its own name as Host.
    rebound = _client(state, base_url="http://attacker.example:8000")
    assert rebound.get("/api/csrf").status_code == 403
    assert _client(state, base_url="http://127.0.0.1.attacker.example").get("/").status_code == 403
    # A peer that is not a loopback address, as if the app were served on another address.
    assert _client(state, peer="192.168.1.20").get("/api/csrf").status_code == 403
    assert _client(state, peer="testclient").get("/api/csrf").status_code == 403

    cross = _client(state).get("/api/csrf", headers={"Origin": "http://attacker.example"})
    assert "access-control-allow-origin" not in cross.headers
    preflight = _client(state).options(
        "/api/verdicts",
        headers={"Origin": "http://attacker.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in preflight.headers
    assert _client(state).get("/docs").status_code == 404
