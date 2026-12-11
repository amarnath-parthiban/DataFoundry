"""Writes a SyntheticDataset: its data as a new SQLite file, Parquet folder or PostgreSQL
database with its Keys and Relationships, and the JSON record. Nothing is ever overwritten
(rule 10), and nothing is written into the source (rule 9)."""

import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
from collections.abc import Mapping
from contextlib import closing
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import duckdb
import numpy as np
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from data_mirage.domain.generation import GenerationError
from data_mirage.domain.model import (
    Blueprint,
    GeneratedTable,
    Key,
    Method,
    Relationship,
    SourceRef,
    SyntheticDataset,
    Table,
    TableSummary,
)
from source_access import literal


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


# Words that end a SQLite type name and start a column constraint.
_CONSTRAINT_WORDS = frozenset(
    [
        "AS",
        "CHECK",
        "COLLATE",
        "CONSTRAINT",
        "DEFAULT",
        "GENERATED",
        "NOT",
        "NULL",
        "PRIMARY",
        "REFERENCES",
        "UNIQUE",
    ]
)
_TYPE_NAME = re.compile(
    r"\s*([A-Za-z_][A-Za-z0-9_]*(?:\s+[A-Za-z_][A-Za-z0-9_]*)*)\s*(\(\s*\d+\s*(?:,\s*\d+\s*)?\))?"
)


def _sqlite_type(data_type: str) -> str:
    """The reflected type name, kept for SQLite's type affinity: only its leading words and a
    numeric size. Type names come from the source and are untrusted (an ENUM may be named
    "x, y INTEGER CHECK (0)"), so anything else, including a COLLATE clause, is dropped."""
    match = _TYPE_NAME.match(data_type)
    if not match:
        return ""
    words = match.group(1).split()
    kept = []
    for word in words:
        if word.upper() in _CONSTRAINT_WORDS:
            break
        kept.append(word)
    if kept and kept[0].upper() == "TIME":
        # DuckDB reads any SQLite type with TIME in it as TIMESTAMP, and a time of day such as
        # "08:06:02" then fails to load (issue #148); as text it reads back as written.
        return "TEXT"
    size = match.group(2) if len(kept) == len(words) and match.group(2) else ""
    return " ".join(kept) + re.sub(r"\s+", "", size)


# Parquet and PostgreSQL types, valid in DuckDB and PostgreSQL alike: by the Python type of a
# column's values, or by its family when it holds no value.
_TYPES: dict[type, str] = {
    bool: "BOOLEAN",
    int: "BIGINT",
    float: "DOUBLE PRECISION",
    Decimal: "NUMERIC",
    str: "TEXT",
    date: "DATE",
    datetime: "TIMESTAMP",
    time: "TIME",
    timedelta: "INTERVAL",
    UUID: "UUID",
    bytes: "BYTEA",
}
_FAMILY_TYPES: dict[str, type] = {
    "binary": bytes,
    "integer": int,
    "decimal": Decimal,
    "float": float,
    "boolean": bool,
    "uuid": UUID,
    "temporal": datetime,
}


def _sql_types(table: Table, generated: GeneratedTable) -> dict[str, str]:
    types = {}
    for column in table.columns:
        sample = next((v for v in generated.columns[column.name] if v is not None), None)
        kind = type(sample) if sample is not None else _FAMILY_TYPES.get(column.family, str)
        types[column.name] = _TYPES.get(kind, "TEXT")
    return types


def _definition(
    table: Table,
    methods: Mapping[str, Method],
    keys: tuple[Key, ...],
    types: Mapping[str, str],
) -> list[str]:
    """A CREATE TABLE's column and key lines."""
    lines = [
        f"{_quote(c.name)} {types[c.name]}"
        + (" NOT NULL" if not c.nullable and methods[c.name] != "not_generated" else "")
        for c in table.columns
    ]
    for key in keys:
        if key.table == table.name:
            kind = "PRIMARY KEY" if key.primary else "UNIQUE"
            lines.append(f"{kind} ({', '.join(map(_quote, key.columns))})")
    return lines


def _references(r: Relationship, parent: str) -> str:
    return (
        f"FOREIGN KEY ({', '.join(map(_quote, r.child_columns))}) "
        f"REFERENCES {parent} ({', '.join(map(_quote, r.parent_columns))})"
    )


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


class _FileWriter:
    def check(self, target: str, source: SourceRef) -> None:
        """A source is an existing file or a server, so refusing every existing path refuses
        the source too."""
        if Path(target).exists():
            raise GenerationError(f"{target} already exists; datasets are never overwritten.")

    def write_record(self, path: Path, dataset: SyntheticDataset) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as record:
            record.write(dataset.model_dump_json(indent=2) + "\n")


