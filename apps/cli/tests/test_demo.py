"""`datafoundry demo`: the bundled database, analyzed in memory and served (roadmap item S5.1)."""

import re
import sqlite3
from contextlib import closing
from importlib.resources import files
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from datafoundry_api import server
from datafoundry_cli import main

BUNDLED = Path(str(files("datafoundry_cli") / "demo"))


def test_it_goes_from_no_state_to_a_verdict_in_the_export(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = tmp_path / "dist"
    (page / "assets").mkdir(parents=True)
    (page / "index.html").write_text("<html><head></head></html>", encoding="utf-8")
    monkeypatch.setattr(main, "_WEB", page)
    monkeypatch.delenv("DATAFOUNDRY_DATABASE_URL", raising=False)
    served: list[int] = []

    def serve(app: FastAPI, *, port: int) -> None:
        served.append(port)
        client = TestClient(app, base_url="http://127.0.0.1:8123", client=("127.0.0.1", 50000))
        token = re.search(r'content="([^"]+)" />', client.get("/").text)
        assert token is not None
        (source,) = client.get("/api/overview").json()["sources"]
        run = client.get(f"/api/runs/{source['run']}").json()
        found = [c for c in run["claims"] if c["kind"] == "relationship"]
        assert (source["name"], len(found)) == ("chinook", 9)
        assert run["run"]["config"]["model"]["version"].endswith("without-chinook")

        export = f"/api/runs/{source['run']}/export?format=mermaid"
        assert "--||" not in client.get(export).json()["text"]
        verdict = {"claim_id": found[0]["id"], "decision": "accept"}
        headers = {"X-CSRF-Token": token[1]}
        assert client.post("/api/verdicts", json=verdict, headers=headers).status_code == 201
        assert client.get(export).json()["text"].count("--||") == 1

    monkeypatch.setattr(server, "serve", serve)
    assert main.run(["demo", "--port", "8123", "--no-browser"]) == 0
    assert served == [8123]
    assert "http://127.0.0.1:8123/#review/" in capsys.readouterr().err


def test_without_a_built_page_it_says_how_to_build_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(main, "_WEB", tmp_path)
    assert main.run(["demo", "--no-browser"]) == 1
    assert "npm run build" in capsys.readouterr().err


def test_the_bundled_database_declares_no_key_and_carries_its_licence() -> None:
    with closing(sqlite3.connect(f"{(BUNDLED / 'chinook.db').as_uri()}?mode=ro", uri=True)) as db:
        tables = [n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        assert len(tables) == 11
        for table in tables:
            assert db.execute(f'PRAGMA foreign_key_list("{table}")').fetchall() == []
            assert not any(row[5] for row in db.execute(f'PRAGMA table_info("{table}")'))
    licence = (BUNDLED / "LICENSE-chinook.txt").read_text(encoding="utf-8")
    assert "Luis Rocha" in licence
    assert "Permission is hereby granted, free of charge" in licence
