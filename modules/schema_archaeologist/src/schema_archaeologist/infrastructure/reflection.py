"""SchemaReader over SQLAlchemy reflection, for PostgreSQL and SQLite, on read-only connections.

A PostgreSQL partition is not a data asset of its own: its partitioned table is. Partitions are
left out, and a foreign key that every partition of a table declares is reported on the table.
A materialized view that was never populated has no data to read, so it is left out too.
"""

import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.dialects.postgresql import DOMAIN
from sqlalchemy.engine import Inspector, make_url
from sqlalchemy.engine.reflection import ObjectKind
from sqlalchemy.pool import NullPool

from schema_archaeologist.domain.sources import DataSource, SourceKind
from schema_archaeologist.domain.structure import (
    AssetStructure,
    ColumnStructure,
    DeclaredKey,
    DeclaredRelationship,
    SnapshotStructure,
)

_SYSTEM_SCHEMAS = {"information_schema", "pg_catalog", "pg_toast", "temp"}


def read_only_engine(source: DataSource, password: str | None) -> Engine:
    """Rule 9: every connection to a DataSource is read-only, whatever the role allows."""
    url = make_url(source.url)
    if source.kind is SourceKind.SQLITE:
        path = Path(url.database or "").resolve()
        uri = f"{path.as_uri()}?mode=ro"
        return create_engine(
            "sqlite://", creator=lambda: sqlite3.connect(uri, uri=True), poolclass=NullPool
        )
    return create_engine(
        url.set(drivername="postgresql+psycopg", password=password),
        connect_args={"options": "-c default_transaction_read_only=on"},
        poolclass=NullPool,
    )


class SqlAlchemySchemaReader:
    def read(self, source: DataSource, password: str | None) -> SnapshotStructure:
        engine = read_only_engine(source, password)
        try:
            inspector = inspect(engine)
            assets: list[AssetStructure] = []
            keys: list[DeclaredKey] = []
            relationships: list[DeclaredRelationship] = []
            postgresql = engine.dialect.name == "postgresql"
            partitions = _partitions(engine) if postgresql else {}
            unpopulated = _unpopulated(engine) if postgresql else set()
            for schema in inspector.get_schema_names():
                if schema in _SYSTEM_SCHEMAS or schema.startswith(("pg_toast", "pg_temp")):
                    continue
                assets += _assets(inspector, schema)
                keys += _keys(inspector, schema)
                relationships += _relationships(inspector, schema)
            assets = [a for a in assets if a.qualified_name not in unpopulated]
            if partitions:
                assets = [a for a in assets if a.qualified_name not in partitions]
                keys = [k for k in keys if k.asset not in partitions]
                relationships = _lift(relationships, partitions)
            return SnapshotStructure(
                assets=tuple(assets), keys=tuple(keys), relationships=tuple(relationships)
            )
        finally:
            engine.dispose()


_PARTITIONS = text("""
    WITH RECURSIVE tree AS (
        SELECT i.inhrelid AS partition, i.inhparent AS root
        FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
        WHERE c.relispartition
        UNION ALL
        SELECT tree.partition, i.inhparent
        FROM tree JOIN pg_inherits i ON i.inhrelid = tree.root
        JOIN pg_class c ON c.oid = i.inhrelid
        WHERE c.relispartition
    )
    SELECT pn.nspname || '.' || p.relname, rn.nspname || '.' || r.relname, p.relkind
    FROM tree
    JOIN pg_class p ON p.oid = tree.partition JOIN pg_namespace pn ON pn.oid = p.relnamespace
    JOIN pg_class r ON r.oid = tree.root JOIN pg_namespace rn ON rn.oid = r.relnamespace
    WHERE NOT r.relispartition
""")


_UNPOPULATED = text("""
    SELECT n.nspname || '.' || c.relname
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.relkind = 'm' AND NOT c.relispopulated
""")


def _unpopulated(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(_UNPOPULATED).scalars())


def _partitions(engine: Engine) -> dict[str, tuple[str, bool]]:
    """Each partition's qualified name: its top-level partitioned table, and whether it is a
    leaf (holds rows itself) rather than partitioned again."""
    with engine.connect() as connection:
        return {
            partition: (root, kind == "r")
            for partition, root, kind in connection.execute(_PARTITIONS)
        }