class SqliteDatasetWriter(_FileWriter):
    def write_data(
        self,
        target: str,
        tables: tuple[GeneratedTable, ...],
        summaries: tuple[TableSummary, ...],
        blueprint: Blueprint,
        keys: tuple[Key, ...],
        relationships: tuple[Relationship, ...],
    ) -> str:
        path = Path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        partial.unlink(missing_ok=True)
        names = sqlite_names([t.name for t in tables])
        structure = {t.name: t for t in blueprint.tables}
        methods = {s.name: s.columns for s in summaries}
        try:
            with closing(sqlite3.connect(partial)) as connection, connection:
                for generated in tables:
                    table = structure[generated.name]
                    # BLOB, not the reflected name (BYTEA): DuckDB reads unknown types as text.
                    types = {
                        c.name: "BLOB" if c.family == "binary" else _sqlite_type(c.data_type)
                        for c in table.columns
                    }
                    lines = _definition(table, methods[generated.name], keys, types)
                    lines += [
                        _references(r, _quote(names[r.parent]))
                        for r in relationships
                        if r.child == generated.name
                    ]
                    connection.execute(
                        f"CREATE TABLE {_quote(names[generated.name])} (\n  "
                        + ",\n  ".join(lines)
                        + "\n)"
                    )
                    connection.executemany(
                        f"INSERT INTO {_quote(names[generated.name])} "  # noqa: S608 - quoted
                        f"VALUES ({', '.join('?' for _ in generated.columns)})",
                        (
                            tuple(_sqlite_value(v) for v in row)
                            for row in zip(*generated.columns.values(), strict=True)
                        ),
                    )
            partial.rename(path)  # fails rather than replace a file that appeared meanwhile
        except BaseException:
            partial.unlink(missing_ok=True)  # made by this call
            raise
        return _sha256(path)


def _sha256(path: Path) -> str:
    """A file's SHA-256, read in chunks rather than whole into memory."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _text(value: object) -> str | None:
    """A value as text that DuckDB casts back to its type."""
    if isinstance(value, timedelta):  # str() would give '1 day, 0:00:05'
        return f"{value // timedelta(microseconds=1)} microseconds"
    if isinstance(value, bytes):  # DuckDB casts '\xAB' escapes to BLOB
        return "".join(f"\\x{b:02X}" for b in value)
    return None if value is None else str(value)


class ParquetDatasetWriter(_FileWriter):
    """A new folder: one Parquet file per table, and `manifest.json` with each file's SHA-256 and
    the Keys and Relationships, which Parquet cannot declare. The dataset's SHA-256 is the
    manifest's."""

    def write_data(
        self,
        target: str,
        tables: tuple[GeneratedTable, ...],
        summaries: tuple[TableSummary, ...],
        blueprint: Blueprint,
        keys: tuple[Key, ...],
        relationships: tuple[Relationship, ...],
    ) -> str:
        path = Path(target)
        files = {t.name: re.sub(r"[^\w.-]", "_", t.name) + ".parquet" for t in tables}
        if len({f.casefold() for f in files.values()}) < len(files):
            raise GenerationError("Two table names map to the same Parquet file name.")
        structure = {t.name: t for t in blueprint.tables}
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = Path(tempfile.mkdtemp(prefix=f"{path.name}.", suffix=".partial", dir=path.parent))
        try:
            with closing(duckdb.connect(":memory:")) as connection:
                for generated in tables:
                    table = structure[generated.name]
                    types = _sql_types(table, generated)
                    selected = []
                    frame = {}
                    for i, column in enumerate(table.columns):
                        values = generated.columns[column.name]
                        frame[f"c{i}"] = np.array([_text(v) for v in values], dtype=object)
                        # shortcut: NUMERIC is written as DOUBLE, as in the SQLite file (DuckDB's
                        # bare NUMERIC is DECIMAL(18, 3)); compute DECIMAL(p, s) for exactness
                        kind = "DOUBLE" if types[column.name] == "NUMERIC" else types[column.name]
                        selected.append(f"CAST(c{i} AS {kind}) AS {_quote(column.name)}")
                    connection.register("frame", frame)
                    destination = literal(str(partial / files[generated.name]))
                    connection.execute(
                        f"COPY (SELECT {', '.join(selected)} FROM frame) "  # noqa: S608 - quoted
                        f"TO {destination} (FORMAT parquet)"
                    )
                    connection.unregister("frame")
            manifest = {
                "tables": [
                    {
                        "name": t.name,
                        "file": files[t.name],
                        "sha256": _sha256(partial / files[t.name]),
                    }
                    for t in tables
                ],
                "keys": [k.model_dump(mode="json") for k in keys],
                "relationships": [r.model_dump(mode="json") for r in relationships],
            }
            written = json.dumps(manifest, indent=2) + "\n"
            (partial / "manifest.json").write_text(written, "utf-8", newline="\n")
            partial.rename(path)
        except BaseException:
            shutil.rmtree(partial, ignore_errors=True)  # made by this call
            raise
        return hashlib.sha256(written.encode()).hexdigest()


