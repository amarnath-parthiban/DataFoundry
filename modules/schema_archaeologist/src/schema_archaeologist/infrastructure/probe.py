"""DataProbe over DuckDB, which attaches the source read-only through its extensions (ADR 0002).

Source names are untrusted: they only ever reach SQL as quoted identifiers.
"""

import logging
import math
import tempfile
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

from schema_archaeologist.domain.profiles import (
    AssetProfile,
    AttributeAgreement,
    ColumnProfile,
    Containment,
    Dependency,
    HistoryCheck,
    InclusionCandidate,
    KeyCheck,
    Scalar,
)
from schema_archaeologist.domain.sources import DataSource, SourceKind
from schema_archaeologist.domain.structure import AssetStructure
from schema_archaeologist.infrastructure import events
from source_access import attach_read_only
from source_access import identifier as _identifier
from source_access import table as _table

logger = logging.getLogger(__name__)

# DuckDB types whose min and max are taken natively and returned as they are.
_NATIVE_TYPES = (
    "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT",
    "UINTEGER", "UBIGINT", "UHUGEINT", "FLOAT", "DOUBLE", "DECIMAL", "VARCHAR", "BOOLEAN",
)  # fmt: skip
# Ordered natively, but the min and max come back as text: DuckDB needs pytz to hand a
# TIMESTAMP WITH TIME ZONE to Python, and ISO 8601 text keeps its order.
_TEXT_RESULT_TYPES = ("DATE", "TIME", "TIMESTAMP", "UUID", "INTERVAL")

# Kinds whose DuckDB extension reads one snapshot of the server for a whole transaction, so
# tables copied in one agree with each other. SQLite's does not: with a write-ahead log each
# table is still read at its own moment, and without one the transaction locks writers out.
_ONE_MOMENT = (SourceKind.POSTGRESQL, SourceKind.MYSQL)

_DEPENDENCY_SAMPLE = 50_000  # rows per dependency check
# DuckDB's own memory, past which it spills; the process also holds Python objects (ticket
# 020 allows an 8 GB peak working set).
_MEMORY_LIMIT = "4GB"
# A hashed distinct count can only fall short of the true one, by a hash collision: about
# 1e-4 expected at 60 million rows. A shortfall this small is counted again exactly.
_EXACT_GAP = 10
# `is_key` first looks for a duplicate among the rows whose tuple hash is 0 modulo this: equal
# tuples hash alike, so they fall in the slice together. 64 halved TPC-H SF1's Key checks.
_KEY_SLICE = 64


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
        # The copies live in a DuckDB file in a folder of the session's own, compressed (2.5 GB
        # for TPC-H SF10), and past the memory limit DuckDB spills its hash tables there too,
        # so containment stays exact on databases larger than memory (ticket 020).
        with tempfile.TemporaryDirectory(prefix="datafoundry-probe-") as spill:
            connection = duckdb.connect(
                str(Path(spill) / "copies.duckdb"),
                config={
                    "memory_limit": _MEMORY_LIMIT,
                    "temp_directory": spill,
                    # Copies a table in parallel: 6 times faster on TPC-H SF1's `lineitem`.
                    # Every query is order-free; the dependency sample picks rows by content.
                    "preserve_insertion_order": False,
                },
            )
            try:
                connection.execute("SET TimeZone = 'UTC'")
                attach_read_only(connection, source.kind.value, source.url, password)
                yield DuckDbProbeSession(connection, one_moment=source.kind in _ONE_MOMENT)
            finally:
                connection.close()


