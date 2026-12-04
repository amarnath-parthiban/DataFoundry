"""Use cases end to end on a real SQLite source with in-memory app state."""

import sqlite3
from pathlib import Path

import pytest

from schema_archaeologist import api

SCHEMA = """
CREATE TABLE artist (artist_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE album (
    album_id INTEGER PRIMARY KEY,
    title TEXT,
    artist_id INTEGER NOT NULL REFERENCES artist (artist_id)
);
CREATE UNIQUE INDEX album_title ON album (title, artist_id);
CREATE VIEW album_names AS SELECT title FROM album;
"""


@pytest.fixture
def database(tmp_path: Path) -> Path:
    path = tmp_path / "music.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(SCHEMA)
    connection.close()
    return path


@pytest.fixture
def adapters() -> api.Adapters:
    return api.in_memory()


def _add(adapters: api.Adapters, database: Path) -> api.DataSource:
    return api.add_source(adapters, name="music", url=f"sqlite:///{database.as_posix()}")


def test_snapshot_reads_assets_keys_and_relationships(
    adapters: api.Adapters, database: Path
) -> None:
    structure = api.take_snapshot(adapters, _add(adapters, database), None).snapshot.structure

    assert [(a.qualified_name, a.kind) for a in structure.assets] == [
        ("main.album", "table"),
        ("main.album_names", "view"),
        ("main.artist", "table"),
    ]
    album = structure.assets[0]
    assert [(c.name, c.data_type, c.nullable) for c in album.columns] == [
        ("album_id", "INTEGER", True),  # SQLite reports INTEGER PRIMARY KEY as nullable
        ("title", "TEXT", True),
        ("artist_id", "INTEGER", False),
    ]
    assert {k.describe() for k in structure.keys} == {
        "primary main.album (album_id)",
        "primary main.artist (artist_id)",
        "unique main.artist (name)",
        "unique main.album (title, artist_id)",
    }
    assert [r.describe() for r in structure.relationships] == [
        "main.album (artist_id) -> main.artist (artist_id)"
    ]


def test_unchanged_structure_returns_the_existing_snapshot(
    adapters: api.Adapters, database: Path
) -> None:
    source = _add(adapters, database)
    first = api.take_snapshot(adapters, source, None)
    second = api.take_snapshot(adapters, source, None)

    assert not first.unchanged
    assert second.unchanged
    assert second.snapshot.id == first.snapshot.id


def test_changed_structure_creates_a_snapshot_and_diffs(
    adapters: api.Adapters, database: Path
) -> None:
    source = _add(adapters, database)
    first = api.take_snapshot(adapters, source, None).snapshot
    with sqlite3.connect(database) as connection:
        connection.execute("ALTER TABLE artist ADD COLUMN country TEXT")
    connection.close()
    second = api.take_snapshot(adapters, source, None)

    assert not second.unchanged
    assert api.diff_snapshots(adapters, first.id, second.snapshot.id) == (
        "+ column main.artist.country TEXT NULL",
    )


def test_source_connection_is_read_only(adapters: api.Adapters, database: Path) -> None:
    from schema_archaeologist.infrastructure.reflection import read_only_engine

    engine = read_only_engine(_add(adapters, database), None)
    with engine.connect() as connection, pytest.raises(Exception, match="readonly"):
        connection.exec_driver_sql("CREATE TABLE intruder (x INTEGER)")
    engine.dispose()


def test_duplicate_source_name_is_refused(adapters: api.Adapters, database: Path) -> None:
    _add(adapters, database)
    with pytest.raises(api.CatalogError, match="already exists"):
        _add(adapters, database)


def test_unknown_source_and_snapshot_are_refused(adapters: api.Adapters) -> None:
    from uuid import uuid4

    with pytest.raises(api.CatalogError, match="No source"):
        api.get_source(adapters, "missing")
    with pytest.raises(api.CatalogError, match="No snapshot"):
        api.get_snapshot(adapters, uuid4())


def test_a_domain_is_named_by_its_base_type() -> None:
    from sqlalchemy import Integer, String
    from sqlalchemy.dialects.postgresql import DOMAIN

    from schema_archaeologist.infrastructure.reflection import _type_name

    assert _type_name(DOMAIN("Name", String(50))) == "VARCHAR(50)"
    assert _type_name(DOMAIN("age", DOMAIN("year", Integer()))) == "INTEGER"
