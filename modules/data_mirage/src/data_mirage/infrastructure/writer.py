"""Writes a SyntheticDataset: a new SQLite file with its Keys and Relationships declared, and
the JSON record beside it. Neither is ever overwritten (rule 10)."""

import hashlib
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from data_mirage.domain.model import (
    Blueprint,
    GeneratedTable,
    Key,
    Relationship,
    SyntheticDataset,
    TableSummary,
)


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _sqlite_type(data_type: str) -> str:
    """The reflected type name, kept for SQLite's type affinity, minus characters SQLite would
    parse as something else (array brackets, quotes)."""
    return re.sub(r"[^A-Za-z0-9_ (),]", "", data_type).strip()


def sqlite_names(tables: list[str]) -> dict[str, str]:
    """SQLite has no schemas: a table keeps its bare name unless two schemas share it."""
    bare = [name.partition(".")[2] or name for name in tables]
    return {
        name: short if bare.count(short) == 1 else name.replace(".", "_")
        for name, short in zip(tables, bare, strict=True)
    }


def _sqlite_value(value: object) -> object:
    match value:
        case bool():
            return int(value)
        case Decimal():
            return float(value)
        case datetime() | date() | time():
            return value.isoformat()
        case timedelta():
            return value.total_seconds()
        case UUID():
            return str(value)
        case _:
            return value


class SqliteDatasetWriter:
    def write_data(
        self,
        path: Path,
        tables: tuple[GeneratedTable, ...],
        summaries: tuple[TableSummary, ...],
        blueprint: Blueprint,
        keys: tuple[Key, ...],
        relationships: tuple[Relationship, ...],
    ) -> str:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        partial.unlink(missing_ok=True)
        names = sqlite_names([t.name for t in tables])
        structure = {t.name: t for t in blueprint.tables}
        methods = {s.name: s.columns for s in summaries}
        with closing(sqlite3.connect(partial)) as connection, connection:
            for generated in tables:
                lines = []
                for column in structure[generated.name].columns:
                    required = not column.nullable and (
                        methods[generated.name][column.name] != "not_generated"
                    )
                    lines.append(
                        f"{_quote(column.name)} {_sqlite_type(column.data_type)}"
                        + (" NOT NULL" if required else "")
                    )
                for key in keys:
                    if key.table == generated.name:
                        kind = "PRIMARY KEY" if key.primary else "UNIQUE"
                        lines.append(f"{kind} ({', '.join(map(_quote, key.columns))})")
                for r in relationships:
                    if r.child == generated.name:
                        lines.append(
                            f"FOREIGN KEY ({', '.join(map(_quote, r.child_columns))}) "
                            f"REFERENCES {_quote(names[r.parent])} "
                            f"({', '.join(map(_quote, r.parent_columns))})"
                        )
                connection.execute(
                    f"CREATE TABLE {_quote(names[generated.name])} (\n  "
                    + ",\n  ".join(lines)
                    + "\n)"
                )
                connection.executemany(
                    f"INSERT INTO {_quote(names[generated.name])} "  # noqa: S608 - quoted names
                    f"VALUES ({', '.join('?' for _ in generated.columns)})",
                    (
                        tuple(_sqlite_value(v) for v in row)
                        for row in zip(*generated.columns.values(), strict=True)
                    ),
                )
        partial.rename(path)  # fails rather than replace a file that appeared meanwhile
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def write_record(self, path: Path, dataset: SyntheticDataset) -> None:
        with path.open("x", encoding="utf-8", newline="\n") as record:
            record.write(dataset.model_dump_json(indent=2) + "\n")
