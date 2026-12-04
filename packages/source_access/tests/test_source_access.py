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
