"""The local app state's file: first use, versions, and two programs at once (ADR 0026). What it
stores and refuses is tested with PostgreSQL in test_migrations.py."""

import hashlib
import logging
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

from schema_archaeologist import api
from schema_archaeologist.infrastructure import local_state

URL = "sqlite:///shop.db"


def _older(path: Path, monkeypatch: pytest.MonkeyPatch, *statements: str) -> api.DataSource:
    """A file with one source, then a program that knows a next version of it."""
    source = api.add_source(api.connect_file(path), name="kept", url=URL)
    monkeypatch.setattr(local_state, "VERSION", 2)
    monkeypatch.setattr(local_state, "UPGRADES", {1: statements})
    return source


def _columns(path: Path) -> tuple[int, set[str]]:
    with closing(sqlite3.connect(path)) as connection:
        ((version,),) = connection.execute("PRAGMA user_version")
        return version, {row[1] for row in connection.execute("PRAGMA table_info(data_source)")}


def test_the_first_use_makes_the_file_and_says_what_it_holds(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "person's data" / "state.db"
    with caplog.at_level(logging.INFO):
        source = api.add_source(api.connect_file(path), name="shop", url=URL)
        assert api.list_sources(api.connect_file(path)) == [source]  # with its time zone
    (told,) = [r.getMessage() for r in caplog.records if "app state" in r.getMessage()]
    for needed in (str(path), "tables and columns", "Verdicts", "minimum and maximum"):
        assert needed in told
    if sys.platform != "win32":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_a_change_to_the_tables_needs_a_new_version_of_the_file(tmp_path: Path) -> None:
    """The migrations' drift test, for the file: changed tables with the same `VERSION` would
    leave every file that people already have without the change."""
    path = tmp_path / "state.db"
    api.connect_file(path)
    with closing(sqlite3.connect(path)) as connection:
        objects = connection.execute(
            "SELECT type, name, tbl_name FROM sqlite_master WHERE type <> 'index' OR sql NOT NULL"
            " ORDER BY name"
        ).fetchall()
        columns = [
            (table, *connection.execute(f"PRAGMA table_info({table})").fetchall())
            for kind, table, _ in objects
            if kind == "table"
        ]
    digest = hashlib.sha256(repr((objects, columns)).encode()).hexdigest()[:12]
    assert (local_state.VERSION, digest) == (1, "f4ba51c5a901"), (
        "Raise VERSION, add the statements from the version before to UPGRADES, then pin this hash."
    )


def test_an_older_file_is_upgraded_after_a_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "state.db"
    source = _older(path, monkeypatch, "ALTER TABLE data_source ADD COLUMN owner TEXT")
    with caplog.at_level(logging.INFO):
        for _ in range(2):  # the second use finds nothing to do
            api.connect_file(path)
    (copy,) = api.state_copies(path)
    told = [r.getMessage() for r in caplog.records]
    assert len(told) == 1
    assert str(path) in told[0]
    assert str(copy) in told[0]

    version, columns = _columns(path)
    assert (version, "owner" in columns) == (2, True)
    version, columns = _columns(copy)
    assert (version, "owner" in columns) == (1, False)
    with closing(sqlite3.connect(copy)) as connection:
        assert connection.execute("SELECT name FROM data_source").fetchall() == [(source.name,)]
    if sys.platform != "win32":
        assert stat.S_IMODE(copy.stat().st_mode) == 0o600


def test_a_failed_upgrade_leaves_the_file_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "state.db"
    source = _older(
        path, monkeypatch, "ALTER TABLE data_source ADD COLUMN owner TEXT", "ALTER TABLE nowhere"
    )
    with pytest.raises(api.CatalogError, match="unchanged"):
        api.connect_file(path)
    assert api.state_copies(path) == []
    monkeypatch.undo()
    assert "owner" not in _columns(path)[1]
    assert api.list_sources(api.connect_file(path)) == [source]


def test_a_newer_file_or_somebody_elses_is_refused_and_unchanged(tmp_path: Path) -> None:
    newer, other = tmp_path / "newer.db", tmp_path / "other.db"
    for path, statement in (
        (newer, "PRAGMA user_version = 2"),
        (other, "CREATE TABLE theirs (x INTEGER)"),
    ):
        with closing(sqlite3.connect(path)) as connection:
            connection.execute(statement)
            connection.commit()
    before = newer.read_bytes(), other.read_bytes()
    with pytest.raises(api.CatalogError, match="newer DataFoundry"):
        api.connect_file(newer)
    with pytest.raises(api.CatalogError, match="did not make"):
        api.connect_file(other)
    assert (newer.read_bytes(), other.read_bytes()) == before
    assert {p.name for p in tmp_path.iterdir()} == {"newer.db", "other.db"}


def test_an_open_program_stops_at_a_file_that_a_newer_one_upgraded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "state.db"
    serving = api.connect_file(path)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA user_version = 2")
    with pytest.raises(api.CatalogError, match="newer DataFoundry"):
        api.add_source(serving, name="late", url=URL)


# Stores `runs` copies of the analyzed run, as `analyze` does at its end.
WRITER = """
import sys
from pathlib import Path
from uuid import UUID, uuid4
from schema_archaeologist import api

path, run_id, runs = Path(sys.argv[1]), UUID(sys.argv[2]), int(sys.argv[3])
for _ in range(runs):
    state = api.connect_file(path)
    run = state.runs.get(run_id)
    source = api.list_sources(state)[0]
    claims = [c.model_copy(update={"id": uuid4()}) for c in state.runs.claims(run_id)]
    profiles = [
        p.model_copy(update={"column": f"{p.column}{i}"})
        for p in state.runs.profiles(run_id)
        for i in range(500)
    ]
    state.runs.add(run.model_copy(update={"id": uuid4()}), profiles, claims, source.id)
"""


def test_two_programs_write_while_a_third_reads(tmp_path: Path) -> None:
    """Each waits for the other instead of failing, and a reader only ever sees whole runs."""
    shop = tmp_path / "shop.db"
    with closing(sqlite3.connect(shop)) as connection:
        connection.execute("CREATE TABLE pet (pet_id INTEGER PRIMARY KEY, name TEXT)")
        connection.execute("INSERT INTO pet VALUES (1, 'a'), (2, 'b')")
        connection.commit()
    path = tmp_path / "state.db"
    state = api.connect_file(path)
    source = api.add_source(state, name="shop", url=f"sqlite:///{shop.as_posix()}")
    api.take_snapshot(state, source, None)
    first = api.analyze(state, source, None, trace_id=uuid4().hex)
    claims = len(api.get_claims(state, first.id))

    command = [sys.executable, "-c", WRITER, str(path), str(first.id), "5"]
    writers = [
        subprocess.Popen(command, stderr=subprocess.PIPE, text=True)  # noqa: S603 - fixed text
        for _ in range(2)
    ]
    seen = set()
    while any(writer.poll() is None for writer in writers):
        added = [run for run in api.list_runs(state) if run.id != first.id]
        seen.add(len(added))
        for run in added:
            assert len(state.runs.profiles(run.id)) == 1000
            assert len(api.get_claims(state, run.id)) == claims
    assert [(w.returncode, w.communicate()[1]) for w in writers] == [(0, ""), (0, "")]
    assert len(api.list_runs(state)) == 11
    assert seen & set(range(1, 10))  # it did read between two writes
