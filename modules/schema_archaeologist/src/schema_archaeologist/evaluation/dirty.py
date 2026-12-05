"""Dirty variants of the benchmarks (ticket 008), built on PostgreSQL.

A dirty variant is a copy of a benchmark's stripped database (`CREATE DATABASE ... TEMPLATE`)
with orphaned values injected under a recorded subset of its true Relationships. Of the true
single-column Relationships whose dependent column is an integer or text column, has at least 20
non-null rows (so one changed row is at most 5%) and is in no true Key, a seeded draw picks one
to violate and a third of the rest to orphan. Each gets orphans in 1-5% of its non-null rows,
drawn from a pool of about as many new distinct values (so containment by distinct values drops
by about the same rate). The violated one is
then declared again, as a foreign key `NOT VALID` with a unique constraint on its referenced
column, so the run reconciles one declaration that the data breaks. One more column, outside
every true Key and Relationship, with at least 20 non-null rows and two values, is overwritten
with one of its values in every row: a dead column (issue #39). Everything else stays as
stripped. Inference still runs blind to the one declaration.

The variant's database is `datafoundry_bench_<name>_dirty_<identity[:12]>`, built once like a
clean benchmark; its manifest (what was injected) is stored in the database's comment.
"""

import hashlib
import json
import random
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
from psycopg import sql
from pydantic import BaseModel, ConfigDict
from sqlalchemy.engine import URL, make_url

from schema_archaeologist.domain.sources import new_data_source
from schema_archaeologist.domain.structure import DeclaredRelationship
from schema_archaeologist.evaluation.benchmarks import Benchmark, BenchmarkError, PreparedDatabase
from schema_archaeologist.evaluation.postgres import _admin, _conninfo, _without_password

# Changing how a variant is built or drawn changes this, so existing variants are rebuilt.
DIRTY_VERSION = "3"
SEED = 8
_COMPLETE = "datafoundry dirty variant: "
_RATES = (0.01, 0.02, 0.03, 0.04, 0.05)
_INTEGER = {"smallint", "integer", "bigint"}
_COPYABLE = ("smallint", "integer", "bigint", "text", "character varying")
_MIN_ROWS = 20
# What the issue #39 injections add. Their `datafoundry_` prefix keeps later draws off them.
_DUPLICATE = "datafoundry_duplicate"
_DEPENDENT = "datafoundry_dependent"
_HISTORY = "datafoundry_history"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Injection(_Frozen):
    relationship: DeclaredRelationship
    rate: float  # the drawn share of the dependent column's non-null rows to change
    non_null: int
    rows: int  # changed: the rate times non_null, rounded, at least one and at most 5%
    orphans: int  # distinct orphaned values


class DeadColumn(_Frozen):
    asset: str
    column: str
    rows: int  # every one now holds the same value


class SuspiciousLink(_Frozen):
    relationship: (
        DeclaredRelationship  # declared NOT VALID, with fewer than half its values matched
    )
    dependent_distinct: int
    missing_distinct: int


class DuplicatedAttribute(_Frozen):
    relationship: DeclaredRelationship  # child -> parent, a true Relationship
    parent_column: str
    child_column: str  # added; equals parent_column on every joined row
    rows: int  # joined rows


class History(_Frozen):
    asset: str  # a new table
    entity: str
    start: str
    end: str
    rows: int
    overlaps: int  # intervals moved to start before their predecessor ends
    gaps: int  # intervals moved to start over a day after their predecessor ends


class Denormalized(_Frozen):
    asset: str
    determinant: str
    dependent: str  # added; a function of the determinant with fewer values
    rows: int  # non-null determinants


class DirtyManifest(_Frozen):
    version: str = DIRTY_VERSION
    seed: int
    orphaned: tuple[Injection, ...]
    violated: Injection | None  # declared again, NOT VALID, so the declaration is violated
    dead: DeadColumn | None
    suspicious: SuspiciousLink | None = None
    duplicated: DuplicatedAttribute | None = None
    history: History | None = None
    denormalized: Denormalized | None = None


@dataclass(frozen=True)
class DirtyDatabase:
    prepared: PreparedDatabase
    manifest: DirtyManifest


@dataclass(frozen=True)
class Column:
    """What the draw needs to know about a dependent column."""

    type_name: str  # format_type(), e.g. "character varying(40)"
    max_length: int | None
    non_null: int
    distinct: int


