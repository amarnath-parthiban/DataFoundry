# 10. DuckDB reads the structure of MySQL, DuckDB and file sources

Date: 2026-12-03. Status: accepted.

## Context

Issue #43 adds MySQL and MariaDB, DuckDB files, and folders of Parquet and CSV files as sources. Profiling already runs in DuckDB, which can attach all three ([ADR 0002](0002-duckdb-profiling-engine.md)), through the shared read-only attach code ([ADR 0006](0006-shared-read-only-source-access.md)). The structure of PostgreSQL and SQLite is read by SQLAlchemy reflection ([ticket 006](../../.wayfinder/006-phase1-stack.md)). SQLAlchemy can reflect MySQL only with a driver package (PyMySQL or mysqlclient), and DuckDB only with the third-party `duckdb_engine` dialect. A folder of files has no SQLAlchemy dialect at all.

## Decision

A second SchemaReader, `DuckDbSchemaReader`, reads the structure of the three new kinds through the same DuckDB attachment the probe uses: DuckDB's own catalog (`duckdb_tables`, `duckdb_views`, `duckdb_columns`, `duckdb_constraints`) for DuckDB files and folders, and the server's `information_schema` through `mysql_query` for MySQL and MariaDB, limited to the URL's database. `SourceSchemaReader` picks the reader by source kind. PostgreSQL and SQLite keep SQLAlchemy reflection. No new Python dependency is added.

## Considered Options

- SQLAlchemy reflection with PyMySQL and `duckdb_engine`: one reflection code path for databases, but two new dependencies, and a folder would still need its own reader.

## Consequences

- MySQL needs no Python driver: DuckDB's `mysql` extension, already used to dump the holdout, does both the reading and the profiling.
- Two readers to keep in step. Both produce the same `SnapshotStructure`, and engine parity checks them against each other (Chinook on SQLite, DuckDB and Parquet).
- A unique index in a DuckDB file is not read as a Key, since DuckDB's catalog gives its columns only as an expression string; unique constraints are.
- A folder's assets are tables whose column types DuckDB infers; nothing is declared.
