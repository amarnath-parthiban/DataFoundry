"""`datafoundry status` and `datafoundry storage` (roadmap item S5.3)."""

import json
import os
import sqlite3
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from contract_breaker import api as contract
from data_mirage import api as mirage
from datafoundry_api import server
from datafoundry_cli import main
from intent_compiler import api as intent
from pipeline_autopsy import api as autopsy
from schema_archaeologist import api

OLD = time.time() - 40 * 86_400


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Nothing here may see, or delete from, the real folders."""
    cache = tmp_path / "cache"
    monkeypatch.setenv("DATAFOUNDRY_BENCHMARK_DIR", str(cache))
    monkeypatch.setenv("DATAFOUNDRY_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DATAFOUNDRY_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path / "temp"))
    (tmp_path / "temp").mkdir()
    return tmp_path


def _write(path: Path, *, old: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 1000)
    if old:
        os.utime(path, (OLD, OLD))
    return path


def test_status_shows_what_is_set_and_never_the_password_or_url(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    file = str(home / "state" / "state.db")
    assert main.run(["status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "app_database": "not set",
        "state_file": file,
        "sources": [],
        "executions": [],
    }
    assert main.run(["status"]) == 0
    told = capsys.readouterr().err
    assert "App database: not set" in told
    assert file in told

    state = api.in_memory()
    monkeypatch.setenv("DATAFOUNDRY_DATABASE_URL", "postgresql://u:app-secret@127.0.0.1/x")
    monkeypatch.setattr(main, "adapters", lambda: state)
    for name, store in (
        ("datasets", mirage.in_memory()),
        ("autopsy_store", autopsy.in_memory()),
        ("intent_store", intent.in_memory()),
        ("contract_store", contract.in_memory()),
    ):
        monkeypatch.setattr(main, name, lambda store=store: store)
    assert main.run(["status"]) == 0
    assert capsys.readouterr().out.count("none") == 2

    path = home / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE pet (pet_id INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO pet VALUES (1), (2)")
    connection.close()
    source = api.add_source(state, name="shop", url=f"sqlite:///{path.as_posix()}")
    variable = "LIVE_PASSWORD"
    api.add_source(
        state, name="live", url="postgresql://reader@127.0.0.1/live", password_env=variable
    )
    api.take_snapshot(state, source, None)
    run = api.analyze(state, source, None, trace_id=uuid.uuid4().hex)
    monkeypatch.setenv("LIVE_PASSWORD", "source-secret")
    assert main.run(["status", "--json"]) == 0
    printed = capsys.readouterr().out
    found = json.loads(printed)
    assert (found["app_database"], found["state_file"]) == ("set", None)
    assert {s["name"]: s["password"] for s in found["sources"]} == {
        "shop": "none needed",
        "live": "set",
    }
    assert [e["id"] for e in found["executions"]] == [str(run.id)]
    monkeypatch.delenv("LIVE_PASSWORD")
    assert main.run(["status"]) == 0
    text = capsys.readouterr()
    assert "not set" in text.out
    for secret in ("app-secret", "source-secret", "postgresql://"):
        assert secret not in printed + text.out + text.err


def test_storage_lists_each_folder_with_its_size(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(home / "cache" / "stripped" / "chinook-1.db")
    _write(home / ".datafoundry" / "reports" / "r" / "run.json")
    _write(home / "temp" / "datafoundry-probe-x" / "copies.duckdb")
    _write(home / "temp" / "somebody-elses" / "file")
    _write(home / "state" / "state.db")
    _write(home / "state" / "state-v1-20270101T000000Z.db")
    _write(home / "state" / "state-v2-20270102T000000Z.db")
    assert main.run(["storage", "list", "--json"]) == 0
    listed = {row["what"]: row["files"] for row in json.loads(capsys.readouterr().out)}
    assert listed.pop("logs") == 1  # this command's own
    assert listed == {
        "state": 1,
        "state copies": 2,
        "benchmarks": 1,
        "reports": 1,
        "evaluations": 0,
        "datasets": 0,
        "intent-runs": 0,
        "left over": 1,
    }


def test_clearing_benchmarks_keeps_holdouts_downloads_new_and_unknown_files(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cache = home / "cache"
    gone = [
        _write(cache / "stripped" / "chinook-1.db"),
        _write(cache / "stripped" / "chinook-1-parquet" / "Album.parquet"),
        _write(cache / "work" / "northwind-1" / "dump.sql"),
    ]
    kept = [
        _write(cache / "stripped" / "tpch-sf1.0.db", old=False),
        _write(cache / "stripped" / "ctu_financial-1.db"),
        _write(cache / "holdout" / "ctu_financial.db"),
        _write(cache / "downloads" / "Chinook" / "Chinook.sqlite"),
        _write(cache / "thesis.docx"),
    ]
    assert main.run(["storage", "clear", "benchmarks"]) != 0  # nobody answers the question
    assert "chinook-1.db" in capsys.readouterr().out
    assert all(path.exists() for path in gone + kept)

    assert main.run(["storage", "clear", "benchmarks", "--yes"]) == 0
    assert not any(path.exists() for path in gone)
    assert all(path.exists() for path in kept)


def test_clearing_logs_deletes_only_old_logs(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old, new, other = (
        _write(home / "logs" / "a.jsonl"),
        _write(home / "logs" / "b.jsonl", old=False),
        _write(home / "logs" / "notes.txt"),
    )
    assert main.run(["storage", "clear", "logs", "--older-than", "60", "--yes"]) == 0
    assert "No logs older than 60 days" in capsys.readouterr().err
    assert main.run(["storage", "clear", "logs", "--yes"]) == 0
    assert (old.exists(), new.exists(), other.exists()) == (False, True, True)


@pytest.mark.parametrize("folder", ["logs", "cache", "cache/stripped"])
def test_clearing_never_deletes_the_local_app_state(
    home: Path, monkeypatch: pytest.MonkeyPatch, folder: str
) -> None:
    """Even an old one that the person put in a folder that `storage clear` cleans."""
    monkeypatch.setenv("DATAFOUNDRY_STATE_DIR", str(home / folder))
    kept = [
        _write(home / folder / name)
        for name in ("state.db", "state.db-wal", "state-v1-20270101T000000Z.db")
    ]
    gone = _write(home / "logs" / "a.jsonl"), _write(home / "cache" / "stripped" / "chinook-1.db")
    for what in ("logs", "benchmarks"):
        assert main.run(["storage", "clear", what, "--yes"]) == 0
    assert [path.exists() for path in (*kept, *gone)] == [True, True, True, False, False]


def test_the_state_file_is_in_the_folder_for_application_data(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATAFOUNDRY_STATE_DIR")
    monkeypatch.setattr("typer.get_app_dir", lambda name, roaming: str(home / "AppData" / name))
    monkeypatch.setattr("platform.system", lambda: "Windows")
    assert main.state_file() == home / "AppData" / "DataFoundry" / "state.db"
    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert main.state_file() == home / ".local" / "share" / "datafoundry" / "state.db"
    monkeypatch.setenv("XDG_DATA_HOME", str(home / "data"))
    assert main.state_file() == home / "data" / "datafoundry" / "state.db"


def test_a_rejected_claim_stays_out_with_no_database_server(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each command opens the file anew, as the next day's would."""

    def run(*args: str) -> str:
        assert main.run([*args]) == 0
        return capsys.readouterr().out

    def links(run_id: str) -> dict[str, str]:
        written = run("report", run_id, "--out", str(home / run_id)).splitlines()[0]
        claims = json.loads(Path(written).read_text(encoding="utf-8"))["claims"]
        return {c["dependent_asset"]: c["id"] for c in claims if c["kind"] == "relationship"}

    path = home / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE owner (owner_id INTEGER, name TEXT)")
        connection.execute("CREATE TABLE pet (pet_id INTEGER, owner_id INTEGER)")
        connection.executemany("INSERT INTO owner VALUES (?, ?)", [(i, f"o{i}") for i in range(40)])
        connection.executemany("INSERT INTO pet VALUES (?, ?)", [(i, i % 40) for i in range(200)])
    connection.close()
    run("source", "add", "shop", f"sqlite:///{path.as_posix()}")
    assert [s["name"] for s in json.loads(run("source", "list", "--json"))] == ["shop"]
    run("snapshot", "take", "shop")
    found = links(run("analyze", "shop").split()[0])
    assert len(found) == 1
    ((subject, claim_id),) = found.items()
    run("verdict", "reject", claim_id, "--note", "not that")
    assert subject not in links(run("analyze", "shop").split()[0])