def eligible(
    benchmark: Benchmark, columns: dict[tuple[str, str], Column]
) -> list[DeclaredRelationship]:
    """True single-column Relationships that can take orphans without touching a true Key, in
    a stable order. One per dependent column."""
    in_keys = {(k.asset, c) for k in benchmark.ground_truth.keys for c in k.columns}
    chosen: dict[tuple[str, str], DeclaredRelationship] = {}
    for r in sorted(
        benchmark.ground_truth.relationships,
        key=lambda r: (r.from_asset, r.from_columns, r.to_asset, r.to_columns),
    ):
        if len(r.from_columns) != 1:
            continue
        place = (r.from_asset, r.from_columns[0])
        column = columns.get(place)
        if column is None or place in in_keys or place in chosen or column.non_null < _MIN_ROWS:
            continue
        family = column.type_name.split("(")[0]
        text = family in {"text", "character varying", "character", "bpchar"}
        if family not in _INTEGER and not (text and (column.max_length or 3) >= 3):
            continue
        chosen[place] = r
    return list(chosen.values())


def draw(
    benchmark: Benchmark, columns: dict[tuple[str, str], Column], seed: int = SEED
) -> tuple[list[tuple[DeclaredRelationship, float]], tuple[DeclaredRelationship, float] | None]:
    """The seeded choice: which Relationships to orphan and which to violate, with rates."""
    pool = eligible(benchmark, columns)
    rng = random.Random(f"{seed}:{benchmark.name}")  # noqa: S311 - a reproducible draw, not a secret
    rng.shuffle(pool)
    if not pool:
        return [], None
    violated, rest = pool[0], pool[1:]
    orphaned = rest[: max(1, round(len(rest) / 3))] if rest else []
    return [(r, rng.choice(_RATES)) for r in orphaned], (violated, rng.choice(_RATES))


def identity(clean: PreparedDatabase, seed: int = SEED) -> str:
    return hashlib.sha256(f"{DIRTY_VERSION}:{clean.sha256}:{seed}".encode()).hexdigest()


def _table(asset: str) -> sql.Composed:
    schema, _, table = asset.partition(".")
    return sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(table))


def _columns(connection: psycopg.Connection, benchmark: Benchmark) -> dict[tuple[str, str], Column]:
    places = {
        (r.from_asset, r.from_columns[0])
        for r in benchmark.ground_truth.relationships
        if len(r.from_columns) == 1
    }
    columns = {}
    for asset, name in sorted(places):
        schema, _, table = asset.partition(".")
        found = connection.execute(
            "SELECT format_type(a.atttypid, a.atttypmod), c.character_maximum_length "
            "FROM pg_attribute a JOIN information_schema.columns c "
            "ON c.table_schema = %s AND c.table_name = %s AND c.column_name = a.attname "
            "WHERE a.attrelid = to_regclass(%s) AND a.attname = %s",
            (schema, table, f'"{schema}"."{table}"', name),
        ).fetchone()
        if found is None:
            continue
        counts = connection.execute(
            sql.SQL("SELECT count({c}), count(DISTINCT {c}) FROM {t}").format(
                c=sql.Identifier(name), t=_table(asset)
            )
        ).fetchone()
        assert counts is not None
        columns[(asset, name)] = Column(found[0], found[1], counts[0], counts[1])
    return columns