class DuckDbProbeSession:
    def __init__(self, connection: duckdb.DuckDBPyConnection, *, one_moment: bool = False) -> None:
        self._connection = connection
        self._one_moment = one_moment
        self._copies: dict[str, str] = {}
        self._samples: dict[str, str] = {}
        self._distincts: dict[tuple[str, tuple[str, ...]], tuple[str, int]] = {}
        self._made = 0

    def _local(self, qualified_name: str) -> str:
        """A DuckDB copy of the asset, made on first use: one scan of the source, then every
        query runs on DuckDB's own columnar table instead of the source scanner."""
        # Held in the session's DuckDB file, not in memory: an in-memory copy is stored
        # uncompressed, and spilling it rereads a whole table per query (ticket 020).
        if qualified_name not in self._copies:
            name = _identifier(f"copy_{len(self._copies)}")
            source = _table(self._connection, qualified_name)
            self._connection.execute(f"CREATE TABLE {name} AS SELECT * FROM {source}")
            self._copies[qualified_name] = name
        return self._copies[qualified_name]

    def _sample(self, qualified_name: str) -> str:
        """The asset's dependency sample, drawn once: every pair of a large table used to draw
        it again, which scanned TPC-H SF1's `lineitem` once per pair (issue #149). The rows with
        the smallest whole-row hash: chosen by content, since the copies keep no row order."""
        if qualified_name not in self._samples:
            name = _identifier(f"sample_{len(self._samples)}")
            table = self._local(qualified_name)
            # Columns by name, not the row alias: a column named like the alias would win.
            columns = ", ".join(
                _identifier(column)
                for (column,) in self._connection.execute(
                    f"SELECT column_name FROM (DESCRIBE {table})"
                ).fetchall()
            )
            self._connection.execute(
                f"CREATE TABLE {name} AS SELECT * FROM {table}"
                f" ORDER BY hash({columns}) LIMIT {_DEPENDENCY_SAMPLE}"
            )
            self._samples[qualified_name] = name
        return self._samples[qualified_name]

    def profile(self, assets: Sequence[AssetStructure]) -> list[AssetProfile]:
        started = time.perf_counter()
        if self._one_moment:
            # Otherwise a row written between two copies looks like an orphan (F-12).
            self._connection.execute("BEGIN")
            for asset in assets:
                self._local(asset.qualified_name)
            self._connection.execute("COMMIT")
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
                f"CREATE TABLE {name} AS {self._values(asset, columns, distinct=True)}"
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
        # Distinct hashes, not distinct tuples: about 3 times faster on TPC-H SF10's lineitem.
        row = self._connection.execute(
            f"SELECT count(*), count(*) FILTER (WHERE {any_null}),"
            f" count(DISTINCT hash({names})) FILTER (WHERE NOT ({any_null})) FROM {table}"
        ).fetchone()
        assert row is not None
        row_count, rows_with_null, distinct = row
        if 0 < row_count - rows_with_null - distinct <= _EXACT_GAP:
            exact = self._connection.execute(
                f"SELECT count(*) FROM (SELECT DISTINCT {names} FROM {table}"
                f" WHERE NOT ({any_null}))"
            ).fetchone()
            assert exact is not None
            distinct = exact[0]
        return KeyCheck(
            asset=asset,
            columns=columns,
            row_count=row_count,
            rows_with_null=rows_with_null,
            distinct_count=distinct,
        )

    def is_key(self, asset: str, columns: tuple[str, ...]) -> bool:
        """Exact: a duplicate in the slice is a duplicate in the table, so only the sets with
        none there get the full `key_check` (issue #42)."""
        names = ", ".join(_identifier(c) for c in columns)
        not_null = " AND ".join(f"{_identifier(c)} IS NOT NULL" for c in columns)
        row = self._connection.execute(
            f"SELECT count(*) > count(DISTINCT ({names})) FROM {self._local(asset)}"
            f" WHERE {not_null} AND hash({names}) % {_KEY_SLICE} = 0"
        ).fetchone()
        assert row is not None
        return not row[0] and self.key_check(asset, columns).is_unique

    def attribute_agreement(
        self, candidate: InclusionCandidate, pairs: Sequence[tuple[str, str]]
    ) -> list[AttributeAgreement]:
        started = time.perf_counter()
        child = self._local(candidate.dependent_asset)
        parent = self._local(candidate.referenced_asset)
        join = " AND ".join(
            f"c.{_identifier(d)} = p.{_identifier(r)}"
            for d, r in zip(candidate.dependent_columns, candidate.referenced_columns, strict=True)
        )
        parts = []
        for c, p in pairs:
            both = f"c.{_identifier(c)} IS NOT NULL AND p.{_identifier(p)} IS NOT NULL"
            equal = f"c.{_identifier(c)} = p.{_identifier(p)}"
            parts += [
                f"count(*) FILTER (WHERE {both})",
                f"count(*) FILTER (WHERE {both} AND {equal})",
            ]
        failure = None
        try:
            row = self._connection.execute(
                f"SELECT {', '.join(parts)} FROM {child} c JOIN {parent} p ON {join}"
            ).fetchone()
        except duckdb.Error as error:  # a pair of types DuckDB cannot compare: no claim
            failure, row = type(error).__name__, (0,) * len(parts)
        assert row is not None
        self._log_batch("attribute agreement", len(pairs), started)
        return [
            AttributeAgreement(
                dependent_asset=candidate.dependent_asset,
                dependent_column=c,
                referenced_asset=candidate.referenced_asset,
                referenced_column=p,
                joined_rows=row[2 * i],
                equal_rows=row[2 * i + 1],
                error=failure,
            )
            for i, (c, p) in enumerate(pairs)
        ]

    def history_check(self, asset: str, entity: str, start: str, end: str) -> HistoryCheck:
        """Each interval against the latest end among its entity's earlier intervals."""
        e, s, n = _identifier(entity), _identifier(start), _identifier(end)
        failure = None
        try:
            row = self._connection.execute(
                "SELECT count(*), count(DISTINCT e), count(*) FILTER (WHERE s < prev_end),"
                " count(*) FILTER (WHERE s > prev_end + INTERVAL 1 DAY) FROM ("
                f"SELECT {e} AS e, {s} AS s, max({n}) OVER (PARTITION BY {e} ORDER BY {s}, {n}"
                " ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prev_end"
                f" FROM {self._local(asset)}"
                f" WHERE {e} IS NOT NULL AND {s} IS NOT NULL AND {n} IS NOT NULL)"
            ).fetchone()
        except duckdb.Error as error:
            failure, row = type(error).__name__, (0, 0, 0, 0)
        assert row is not None
        return HistoryCheck(
            asset=asset,
            entity=entity,
            start=start,
            end=end,
            interval_count=row[0],
            entity_count=row[1],
            overlap_count=row[2],
            gap_count=row[3],
            error=failure,
        )

    def dependencies(self, pairs: Sequence[tuple[str, str, str]]) -> list[Dependency]:
        """For each `(asset, determinant, dependent)`: the rows outside each determinant
        group's most common dependent value (the g3 error of the dependency). A pair that
        cannot be checked has zero counts and its error. Tables over `_DEPENDENCY_SAMPLE`
        rows are sampled, the rows with the smallest whole-row hash, so the counts are the
        sample's."""
        started = time.perf_counter()
        found = []
        for asset, determinant, dependent in pairs:
            a, b = _identifier(determinant), _identifier(dependent)
            # shortcut: a sample can hide a violation, so a large table may report a dependency
            # that the whole table breaks; check the whole table when a Finding matters.
            failure = None
            try:
                sample = self._sample(asset)
                row = self._connection.execute(
                    f"WITH g AS (SELECT {a} AS a, {b} AS b, count(*) AS c FROM {sample}"
                    f" WHERE {a} IS NOT NULL GROUP BY {a}, {b}),"
                    " h AS (SELECT a, sum(c) AS c, max(c) AS m FROM g GROUP BY a)"
                    " SELECT sum(c), count(*), sum(c) - sum(m), (SELECT count(DISTINCT b) FROM g)"
                    " FROM h"
                ).fetchone()
            except duckdb.Error as error:  # only the pair is lost, not the run
                failure, row = type(error).__name__, (0, 0, 0, 0)
            assert row is not None
            found.append(
                Dependency(
                    asset=asset,
                    determinant=determinant,
                    dependent=dependent,
                    row_count=int(row[0] or 0),  # NULL when no determinant is present
                    determinant_distinct=row[1],
                    dependent_distinct=row[3],
                    violating_rows=int(row[2] or 0),
                    error=failure,
                )
            )
        self._log_batch("dependencies", len(pairs), started)
        return found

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