@pytest.mark.parametrize(
    ("module", "command"),
    [
        ("Data Mirage", ["generate", str(uuid.UUID(int=1))]),
        ("Data Mirage", ["dataset", "list"]),
        ("Data Mirage", ["dataset", "diff", str(uuid.UUID(int=1)), str(uuid.UUID(int=2))]),
        ("Pipeline Autopsy", ["autopsy", "investigations"]),
        ("ContractBreaker", ["contract", "report", str(uuid.UUID(int=1))]),
        ("Intent Compiler", ["intent", "compile", "--source", "shop", "--request", "count"]),
    ],
)
def test_the_other_modules_say_that_they_need_postgresql(
    home: Path, capsys: pytest.CaptureFixture[str], module: str, command: list[str]
) -> None:
    assert main.run(command) == 1
    assert capsys.readouterr().err == (
        f"Error: {module} keeps its state in PostgreSQL only: set DATAFOUNDRY_DATABASE_URL to the"
        " app database.\n"
    )
    assert not (home / "state").exists()


def test_serve_works_from_the_file_and_shows_the_other_modules_empty(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.add_source(api.connect_file(main.state_file()), name="shop", url="sqlite:///shop.db")
    served = []
    monkeypatch.setattr(server, "serve", lambda app, *, port: served.append(app))
    assert main.run(["serve", "--web", str(home)]) == 0
    client = TestClient(served[0], base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
    (source,) = client.get("/api/overview").json()["sources"]
    assert source["name"] == "shop"
    for empty in ("datasets", "investigations", "contract-runs", "plans", "plan-runs"):
        assert client.get(f"/api/{empty}").json() == []