def _lift(
    relationships: list[DeclaredRelationship], partitions: dict[str, tuple[str, bool]]
) -> list[DeclaredRelationship]:
    """Drop partitions' foreign keys, reporting one on the partitioned table when every leaf
    partition declares it."""
    leaves: dict[str, int] = defaultdict(int)
    for root, leaf in partitions.values():
        leaves[root] += leaf
    declared: dict[DeclaredRelationship, set[str]] = defaultdict(set)
    kept = []
    for relationship in relationships:
        if relationship.from_asset not in partitions:
            kept.append(relationship)
            continue
        root, leaf = partitions[relationship.from_asset]
        if leaf:
            on_root = relationship.model_copy(update={"from_asset": root})
            declared[on_root].add(relationship.from_asset)
    everywhere = [r for r, by in declared.items() if len(by) == leaves[r.from_asset]]
    return kept + [r for r in everywhere if r not in kept]


def _assets(inspector: Inspector, schema: str) -> list[AssetStructure]:
    kinds = dict.fromkeys(inspector.get_table_names(schema), "table")
    kinds |= dict.fromkeys(inspector.get_view_names(schema), "view")
    if inspector.dialect.name == "postgresql":
        kinds |= dict.fromkeys(inspector.get_materialized_view_names(schema), "materialized_view")
    columns = inspector.get_multi_columns(schema=schema, kind=ObjectKind.ANY)
    return [
        AssetStructure(
            qualified_name=f"{schema}.{name}",
            kind=kinds[name],  # type: ignore[arg-type]
            columns=tuple(
                ColumnStructure(
                    name=column["name"],
                    ordinal=ordinal,
                    data_type=_type_name(column["type"]),
                    nullable=bool(column["nullable"]),
                )
                for ordinal, column in enumerate(columns.get((schema, name), []))
            ),
        )
        for name in kinds
    ]


def _type_name(column_type: Any) -> str:
    # A domain holds its base type's values, so it takes that type's name (issue #54).
    while isinstance(column_type, DOMAIN):
        column_type = column_type.data_type
    try:
        return str(column_type)
    except Exception:  # a reflected type the dialect cannot render, such as NullType
        return type(column_type).__name__


def _keys(inspector: Inspector, schema: str) -> list[DeclaredKey]:
    keys: list[DeclaredKey] = []
    for (_, table), pk in inspector.get_multi_pk_constraint(schema=schema).items():
        if pk["constrained_columns"]:
            keys.append(_key(schema, table, pk["constrained_columns"], "primary"))
    for (_, table), uniques in inspector.get_multi_unique_constraints(schema=schema).items():
        keys += [_key(schema, table, u["column_names"], "unique") for u in uniques]
    # SQLite keeps inline UNIQUE constraints as internal auto indexes, hidden by default.
    extra: dict[str, Any] = (
        {"include_auto_indexes": True} if inspector.dialect.name == "sqlite" else {}
    )
    for (_, table), indexes in inspector.get_multi_indexes(schema=schema, **extra).items():
        keys += [
            _key(schema, table, index["column_names"], "unique")  # type: ignore[arg-type]
            for index in indexes
            # expression indexes have a None column name; they declare no column Key
            if index["unique"] and None not in index["column_names"]
        ]
    return keys


def _key(schema: str, table: str, columns: list[str], kind: str) -> DeclaredKey:
    return DeclaredKey(asset=f"{schema}.{table}", columns=tuple(columns), kind=kind)  # type: ignore[arg-type]


def _relationships(inspector: Inspector, schema: str) -> list[DeclaredRelationship]:
    # PostgreSQL omits the referred schema when it is on the search path, i.e. the default one
    default = inspector.default_schema_name
    return [
        DeclaredRelationship(
            from_asset=f"{schema}.{table}",
            from_columns=tuple(fk["constrained_columns"]),
            to_asset=f"{fk['referred_schema'] or default}.{fk['referred_table']}",
            to_columns=tuple(fk["referred_columns"]),
        )
        for (_, table), fks in inspector.get_multi_foreign_keys(schema=schema).items()
        for fk in fks
    ]
