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
        selected = ", ".join(
            f"CAST({identifier(n)} AS TIMESTAMP)" if types.get(n) == _AS_UTC else identifier(n)
            for n in names
        )
        # Sorted on every column so the row order, and so the output, never depends on the source.
        fetched = self._connection.execute(
            f"SELECT {selected} FROM {source} ORDER BY ALL"
        ).fetchall()
        columns = list(zip(*fetched, strict=True)) if fetched else [() for _ in names]
        return SourceTable(rows=rows, columns=dict(zip(names, columns, strict=True)))
