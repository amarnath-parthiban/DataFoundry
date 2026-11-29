"""DataProbe over DuckDB, which attaches the source read-only through its extensions (ADR 0002).

Source names are untrusted: they only ever reach SQL as quoted identifiers.
"""

import logging
import math
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from datetime import time as clock_time
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import duckdb
from sqlalchemy.engine import make_url

from schema_archaeologist.domain.profiles import (
    AssetProfile,
    ColumnProfile,
    Containment,
    InclusionCandidate,
    KeyCheck,
    Scalar,
)
from schema_archaeologist.domain.sources import DataSource, SourceKind
from schema_archaeologist.domain.structure import AssetStructure
from schema_archaeologist.infrastructure import events

logger = logging.getLogger(__name__)

_ALIAS = "src"
# DuckDB types whose min and max are taken natively and returned as they are.
_NATIVE_TYPES = (
    "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT",
    "UINTEGER", "UBIGINT", "UHUGEINT", "FLOAT", "DOUBLE", "DECIMAL", "VARCHAR", "BOOLEAN",
)  # fmt: skip
# Ordered natively, but the min and max come back as text: DuckDB needs pytz to hand a
# TIMESTAMP WITH TIME ZONE to Python, and ISO 8601 text keeps its order.
_TEXT_RESULT_TYPES = ("DATE", "TIME", "TIMESTAMP", "UUID", "INTERVAL")


def _identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _table(qualified_name: str) -> str:
    # shortcut: splits at the first '.', so a schema name containing '.' is misread
    schema, _, name = qualified_name.partition(".")
    return f"{_ALIAS}.{_identifier(schema)}.{_identifier(name)}"


def _scalar(value: object) -> Scalar:
    """A JSON-safe form of a DuckDB result value."""
    match value:
        case None | bool() | int() | str():
            return value
        case float():
            return value if math.isfinite(value) else str(value)
        case Decimal():
            return float(value) if value.is_finite() else str(value)
        case datetime() | date() | clock_time():
            return value.isoformat()
        case bytes():
            return value.hex()
        case UUID() | timedelta():
            return str(value)
        case _:
            return str(value)


class DuckDbDataProbe:
    @contextmanager
    def open(self, source: DataSource, password: str | None) -> Iterator["DuckDbProbeSession"]:
        connection = duckdb.connect(":memory:")
        try:
            connection.execute("SET TimeZone = 'UTC'")
            _attach(connection, source, password)
            yield DuckDbProbeSession(connection)
        finally:
            connection.close()


def _attach(
    connection: duckdb.DuckDBPyConnection, source: DataSource, password: str | None
) -> None:
    url = make_url(source.url)
    if source.kind is SourceKind.SQLITE:
        _load(connection, "sqlite")
        path = str(Path(url.database or "").resolve())
        connection.execute(f"ATTACH {_literal(path)} AS {_ALIAS} (TYPE sqlite, READ_ONLY)")
        return
    _load(connection, "postgres")
    options = {
        "HOST": url.host or "127.0.0.1",
        "PORT": str(url.port or 5432),
        "DATABASE": url.database or "",
        "USER": url.username or "",
        "PASSWORD": password or "",
    }
    # A temporary secret keeps the password out of the ATTACH string and any error that quotes it.
    connection.execute(
        f"CREATE TEMPORARY SECRET {_ALIAS}_secret (TYPE postgres, "
        + ", ".join(f"{key} {_literal(value)}" for key, value in options.items())
        + ")"
    )
    connection.execute(f"ATTACH '' AS {_ALIAS} (TYPE postgres, SECRET {_ALIAS}_secret, READ_ONLY)")


def _load(connection: duckdb.DuckDBPyConnection, extension: str) -> None:
    """Install (downloaded once from DuckDB's signed repository, then cached) and load."""
    connection.install_extension(extension)
    connection.load_extension(extension)