def _inject(
    connection: psycopg.Connection,
    relationship: DeclaredRelationship,
    rate: float,
    column: Column,
    seed: int,
) -> Injection:
    dependent, referenced = relationship.from_columns[0], relationship.to_columns[0]
    rows = max(1, min(round(rate * column.non_null), int(0.05 * column.non_null)))
    orphans = min(rows, max(1, round(rate * column.distinct)))
    integer = column.type_name.split("(")[0] in _INTEGER
    values: list[int] | list[str]
    if integer:
        top = connection.execute(
            sql.SQL(
                "SELECT greatest((SELECT max({d}) FROM {dt}), (SELECT max({r}) FROM {rt}))"
            ).format(
                d=sql.Identifier(dependent),
                dt=_table(relationship.from_asset),
                r=sql.Identifier(referenced),
                rt=_table(relationship.to_asset),
            )
        ).fetchone()
        start = int(top[0]) if top and top[0] is not None else 0
        values = [start + i for i in range(1, orphans + 1)]
    else:
        values = [f"~{_base36(i)}" for i in range(1, orphans + 1)]
    changed = connection.execute(
        sql.SQL(
            "WITH chosen AS ("
            " SELECT tableoid AS part, ctid AS row_id,"
            " row_number() OVER (ORDER BY md5(tableoid::text || ctid::text || %s)) AS n"
            " FROM {t} WHERE {c} IS NOT NULL)"
            " UPDATE {t} AS target SET {c} = (%s::{array})[1 + (chosen.n - 1) %% %s]"
            " FROM chosen WHERE target.tableoid = chosen.part"
            " AND target.ctid = chosen.row_id AND chosen.n <= %s"
        ).format(
            t=_table(relationship.from_asset),
            c=sql.Identifier(dependent),
            array=sql.SQL("bigint[]" if integer else "text[]"),
        ),
        (str(seed), values, orphans, rows),
    ).rowcount
    missing = connection.execute(
        sql.SQL(
            "SELECT count(DISTINCT d.{d}) FROM {dt} d WHERE d.{d} IS NOT NULL"
            " AND NOT EXISTS (SELECT 1 FROM {rt} r WHERE r.{r} = d.{d})"
        ).format(
            d=sql.Identifier(dependent),
            dt=_table(relationship.from_asset),
            r=sql.Identifier(referenced),
            rt=_table(relationship.to_asset),
        )
    ).fetchone()
    if changed != rows or missing is None or missing[0] != orphans:
        raise BenchmarkError(
            f"Injecting orphans into {relationship.describe()} changed {changed} rows and left "
            f"{missing[0] if missing else '?'} orphans, expected {rows} and {orphans}."
        )
    return Injection(
        relationship=relationship, rate=rate, non_null=column.non_null, rows=rows, orphans=orphans
    )


def _base36(number: int) -> str:
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while number:
        number, rest = divmod(number, 36)
        out = digits[rest] + out
    return out or "0"


def _declare(connection: psycopg.Connection, relationship: DeclaredRelationship) -> None:
    referenced = sql.SQL(", ").join(sql.Identifier(c) for c in relationship.to_columns)
    connection.execute(
        sql.SQL("ALTER TABLE {rt} ADD CONSTRAINT datafoundry_dirty_key UNIQUE ({r})").format(
            rt=_table(relationship.to_asset), r=referenced
        )
    )
    connection.execute(
        sql.SQL(
            "ALTER TABLE {dt} ADD CONSTRAINT datafoundry_dirty_violated FOREIGN KEY ({d})"
            " REFERENCES {rt} ({r}) NOT VALID"
        ).format(
            dt=_table(relationship.from_asset),
            d=sql.SQL(", ").join(sql.Identifier(c) for c in relationship.from_columns),
            rt=_table(relationship.to_asset),
            r=referenced,
        )
    )


def _free_places(
    connection: psycopg.Connection,
    benchmark: Benchmark,
    seed: int,
    tag: str,
    types: tuple[str, ...] | None = None,
) -> list[tuple[str, str]]:
    """Columns outside every true Key and Relationship (of the given information_schema data
    types), in an order seeded by the database's name and the tag."""
    truth = benchmark.ground_truth
    used = (
        {(k.asset, c) for k in truth.keys for c in k.columns}
        | {(r.from_asset, c) for r in truth.relationships for c in r.from_columns}
        | {(r.to_asset, c) for r in truth.relationships for c in r.to_columns}
    )
    assets = sorted({k.asset for k in truth.keys} | {r.from_asset for r in truth.relationships})
    places = [
        (asset, name)
        for asset in assets
        for (name, data_type) in connection.execute(
            "SELECT column_name, data_type FROM information_schema.columns"
            " WHERE table_schema = %s AND table_name = %s AND is_generated = 'NEVER'"
            " ORDER BY ordinal_position",
            asset.split(".", 1),
        ).fetchall()
        if (asset, name) not in used
        and not name.startswith("datafoundry_")
        and (types is None or data_type in types)
    ]
    random.Random(f"{seed}:{benchmark.name}:{tag}").shuffle(places)  # noqa: S311 - reproducible
    return places