def _target_url(target: str) -> URL:
    try:
        url = make_url(target)
    except ArgumentError:  # its message quotes the URL, which errors must never show
        raise GenerationError("The output is not a database URL.") from None
    if url.password is not None or "password" in url.query:
        raise GenerationError(
            "The output URL contains a password. Remove it, and set PGPASSWORD or use ~/.pgpass."
        )
    if not url.database:
        raise GenerationError("The output URL names no database.")
    return url.set(drivername="postgresql+psycopg")


def _qualified(name: str) -> str:
    # shortcut: splits at the first '.', like source_access.table
    schema, _, table = name.partition(".")
    return f"{_quote(schema)}.{_quote(table)}"


class PostgresDatasetWriter(_FileWriter):
    """A new PostgreSQL database, created by name: never an existing one, never the source. The
    password comes from libpq (PGPASSWORD or ~/.pgpass), never from the URL, which is printed.

    The SHA-256 covers each table in name order: its name and a newline, then the output of
    `COPY (SELECT * FROM <table> AS t ORDER BY t::text COLLATE "C") TO STDOUT`."""

    def check(self, target: str, source: SourceRef) -> None:
        url = _target_url(target)

        def place(u: URL) -> tuple[str, int, str | None]:
            return ((u.host or "").casefold(), u.port or 5432, u.database)

        if source.kind == "postgresql" and place(url) == place(make_url(source.url)):
            raise GenerationError(
                "The output database is the source; Data Mirage never writes into its source."
            )
        admin = create_engine(url.set(database="postgres"))
        try:
            with admin.connect() as connection:
                exists = connection.execute(
                    text("SELECT 1 FROM pg_database WHERE datname = :name"),
                    {"name": url.database},
                ).first()
        finally:
            admin.dispose()
        if exists:
            raise GenerationError(
                f"Database {url.database} already exists; datasets are never overwritten."
            )

    def write_data(
        self,
        target: str,
        tables: tuple[GeneratedTable, ...],
        summaries: tuple[TableSummary, ...],
        blueprint: Blueprint,
        keys: tuple[Key, ...],
        relationships: tuple[Relationship, ...],
    ) -> str:
        url = _target_url(target)
        database = _quote(url.database or "")
        admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
        try:
            with admin.connect() as connection:
                connection.exec_driver_sql(f"CREATE DATABASE {database}")  # fails if it exists
            engine = create_engine(url)
            try:
                with engine.begin() as connection:
                    return _load(connection, tables, summaries, blueprint, keys, relationships)
            except BaseException:
                engine.dispose()
                with admin.connect() as connection:
                    # Made above by this call, and left empty by the rollback.
                    connection.exec_driver_sql(f"DROP DATABASE {database}")
                raise
            finally:
                engine.dispose()
        finally:
            admin.dispose()


def _load(
    connection: Connection,
    tables: tuple[GeneratedTable, ...],
    summaries: tuple[TableSummary, ...],
    blueprint: Blueprint,
    keys: tuple[Key, ...],
    relationships: tuple[Relationship, ...],
) -> str:
    """Create, fill and constrain every table in the connection's transaction; return the
    digest."""
    driver: Any = connection.connection.driver_connection  # psycopg's, for COPY
    structure = {t.name: t for t in blueprint.tables}
    methods = {s.name: s.columns for s in summaries}
    with driver.cursor() as cursor:
        cursor.execute("SET DateStyle = ISO; SET IntervalStyle = postgres")
        cursor.execute("SET extra_float_digits = 1")
        for schema in sorted({t.name.partition(".")[0] for t in tables}):
            cursor.execute(f"CREATE SCHEMA IF NOT EXISTS {_quote(schema)}")
        for generated in tables:
            table = structure[generated.name]
            lines = _definition(table, methods[generated.name], keys, _sql_types(table, generated))
            name = _qualified(generated.name)
            cursor.execute(f"CREATE TABLE {name} (\n  " + ",\n  ".join(lines) + "\n)")
            columns = ", ".join(map(_quote, generated.columns))
            with cursor.copy(f"COPY {name} ({columns}) FROM STDIN") as copy:
                for row in zip(*generated.columns.values(), strict=True):
                    copy.write_row(row)
        for r in relationships:  # after the rows, so their order does not matter
            cursor.execute(
                f"ALTER TABLE {_qualified(r.child)} ADD {_references(r, _qualified(r.parent))}"
            )
        digest = hashlib.sha256()
        for generated in sorted(tables, key=lambda t: t.name):
            digest.update(generated.name.encode() + b"\n")
            ordered = (
                f"SELECT * FROM {_qualified(generated.name)} AS t "  # noqa: S608 - quoted
                'ORDER BY t::text COLLATE "C"'
            )
            with cursor.copy(f"COPY ({ordered}) TO STDOUT") as copy:
                for block in copy:
                    digest.update(block)
    return digest.hexdigest()
