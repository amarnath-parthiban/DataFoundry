import sqlite3
from pathlib import Path

import duckdb
import pytest

from source_access import ALIAS, attach_read_only, identifier, literal, table


def test_names_are_quoted() -> None:
    assert identifier('a"b') == '"a""b"'
    assert literal("it's") == "'it''s'"
    assert table('main.we"ird') == f'{ALIAS}."main"."we""ird"'


def test_sqlite_is_attached_read_only(tmp_path: Path) -> None:
    path = tmp_path / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE item (id INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO item VALUES (1)")
    duck = duckdb.connect(":memory:")
    attach_read_only(duck, "sqlite", f"sqlite:///{path}", None)
    item = table("main.item")
    assert duck.execute(f"SELECT count(*) FROM {item}").fetchone() == (1,)  # noqa: S608
    with pytest.raises(duckdb.Error):
        duck.execute(f"INSERT INTO {item} VALUES (2)")  # noqa: S608
