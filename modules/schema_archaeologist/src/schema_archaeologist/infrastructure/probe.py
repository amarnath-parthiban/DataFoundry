"""DataProbe over DuckDB, which attaches the source read-only through its extensions (ADR 0002).

Source names are untrusted: they only ever reach SQL as quoted identifiers.
"""

import logging
import math
import time
from collections import defaultdict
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
        self._copies: dict[str, str] = {}
        self._distincts: dict[tuple[str, tuple[str, ...]], tuple[str, int]] = {}
        self._made = 0

    def _local(self, qualified_name: str) -> str:
        """A DuckDB copy of the asset, made on first use: one scan of the source, then every
        query runs on DuckDB's own columnar table instead of the source scanner."""
        # shortcut: holds every touched asset in memory; fine to TPC-H SF1, sample beyond that.
        if qualified_name not in self._copies:
            name = _identifier(f"copy_{len(self._copies)}")
            self._connection.execute(
                f"CREATE TEMP TABLE {name} AS SELECT * FROM {_table(qualified_name)}"
            )
            self._copies[qualified_name] = name
        return self._copies[qualified_name]

    def profile(self, assets: Sequence[AssetStructure]) -> list[AssetProfile]:
        started = time.perf_counter()
        profiles = [self._profile_asset(asset) for asset in assets]
        self._log_batch("profile", len(assets), started)
        return profiles

    def _profile_asset(self, asset: AssetStructure) -> AssetProfile:
        table = self._local(asset.qualified_name)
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
        """Probed by dependent column set. A composite set can be as large as its table
        (millions of rows in TPC-H SF1's lineitem), so it is dropped once its group is done."""
        started = time.perf_counter()
        groups: defaultdict[tuple[str, tuple[str, ...]], list[int]] = defaultdict(list)
        for index, candidate in enumerate(candidates):
            groups[(candidate.dependent_asset, candidate.dependent_columns)].append(index)
        results: dict[int, Containment] = {}
        for (asset, columns), indices in groups.items():
            for index in indices:
                results[index] = self._containment(candidates[index])
            if len(columns) > 1 and (asset, columns) in self._distincts:
                name, _ = self._distincts.pop((asset, columns))
                self._connection.execute(f"DROP TABLE {name}")
        self._log_batch("containment", len(candidates), started)
        return [results[index] for index in range(len(candidates))]

    def _values(self, asset: str, columns: tuple[str, ...], *, distinct: bool) -> str:
        """A query for the non-null value tuples of `columns`, as c0, c1.."""
        selected = ", ".join(f"{_identifier(c)} AS c{i}" for i, c in enumerate(columns))
        not_null = " AND ".join(f"{_identifier(c)} IS NOT NULL" for c in columns)
        unique = "DISTINCT " if distinct else ""
        return f"SELECT {unique}{selected} FROM {self._local(asset)} WHERE {not_null}"

    def _distinct(self, asset: str, columns: tuple[str, ...]) -> tuple[str, int]:
        """A cached temp table of the distinct non-null value tuples of `columns`, and its row
        count. Candidates share columns, so each set is made once."""
        cache_key = (asset, columns)
        if cache_key not in self._distincts:
            self._made += 1
            name = _identifier(f"distinct_{self._made}")
            self._connection.execute(
                f"CREATE TEMP TABLE {name} AS {self._values(asset, columns, distinct=True)}"
            )
            row = self._connection.execute(f"SELECT count(*) FROM {name}").fetchone()
            assert row is not None
            self._distincts[cache_key] = (name, row[0])
        return self._distincts[cache_key]

    def _containment(self, candidate: InclusionCandidate) -> Containment:
        dependent, dependent_distinct = self._distinct(
            candidate.dependent_asset, candidate.dependent_columns
        )
        if len(candidate.referenced_columns) > 1:
            # Read in place rather than cached: an anti join needs no DISTINCT, and a composite
            # Key holds a row for each of its table's rows.
            values = self._values(
                candidate.referenced_asset, candidate.referenced_columns, distinct=False
            )
            referenced = f"({values})"
        else:
            referenced, _ = self._distinct(candidate.referenced_asset, candidate.referenced_columns)
        matches = " AND ".join(f"d.c{i} = r.c{i}" for i in range(len(candidate.dependent_columns)))
        query = f"SELECT count(*) FROM {dependent} d ANTI JOIN {referenced} r ON {matches}"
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
        return Containment(
            candidate=candidate, dependent_distinct=dependent_distinct, missing_distinct=row[0]
        )

    def key_check(self, asset: str, columns: tuple[str, ...]) -> KeyCheck:
        table = self._local(asset)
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
