"""SchemaReader for the sources DuckDB attaches without SQLAlchemy: MySQL and MariaDB, DuckDB
files, and folders of Parquet and CSV files (rule 8: one adapter per source kind).

DuckDB files and folders are read from DuckDB's own catalog. A folder declares nothing, so its
snapshot holds DuckDB's inferred column types only. MySQL is read from the server's
`information_schema` through `mysql_query`, limited to the URL's database: listing the attached
catalog would load every database on the server, and some trip DuckDB's catalog.
"""

from collections import defaultdict
from typing import Any

import duckdb

from schema_archaeologist.domain.sources import DataSource, SourceKind
from schema_archaeologist.domain.structure import (
    AssetStructure,
    ColumnStructure,
    DeclaredKey,
    DeclaredRelationship,
    SnapshotStructure,
)
from schema_archaeologist.infrastructure.reflection import SqlAlchemySchemaReader
from source_access import ALIAS, attach_read_only, literal

# Each query returns rows of one shape for both catalogs:
# assets (schema, name, kind); columns (schema, table, name, ordinal, type, nullable);
# constraints (schema, table, constraint, type, column, position, ref schema, ref table,
# ref column).
_DUCKDB_ASSETS = f"""
    SELECT schema_name, table_name, 'table' FROM duckdb_tables() WHERE database_name = '{ALIAS}'
    UNION ALL
    SELECT schema_name, view_name, 'view' FROM duckdb_views()
    WHERE database_name = '{ALIAS}' AND NOT internal
"""  # noqa: S608 - constant
_DUCKDB_COLUMNS = f"""
    SELECT schema_name, table_name, column_name, column_index - 1, data_type, is_nullable
    FROM duckdb_columns() WHERE database_name = '{ALIAS}'
    ORDER BY schema_name, table_name, column_index
"""  # noqa: S608 - constant
# shortcut: a unique index is not read as a Key (DuckDB gives its columns as one expression
# string); parse `duckdb_indexes().expressions` if DuckDB files with unique indexes turn up.
# DuckDB keeps a foreign key in its table's schema and names the referenced table only. Unnested
# side by side, the empty referenced column list of a key pads with NULL.
_DUCKDB_CONSTRAINTS = f"""
    SELECT schema_name, table_name, constraint_index, constraint_type,
           unnest(constraint_column_names),
           unnest(generate_series(1, len(constraint_column_names))),
           schema_name, referenced_table, unnest(referenced_column_names)
    FROM duckdb_constraints()
    WHERE database_name = '{ALIAS}' AND constraint_type IN ('PRIMARY KEY', 'UNIQUE', 'FOREIGN KEY')
"""  # noqa: S608 - constant
# MariaDB lists a sequence as a table too; a system-versioned table is a table.
_MYSQL_ASSETS = """
    SELECT TABLE_SCHEMA, TABLE_NAME, CASE TABLE_TYPE WHEN 'VIEW' THEN 'view' ELSE 'table' END
    FROM information_schema.TABLES
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE IN ('BASE TABLE', 'SYSTEM VERSIONED', 'VIEW')
"""
_MYSQL_COLUMNS = """
    SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, ORDINAL_POSITION - 1, COLUMN_TYPE,
           IS_NULLABLE = 'YES'
    FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE()
    ORDER BY TABLE_NAME, ORDINAL_POSITION
"""
_MYSQL_CONSTRAINTS = """
    SELECT tc.TABLE_SCHEMA, tc.TABLE_NAME, tc.CONSTRAINT_NAME, tc.CONSTRAINT_TYPE, k.COLUMN_NAME,
           k.ORDINAL_POSITION, k.REFERENCED_TABLE_SCHEMA, k.REFERENCED_TABLE_NAME,
           k.REFERENCED_COLUMN_NAME
    FROM information_schema.TABLE_CONSTRAINTS tc
    JOIN information_schema.KEY_COLUMN_USAGE k
      ON k.CONSTRAINT_SCHEMA = tc.CONSTRAINT_SCHEMA AND k.TABLE_NAME = tc.TABLE_NAME
     AND k.CONSTRAINT_NAME = tc.CONSTRAINT_NAME
    WHERE tc.CONSTRAINT_SCHEMA = DATABASE()
      AND tc.CONSTRAINT_TYPE IN ('PRIMARY KEY', 'UNIQUE', 'FOREIGN KEY')
"""


class DuckDbSchemaReader:
    def read(self, source: DataSource, password: str | None) -> SnapshotStructure:
        connection = duckdb.connect(":memory:")
        try:
            attach_read_only(connection, source.kind.value, source.url, password)
            if source.kind is SourceKind.MYSQL:
                queries = [
                    f"SELECT * FROM mysql_query('{ALIAS}', {literal(sql)})"  # noqa: S608
                    for sql in (_MYSQL_ASSETS, _MYSQL_COLUMNS, _MYSQL_CONSTRAINTS)
                ]
            else:
                queries = [_DUCKDB_ASSETS, _DUCKDB_COLUMNS, _DUCKDB_CONSTRAINTS]
            assets, columns, constraints = (connection.execute(q).fetchall() for q in queries)
            if source.kind is SourceKind.FILES:
                # A file holds its rows, as a table does; the view is only how DuckDB reads it.
                assets = [(schema, name, "table") for schema, name, _ in assets]
            return _structure(assets, columns, constraints)
        finally:
            connection.close()


class SourceSchemaReader:
    """Reads each source with its kind's adapter."""

    def read(self, source: DataSource, password: str | None) -> SnapshotStructure:
        if source.kind in (SourceKind.POSTGRESQL, SourceKind.SQLITE):
            return SqlAlchemySchemaReader().read(source, password)
        return DuckDbSchemaReader().read(source, password)


Row = tuple[Any, ...]


def _structure(assets: list[Row], columns: list[Row], constraints: list[Row]) -> SnapshotStructure:
    by_asset: dict[str, list[ColumnStructure]] = defaultdict(list)
    for schema, table, name, ordinal, data_type, nullable in columns:
        by_asset[f"{schema}.{table}"].append(
            ColumnStructure(
                name=name, ordinal=int(ordinal), data_type=str(data_type), nullable=bool(nullable)
            )
        )
    grouped: dict[tuple[str, str, str, str], list[Row]] = defaultdict(list)
    for schema, table, constraint, kind, *rest in constraints:
        grouped[(schema, table, str(constraint), kind)].append(tuple(rest))
    keys: list[DeclaredKey] = []
    relationships: list[DeclaredRelationship] = []
    for (schema, table, _, kind), parts in grouped.items():
        parts.sort(key=lambda part: int(part[1]))
        own = tuple(column for column, *_ in parts)
        if kind == "FOREIGN KEY":
            _, _, ref_schema, ref_table, _ = parts[0]
            relationships.append(
                DeclaredRelationship(
                    from_asset=f"{schema}.{table}",
                    from_columns=own,
                    to_asset=f"{ref_schema}.{ref_table}",
                    to_columns=tuple(part[4] for part in parts),
                )
            )
        else:
            primary = kind == "PRIMARY KEY"
            keys.append(
                DeclaredKey(
                    asset=f"{schema}.{table}", columns=own, kind="primary" if primary else "unique"
                )
            )
    return SnapshotStructure(
        assets=tuple(
            AssetStructure(
                qualified_name=f"{schema}.{name}",
                kind=kind,
                columns=tuple(by_asset[f"{schema}.{name}"]),
            )
            for schema, name, kind in assets
        ),
        keys=tuple(keys),
        relationships=tuple(relationships),
    )
