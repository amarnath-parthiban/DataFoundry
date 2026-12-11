"""Reads source values over a read-only DuckDB attach (ADR 0006).

Values stay in memory: nothing here logs or stores them (ADR 0008).
"""

from collections.abc import Iterator
from contextlib import contextmanager

import duckdb

from data_mirage.domain.model import SourceRef, SourceTable, Table
from source_access import attach_read_only, identifier, table

# DuckDB hands TIMESTAMP WITH TIME ZONE to Python only with pytz; read it as UTC instead.
_AS_UTC = "TIMESTAMP WITH TIME ZONE"
_CHUNK = 100_000  # rows fetched at a time


class DuckDbValueReader:
    @contextmanager
    def open(self, source: SourceRef, password: str | None) -> Iterator["DuckDbValueSession"]:
        connection = duckdb.connect(":memory:")
        try:
            connection.execute("SET TimeZone = 'UTC'")
            attach_read_only(connection, source.kind, source.url, password)
            yield DuckDbValueSession(connection)
        finally:
            connection.close()


class DuckDbValueSession:
    def __init__(self, connection: duckdb.DuckDBPyConnection) -> None:
        self._connection = connection

    def read(self, asset: Table) -> SourceTable:
        source = table(self._connection, asset.name)
        counted = self._connection.execute(f"SELECT count(*) FROM {source}").fetchone()
        rows = int(counted[0]) if counted else 0
        names = [c.name for c in asset.columns if c.supported]
        if not names:
            return SourceTable(rows=rows, columns={})
        types = dict(
            self._connection.execute(
                f"SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM {source})"
            ).fetchall()
        )
        # DuckDB reads a PostgreSQL domain over boolean (AdventureWorks' `Flag`) as text, so its
        # values would come out as "true" and "false" in a boolean column (issue #148).
        booleans = {c.name for c in asset.columns if c.family == "boolean"}
        selected = ", ".join(
            f"CAST({identifier(n)} AS TIMESTAMP)"
            if types.get(n) == _AS_UTC
            else f"CAST({identifier(n)} AS BOOLEAN)"
            if n in booleans and types.get(n) != "BOOLEAN"
            else identifier(n)
            for n in names
        )
        # Sorted on every column so the row order, and so the output, never depends on the source.
        cursor = self._connection.execute(f"SELECT {selected} FROM {source} ORDER BY ALL")
        columns: list[list[object]] = [[] for _ in names]
        # Repeated values share one object, so a large table fits in memory (issue 65). The key
        # keeps the type and text, so values that only compare equal (1 and 1.0, or Decimal 1.0
        # and 1.00) are never merged.
        seen: list[dict[tuple[type, str], object]] = [{} for _ in names]
        while chunk := cursor.fetchmany(_CHUNK):
            for values, column, known in zip(zip(*chunk, strict=True), columns, seen, strict=True):
                column.extend([known.setdefault((type(v), str(v)), v) for v in values])
        return SourceTable(rows=rows, columns=dict(zip(names, columns, strict=True)))