def _kill(connection: psycopg.Connection, benchmark: Benchmark, seed: int) -> DeadColumn | None:
    """Overwrite one column outside every true Key and Relationship with one of its values, the
    first that qualifies in a seeded order."""
    places = _free_places(connection, benchmark, seed, "dead")
    count = "SELECT count(*), count({c}), count(DISTINCT {c}) FROM {t}"
    for asset, name in places:
        c, t = sql.Identifier(name), _table(asset)
        dead = None
        try:
            # A savepoint: a type without equality, or a CHECK constraint, can refuse.
            with connection.transaction():
                before = connection.execute(sql.SQL(count).format(c=c, t=t)).fetchone()
                if before is None or before[1] < _MIN_ROWS or before[2] < 2:
                    raise psycopg.Rollback
                # User triggers (Pagila's last_update) would change other columns too.
                connection.execute(sql.SQL("ALTER TABLE {t} DISABLE TRIGGER USER").format(t=t))
                connection.execute(
                    sql.SQL(
                        "UPDATE {t} SET {c} = (SELECT {c} FROM {t} WHERE {c} IS NOT NULL"
                        " ORDER BY md5(tableoid::text || ctid::text) LIMIT 1)"
                    ).format(c=c, t=t)
                )
                connection.execute(sql.SQL("ALTER TABLE {t} ENABLE TRIGGER USER").format(t=t))
                after = connection.execute(sql.SQL(count).format(c=c, t=t)).fetchone()
                if after != (before[0], before[0], 1):
                    raise psycopg.Rollback
                dead = DeadColumn(asset=asset, column=name, rows=before[0])
        except psycopg.Error:
            continue
        if dead:
            return dead
    return None


def _stats(connection: psycopg.Connection, asset: str, column: str) -> tuple[int, int]:
    found = connection.execute(
        sql.SQL("SELECT count({c}), count(DISTINCT {c}) FROM {t}").format(
            c=sql.Identifier(column), t=_table(asset)
        )
    ).fetchone()
    assert found is not None
    return found[0], found[1]


def _column_type(connection: psycopg.Connection, asset: str, column: str) -> str:
    schema, _, table = asset.partition(".")
    found = connection.execute(
        "SELECT format_type(atttypid, atttypmod) FROM pg_attribute"
        " WHERE attrelid = to_regclass(%s) AND attname = %s",
        (f'"{schema}"."{table}"', column),
    ).fetchone()
    assert found is not None
    return str(found[0])


def _add_column(
    connection: psycopg.Connection, asset: str, column: str, type_name: str, fill: sql.Composed
) -> None:
    """Add a column and fill it with one UPDATE; user triggers (Pagila's last_update) are off."""
    t = _table(asset)
    connection.execute(
        sql.SQL("ALTER TABLE {t} ADD COLUMN {c} {ty}").format(
            t=t, c=sql.Identifier(column), ty=sql.SQL(type_name)
        )
    )
    connection.execute(sql.SQL("ALTER TABLE {t} DISABLE TRIGGER USER").format(t=t))
    connection.execute(fill)
    connection.execute(sql.SQL("ALTER TABLE {t} ENABLE TRIGGER USER").format(t=t))


def _duplicate(
    connection: psycopg.Connection,
    benchmark: Benchmark,
    seed: int,
    skip: set[tuple[str, str]],
) -> DuplicatedAttribute | None:
    """Copy a repeating non-key column of a parent into its child through a true Relationship
    that the other injections left alone: the child column then always equals the parent's."""
    truth = benchmark.ground_truth
    links = [
        r
        for r in sorted(
            truth.relationships,
            key=lambda r: (r.from_asset, r.from_columns, r.to_asset, r.to_columns),
        )
        if len(r.from_columns) == 1 and r.from_asset != r.to_asset and _place(r) not in skip
    ]
    random.Random(f"{seed}:{benchmark.name}:dup").shuffle(links)  # noqa: S311 - reproducible
    free = _free_places(connection, benchmark, seed, "dup", _COPYABLE)
    for r in links:
        parents = [name for asset, name in free if asset == r.to_asset]
        for parent in parents:
            non_null, distinct = _stats(connection, r.to_asset, parent)
            if non_null < _MIN_ROWS or not 2 <= distinct <= non_null // 2:
                continue
            fill = sql.SQL(
                "UPDATE {ct} AS c SET {d} = p.{pc} FROM {pt} AS p WHERE c.{fk} = p.{pk}"
            ).format(
                ct=_table(r.from_asset),
                d=sql.Identifier(_DUPLICATE),
                pc=sql.Identifier(parent),
                pt=_table(r.to_asset),
                fk=sql.Identifier(r.from_columns[0]),
                pk=sql.Identifier(r.to_columns[0]),
            )
            found = None
            try:
                with connection.transaction():
                    _add_column(
                        connection,
                        r.from_asset,
                        _DUPLICATE,
                        _column_type(connection, r.to_asset, parent),
                        fill,
                    )
                    joined, varied = _stats(connection, r.from_asset, _DUPLICATE)
                    if joined < _MIN_ROWS or varied < 2:
                        raise psycopg.Rollback
                    found = DuplicatedAttribute(
                        relationship=r, parent_column=parent, child_column=_DUPLICATE, rows=joined
                    )
            except psycopg.Error:
                continue
            if found:
                return found
    return None


