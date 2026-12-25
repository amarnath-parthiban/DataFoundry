"""`datafoundry status` and `datafoundry storage` (roadmap item S5.3)."""

import json
import os
import sqlite3
import time
import uuid
from pathlib import Path

import pytest

from contract_breaker import api as contract
from data_mirage import api as mirage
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
    monkeypatch.delenv("DATAFOUNDRY_DATABASE_URL", raising=False)
    assert main.run(["status"]) == 0
    assert "App database: not set" in capsys.readouterr().err
    assert main.run(["status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["app_database"] == "not set"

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
    assert main.run(["storage", "list", "--json"]) == 0
    listed = {row["what"]: row["files"] for row in json.loads(capsys.readouterr().out)}
    assert listed.pop("logs") == 1  # this command's own
    assert listed == {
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
