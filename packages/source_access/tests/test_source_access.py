import sqlite3
from pathlib import Path

import duckdb
import pytest

from source_access import ALIAS, attach_read_only, identifier, literal, table


def test_names_are_quoted() -> None:
    assert identifier('a"b') == '"a""b"'
    assert literal("it's") == "'it''s'"


def test_a_dot_in_either_part_of_the_name_is_split_by_the_catalog() -> None:
    duck = duckdb.connect(":memory:")
    duck.execute(f"ATTACH ':memory:' AS {ALIAS}")
    duck.execute(f'CREATE SCHEMA {ALIAS}."a.b"')
    duck.execute(f'CREATE TABLE {ALIAS}."a.b".t (x INTEGER)')
    duck.execute(f'CREATE TABLE {ALIAS}.main."c.d" (x INTEGER)')
    duck.execute(f'CREATE VIEW {ALIAS}.main."we""ird" AS SELECT 1')
    assert table(duck, "a.b.t") == f'{ALIAS}."a.b"."t"'
    assert table(duck, "main.c.d") == f'{ALIAS}."main"."c.d"'
    assert table(duck, 'main.we"ird') == f'{ALIAS}."main"."we""ird"'
    with pytest.raises(duckdb.CatalogException, match="no single table"):
        table(duck, "a.b.missing")


def test_sqlite_is_attached_read_only(tmp_path: Path) -> None:
    path = tmp_path / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE item (id INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO item VALUES (1)")
    duck = duckdb.connect(":memory:")
    attach_read_only(duck, "sqlite", f"sqlite:///{path}", None)
    item = table(duck, "main.item")
    assert duck.execute(f"SELECT count(*) FROM {item}").fetchone() == (1,)  # noqa: S608
    with pytest.raises(duckdb.Error):
        duck.execute(f"INSERT INTO {item} VALUES (2)")  # noqa: S608


# What DuckDB 1.5 and DuckDB 2 write by default; 1.5 cannot open the second.
@pytest.mark.parametrize("storage", ["v1.0.0", "v2.0.0"])
def test_duckdb_file_is_attached_read_only(tmp_path: Path, storage: str) -> None:
    path = tmp_path / "shop.duckdb"
    with duckdb.connect(str(path), config={"storage_compatibility_version": storage}) as connection:
        connection.execute("CREATE TABLE item (id INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO item VALUES (1)")
    duck = duckdb.connect(":memory:")
    attach_read_only(duck, "duckdb", f"duckdb:///{path.as_posix()}", None)
    written = duck.execute(
        "SELECT tags['storage_version'] FROM duckdb_databases() WHERE database_name = ?", [ALIAS]
    )
    assert written.fetchone() == (f"{storage}+",)
    item = table(duck, "main.item")
    assert duck.execute(f"SELECT count(*) FROM {item}").fetchone() == (1,)  # noqa: S608
    with pytest.raises(duckdb.Error):
        duck.execute(f"INSERT INTO {item} VALUES (2)")  # noqa: S608


def test_missing_duckdb_file_is_not_created(tmp_path: Path) -> None:
    with pytest.raises(duckdb.Error):
        attach_read_only(duckdb.connect(), "duckdb", f"duckdb:///{tmp_path.as_posix()}/x.db", None)
    assert not (tmp_path / "x.db").exists()


@pytest.mark.parametrize(
    ("kind", "setting"),
    [
        ("postgresql", "pg_enable_remote_pushdown"),
        ("mysql", "mysql_enable_remote_pushdown"),
    ],
)
def test_a_server_is_never_sent_a_whole_query(kind: str, setting: str) -> None:
    duck = duckdb.connect(":memory:")
    # No server listens there. DuckDB reads the setting at ATTACH, so it must be set by then.
    with pytest.raises(duckdb.Error):
        attach_read_only(duck, kind, f"{kind}://nobody@127.0.0.1:1/none", None)
    assert duck.execute(f"SELECT current_setting('{setting}')").fetchone() == (False,)


def test_folder_files_become_views_named_by_file(tmp_path: Path) -> None:
    duck = duckdb.connect(":memory:")
    duck.execute(f"COPY (SELECT 1 AS id) TO {literal(str(tmp_path / 'item.parquet'))}")
    (tmp_path / "it's.CSV").write_text("id,name\n1,a\n2,b\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("not data", encoding="utf-8")
    attach_read_only(duck, "files", f"files:///{tmp_path.as_posix()}", None)
    views = duck.execute("SELECT view_name FROM duckdb_views() WHERE database_name = 'src'")
    assert sorted(v for (v,) in views.fetchall()) == ["it's", "item"]
    rows = duck.execute(f"SELECT max(id) FROM {table(duck, "main.it's")}")  # noqa: S608
    assert rows.fetchone() == (2,)


def test_folder_with_two_files_of_one_name_is_refused(tmp_path: Path) -> None:
    (tmp_path / "item.csv").write_text("id\n1\n", encoding="utf-8")
    (tmp_path / "Item.parquet").write_bytes(b"")
    with pytest.raises(ValueError, match="same name"):
        attach_read_only(duckdb.connect(), "files", f"files:///{tmp_path.as_posix()}", None)
