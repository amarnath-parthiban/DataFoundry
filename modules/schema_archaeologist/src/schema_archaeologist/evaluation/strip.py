"""Strip declared Keys and Relationships from a SQLite database (ticket 004).

Each table is rebuilt with the same column names, declared types and NOT NULL, but with no
primary key, unique constraint, foreign key or index. Data is copied unchanged.
"""

import sqlite3
from pathlib import Path


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def strip_sqlite(source: Path, target: Path) -> None:
    with sqlite3.connect(source) as original, sqlite3.connect(target) as copy:
        original.backup(copy)
    original.close()
    try:
        copy.execute("PRAGMA foreign_keys = OFF")
        copy.execute("PRAGMA legacy_alter_table = ON")  # renames must not re-check views
        tables = [
            name
            for (name,) in copy.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        for table in tables:
            columns = copy.execute(f"PRAGMA table_info({_quote(table)})").fetchall()
            definition = ", ".join(
                f"{_quote(name)} {data_type}{' NOT NULL' if not_null else ''}"
                for _, name, data_type, not_null, _, _ in columns
            )
            names = ", ".join(_quote(name) for _, name, *_ in columns)
            stripped = _quote(f"__stripped_{table}")
            copy.execute(f"CREATE TABLE {stripped} ({definition})")
            copy.execute(f"INSERT INTO {stripped} SELECT {names} FROM {_quote(table)}")  # noqa: S608
            copy.execute(f"DROP TABLE {_quote(table)}")
            copy.execute(f"ALTER TABLE {stripped} RENAME TO {_quote(table)}")
        copy.commit()
        copy.execute("VACUUM")
    finally:
        copy.close()