class DuckDbProbeSession:
    def __init__(self, connection: duckdb.DuckDBPyConnection) -> None:
        self._connection = connection

    def profile(self, assets: Sequence[AssetStructure]) -> list[AssetProfile]:
        started = time.perf_counter()
        profiles = [self._profile_asset(asset) for asset in assets]
        self._log_batch("profile", len(assets), started)
        return profiles

    def _profile_asset(self, asset: AssetStructure) -> AssetProfile:
        table = _table(asset.qualified_name)
        types = dict(
            self._connection.execute(
                f"SELECT column_name, column_type FROM (DESCRIBE {table})"
            ).fetchall()
        )
        parts = ["count(*)"]
        for column in asset.columns:
            name = _identifier(column.name)
            text = f"CAST({name} AS VARCHAR)"
            column_type = types.get(column.name, "")
            ordered = name if column_type.startswith(_NATIVE_TYPES + _TEXT_RESULT_TYPES) else text
            low, high = f"min({ordered})", f"max({ordered})"
            if column_type.startswith(_TEXT_RESULT_TYPES):
                low, high = f"CAST({low} AS VARCHAR)", f"CAST({high} AS VARCHAR)"
            parts += [
                f"count(*) - count({name})",
                f"count(DISTINCT {ordered})",
                low,
                high,
                f"min(length({text}))",
                f"max(length({text}))",
                f"avg(length({text}))",
            ]
        row = self._connection.execute(f"SELECT {', '.join(parts)} FROM {table}").fetchone()
        assert row is not None  # an aggregate without GROUP BY returns exactly one row
        columns = []
        for i, column in enumerate(asset.columns):
            nulls, distinct, low, high, min_len, max_len, mean_len = row[1 + 7 * i : 8 + 7 * i]
            columns.append(
                ColumnProfile(
                    asset=asset.qualified_name,
                    column=column.name,
                    null_count=nulls,
                    distinct_count=distinct,
                    min_value=_scalar(low),
                    max_value=_scalar(high),
                    min_length=min_len,
                    max_length=max_len,
                    mean_length=mean_len,
                )
            )
        return AssetProfile(asset=asset.qualified_name, row_count=row[0], columns=tuple(columns))

    def containment(self, candidates: Sequence[InclusionCandidate]) -> list[Containment]:
        started = time.perf_counter()
        results = [self._containment(candidate) for candidate in candidates]
        self._log_batch("containment", len(candidates), started)
        return results

    def _containment(self, candidate: InclusionCandidate) -> Containment:
        width = range(len(candidate.dependent_columns))
        dependent = ", ".join(
            f"{_identifier(c)} AS c{i}" for i, c in enumerate(candidate.dependent_columns)
        )
        referenced = ", ".join(
            f"{_identifier(c)} AS k{i}" for i, c in enumerate(candidate.referenced_columns)
        )
        not_null = " AND ".join(
            f"{_identifier(c)} IS NOT NULL" for c in candidate.dependent_columns
        )
        matches = " AND ".join(f"d.c{i} = r.k{i}" for i in width)
        query = (
            f"WITH d AS (SELECT DISTINCT {dependent} FROM {_table(candidate.dependent_asset)}"
            f" WHERE {not_null}),"
            f" r AS (SELECT DISTINCT {referenced} FROM {_table(candidate.referenced_asset)})"
            f" SELECT (SELECT count(*) FROM d), (SELECT count(*) FROM d ANTI JOIN r ON {matches})"
        )
        try:
            row = self._connection.execute(query).fetchone()
        except duckdb.Error as error:
            # Only the class: DuckDB's conversion messages can quote a value.
            return Containment(
                candidate=candidate,
                dependent_distinct=0,
                missing_distinct=0,
                error=type(error).__name__,
            )
        assert row is not None
        return Containment(candidate=candidate, dependent_distinct=row[0], missing_distinct=row[1])

    def key_check(self, asset: str, columns: tuple[str, ...]) -> KeyCheck:
        table = _table(asset)
        names = ", ".join(_identifier(c) for c in columns)
        any_null = " OR ".join(f"{_identifier(c)} IS NULL" for c in columns)
        row = self._connection.execute(
            f"SELECT count(*), count(*) FILTER (WHERE {any_null}),"
            f" (SELECT count(*) FROM (SELECT DISTINCT {names} FROM {table}"
            f" WHERE NOT ({any_null}))) FROM {table}"
        ).fetchone()
        assert row is not None
        return KeyCheck(
            asset=asset,
            columns=columns,
            row_count=row[0],
            rows_with_null=row[1],
            distinct_count=row[2],
        )

    def _log_batch(self, kind: str, size: int, started: float) -> None:
        logger.debug(
            "Probed %s %s",
            size,
            kind,
            extra={
                "event": events.PROBE_BATCH,
                "probe": kind,
                "batch_size": size,
                "duration_ms": round((time.perf_counter() - started) * 1000),
            },
        )