def _denormalize(
    connection: psycopg.Connection, benchmark: Benchmark, seed: int
) -> Denormalized | None:
    """Add a column that is a function of a repeating non-key column and has fewer values: an
    exact functional dependency, as in a city and its state."""
    for asset, name in _free_places(connection, benchmark, seed, "dep", _COPYABLE):
        non_null, distinct = _stats(connection, asset, name)
        if non_null < _MIN_ROWS or not 4 <= distinct <= non_null // 2:
            continue
        fill = sql.SQL(
            "UPDATE {t} SET {d} = ((hashtext({a}::text)::bigint & 2147483647) % {k})::text"
            " WHERE {a} IS NOT NULL"
        ).format(
            t=_table(asset),
            d=sql.Identifier(_DEPENDENT),
            a=sql.Identifier(name),
            k=sql.Literal(distinct // 2),
        )
        found = None
        try:
            with connection.transaction():
                _add_column(connection, asset, _DEPENDENT, "text", fill)
                if _stats(connection, asset, _DEPENDENT)[1] < 2:
                    raise psycopg.Rollback
                found = Denormalized(
                    asset=asset, determinant=name, dependent=_DEPENDENT, rows=non_null
                )
        except psycopg.Error:
            continue
        if found:
            return found
    return None


def _history(connection: psycopg.Connection, benchmark: Benchmark) -> History | None:
    """A new `(entity, start, end)` table: 30 entities with three back-to-back intervals each,
    one interval moved to overlap its predecessor and one moved to leave a gap."""
    assets = sorted({k.asset for k in benchmark.ground_truth.keys})
    if not assets:
        return None
    asset = f"{assets[0].split('.', 1)[0]}.{_HISTORY}"
    connection.execute(
        sql.SQL("CREATE TABLE {t} (entity text, valid_from date, valid_to date)").format(
            t=_table(asset)
        )
    )
    connection.execute(
        sql.SQL(
            "INSERT INTO {t} SELECT 'E' || lpad(e::text, 2, '0'),"
            " DATE '2000-01-01' + k * 100 + shift, DATE '2000-01-01' + (k + 1) * 100"
            " FROM generate_series(1, 30) e, generate_series(0, 2) k,"
            " LATERAL (SELECT CASE WHEN e = 1 AND k = 1 THEN -10"
            " WHEN e = 2 AND k = 2 THEN 30 ELSE 0 END AS shift) s"
        ).format(t=_table(asset))
    )
    return History(
        asset=asset,
        entity="entity",
        start="valid_from",
        end="valid_to",
        rows=90,
        overlaps=1,
        gaps=1,
    )


def _suspect(
    connection: psycopg.Connection, benchmark: Benchmark, seed: int
) -> SuspiciousLink | None:
    """A foreign key `NOT VALID`, from an integer column outside every true Key and
    Relationship onto a true single-column integer Key of another table, that fewer than half
    of the column's distinct values match. The Key side is declared unique too."""
    keys = [k for k in benchmark.ground_truth.keys if len(k.columns) == 1]
    parents = [
        (k.asset, k.columns[0])
        for k in keys
        if _column_type(connection, k.asset, k.columns[0]).split("(")[0] in _INTEGER
    ]
    random.Random(f"{seed}:{benchmark.name}:link").shuffle(parents)  # noqa: S311 - reproducible
    for asset, name in _free_places(connection, benchmark, seed, "link", tuple(_INTEGER)):
        non_null, _ = _stats(connection, asset, name)
        if non_null < _MIN_ROWS:
            continue
        for parent_asset, parent_column in parents:
            if parent_asset == asset:
                continue
            found = connection.execute(
                sql.SQL(
                    "SELECT count(DISTINCT d.{c}), count(DISTINCT CASE WHEN r.{k} IS NULL"
                    " THEN d.{c} END) FROM {t} d LEFT JOIN {pt} r ON r.{k} = d.{c}"
                    " WHERE d.{c} IS NOT NULL"
                ).format(
                    c=sql.Identifier(name),
                    k=sql.Identifier(parent_column),
                    t=_table(asset),
                    pt=_table(parent_asset),
                )
            ).fetchone()
            if found is None or found[0] < 2 or found[1] * 2 <= found[0]:
                continue
            relationship = DeclaredRelationship(
                from_asset=asset,
                from_columns=(name,),
                to_asset=parent_asset,
                to_columns=(parent_column,),
            )
            connection.execute(
                sql.SQL(
                    "ALTER TABLE {pt} ADD CONSTRAINT datafoundry_dirty_suspect_key UNIQUE ({k})"
                ).format(pt=_table(parent_asset), k=sql.Identifier(parent_column))
            )
            connection.execute(
                sql.SQL(
                    "ALTER TABLE {t} ADD CONSTRAINT datafoundry_dirty_suspect FOREIGN KEY ({c})"
                    " REFERENCES {pt} ({k}) NOT VALID"
                ).format(
                    t=_table(asset),
                    c=sql.Identifier(name),
                    pt=_table(parent_asset),
                    k=sql.Identifier(parent_column),
                )
            )
            return SuspiciousLink(
                relationship=relationship, dependent_distinct=found[0], missing_distinct=found[1]
            )
    return None


def _build(benchmark: Benchmark, url: URL, seed: int) -> DirtyManifest:
    with psycopg.connect(_conninfo(url), autocommit=False) as connection:
        columns = _columns(connection, benchmark)
        orphaned, violated = draw(benchmark, columns, seed)
        injected = [_inject(connection, r, rate, columns[_place(r)], seed) for r, rate in orphaned]
        broken = None
        if violated:
            broken = _inject(
                connection, violated[0], violated[1], columns[_place(violated[0])], seed
            )
        # Before the declaration: its NOT VALID foreign key rechecks rows this transaction
        # changed, so an update to the orphans' table would fail on them.
        dead = _kill(connection, benchmark, seed)
        skip = {_place(r) for r, _ in orphaned} | ({_place(violated[0])} if violated else set())
        duplicated = _duplicate(connection, benchmark, seed, skip)
        denormalized = _denormalize(connection, benchmark, seed)
        history = _history(connection, benchmark)
        if violated:
            _declare(connection, violated[0])
        suspicious = _suspect(connection, benchmark, seed)
        connection.commit()
    return DirtyManifest(
        seed=seed,
        orphaned=tuple(injected),
        violated=broken,
        dead=dead,
        suspicious=suspicious,
        duplicated=duplicated,
        history=history,
        denormalized=denormalized,
    )


def _place(relationship: DeclaredRelationship) -> tuple[str, str]:
    return relationship.from_asset, relationship.from_columns[0]


def prepare_dirty(
    benchmark: Benchmark, clean: PreparedDatabase, server_url: str, seed: int = SEED
) -> DirtyDatabase:
    """The benchmark's dirty variant, copied from its stripped database the first time."""
    if clean.engine != "postgresql":
        raise BenchmarkError("Dirty variants are built on PostgreSQL.")
    digest = identity(clean, seed)
    name = f"datafoundry_bench_{benchmark.name}_dirty_{digest[:12]}"
    template = make_url(clean.source.url).database or ""
    with _admin(server_url) as admin:
        found = admin.execute(
            "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = %s",
            (name,),
        ).fetchone()
        comment = found[0] if found else None
        if comment is None or not comment.startswith(_COMPLETE):
            if found is not None:
                admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
            admin.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
                    sql.Identifier(name), sql.Identifier(template)
                )
            )
            try:
                manifest = _build(benchmark, make_url(server_url).set(database=name), seed)
            except BaseException:
                admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
                raise
            comment = _COMPLETE + manifest.model_dump_json()
            admin.execute(
                sql.SQL("COMMENT ON DATABASE {} IS {}").format(
                    sql.Identifier(name), sql.Literal(comment)
                )
            )
    manifest = DirtyManifest.model_validate(json.loads(comment.removeprefix(_COMPLETE)))
    url = make_url(server_url).set(database=name)
    source = new_data_source(
        id=uuid4(),
        name=benchmark.name,
        url=_without_password(url),
        password_env=None,
        added_at=datetime.now(UTC),
    )
    prepared = PreparedDatabase(
        source=source, password=clean.password, sha256=digest, engine="postgresql"
    )
    return DirtyDatabase(prepared=prepared, manifest=manifest)
