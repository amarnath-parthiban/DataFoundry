# Connector interfaces, and where lineage can be read for free (ticket 504)

Researched on 2027-01-01. Nothing was downloaded or installed. Most web pages were read through a
tool that summarises them, so check the source before you quote it. "Tested" means run on the
versions this repository already has installed (DuckDB 1.5.6, sqlglot 30.37.0). Tickets 512 and
515 decide. This note only recommends.

## Question

What should a connector promise, and which systems can be read at $0 on one machine?

## Answer

A connector should declare what it can read, and check that against the login it was given. It
needs no saved position, because DataFoundry reads a whole snapshot each time. Object storage,
Iceberg, SQL Server and Oracle can all be run locally for free. Only the first two are read by
DuckDB's own extensions without a separate database driver. View definitions are the cheapest
lineage input, and they can give column level.

### For ticket 512

1. **Name the two ports that exist; add no framework.** A connector is a `SchemaReader` and a
   `DataProbe` for one source kind, plus a list of capabilities and a check.
2. **Copy the shape of DataHub's connection test.** For each capability it reports whether it
   works, why not, and how to fix it. One pass or fail, as in Airbyte, hides the common case: a
   login that reads tables but not view definitions.
3. **Leave out cursors and checkpoints.** They serve incremental copying. If long runs must resume
   (ticket 516), that is the run's state, not the connector's.
4. **Order:**
   1. Object storage: the folder source over `httpfs`.
   2. SQL Server, once a user has one, after a short trial of the two routes below.
   3. Iceberg, read-only.
   4. Oracle, only for a named user.
5. **Treat community extensions as third-party code.** They run with DuckDB's privileges, and the
   signature shows who built one, not that it is safe. Using one needs an ADR and a threat model
   entry.
6. **Plan for DuckDB 2.0.** It came out on 2026-10-21. Versions before 2.0 cannot read database
   files it creates, so today's DuckDB file source (pinned `<2`) cannot open them. Support for 1.5
   ends in March 2027. Done on 2027-01-02: the pins are `>=2.0,<3`.

### For ticket 515

1. **View definitions first, then dbt, then OpenLineage column facets.**
2. **Promise table level.** Keep a column edge only when every end of it resolves to a column in
   the snapshot. Record the rest as unresolved, never as a guess.
3. **Check the parser against the database's own dependency views** where they exist. That gives a
   free table-level answer key.
4. **Store the view's SQL in new snapshots.** Today's snapshot records that an asset is a view, but
   not its definition. View SQL can contain literal values, so `--no-values` needs a rule for it.
5. **Match OpenLineage names by its naming rules** (for PostgreSQL, `postgres://{host}:{port}` and
   `{database}.{schema}.{table}`). Leave a name that does not match for a person to decide.

## Interfaces

| | Declares capabilities | Keeps its place | Checks health |
|---|---|---|---|
| **Airbyte protocol** | Per stream, in `discover`: sync modes, source-defined cursor and primary key, resumable or not | The source emits state per stream or global; only the source interprets it | `check` returns `SUCCEEDED` or `FAILED` and an optional message |
| **Singer** (spec 0.3.0) | No general list. Catalog metadata gives valid replication keys, a forced method, and fields that are `unsupported` | The tap writes `STATE` messages; the caller saves them and passes them back | None in the spec |
| **DataHub sources** | On the class: `@capability(name, description, supported)`, from a fixed list that separates table and column lineage. `@support_status` gives maturity | Optional checkpoint, by default in the DataHub server, keyed by pipeline name | `test_connection` returns basic connectivity, then `capable`, `failure_reason` and `mitigation_message` per capability |
| **DuckDB extensions** | No list of what a source supports. `duckdb_extensions()` gives name, version, install mode and origin (tested) | None found | None found; `ATTACH` works or raises an error |

## Next sources

| Source | Free local edition | Licence terms | DuckDB | SQLAlchemy 2.1 |
|---|---|---|---|---|
| **Object storage** | SeaweedFS (S3); Azurite (Azure) | Apache-2.0; MIT. MinIO is AGPL-3.0 and its repository is archived, so avoid it | Core: `httpfs` (primary support), `azure` (best effort). DuckDB's docs expect SeaweedFS to work, perhaps not every feature | None |
| **Iceberg** | Plain files. PyIceberg can write test tables with a SQLite catalog | Apache-2.0 | Core `iceberg` (best effort). A table path is read-only; a REST catalog can also write | No dialect listed |
| **SQL Server 2025** | Developer editions; Express (50 GB per database, 4 cores) | Developer: development and test only, not production. Express: free, production allowed. The container needs the EULA accepted | No core extension of its own. Core `odbc`, or community `mssql` (MIT, calls itself experimental) | Built in, 2012 and later; `pyodbc` needs an ODBC driver |
| **Oracle 26ai Free** | Yes: 2 cores, 2 GB RAM, 12 GB of user data, one per machine or container | Oracle Free Use Terms and Conditions; **text not read** | Core `odbc`, or community `oracle` (MIT, needs Oracle's client) and `oracle_scanner` (no client) | Built in, 11 and later; `oracledb` needs no client by default |

- **SQL Server has two routes.**
  - **Community `mssql`:** needs no driver. Its source honours `READ_ONLY` for writes and for
    `mssql_exec`, but the option is missing from its connection page. I found no such check for
    `mssql_scan`, which sends any T-SQL. Read-only therefore also needs a login with read rights
    only.
  - **SQLAlchemy for structure and core `odbc` for values:** needs an ODBC driver and a Python
    package. The `odbc` pages describe no `ATTACH`, secret or read-only mode, which is weaker than
    what ADR 0006 set up.
- **The SQL Server container** needs an x86-64 machine and 2 GB of RAM.
- **Iceberg declares little for inference.** Identifier fields in versions 1 to 3 are not
  guaranteed unique. Versions 1 to 3 are adopted; version 4 is still in development. DuckDB 1.5.3
  added version 3 features, except the Geography and Unknown types. Reading by path needs a version
  hint or an explicit version.

## Lineage and dependency inputs

| Input | Level | Format stability |
|---|---|---|
| **View SQL through sqlglot** (MIT) | Table, and column when the schema is known | The input is each database's SQL dialect. sqlglot says a minor release may break compatibility, so keep the exact version locked |
| **Database dependency views** | MySQL and Oracle: object. PostgreSQL: columns used, but not by which output column. SQL Server: object, and column for schema-bound views (others through `sys.dm_sql_referenced_entities`) | Part of each database's documented catalog |
| **dbt `manifest.json`** | Model level: `depends_on`, `parent_map`, `child_map` | v12 since dbt 1.8, and still v12 in 2.0. Within a version, fields may be added and optional ones removed |
| **dbt `catalog.json`** | No lineage: names, column types and comments | v1. dbt 2.0 needs `--write-catalog` |
| **dbt 2 Information Schema** (Parquet) | Column, with strict static analysis | New and versioned (v1). The docs disagree on whether it starts at 2.0 or 2.1 |
| **OpenLineage events** | Dataset in the core. Column in the optional `columnLineage` facet | Core 2-0-2, its schema unchanged since 2023. Facets are versioned separately: `columnLineage` is 1-2-0. Changes may only add optional fields |

- **sqlglot, tested.**
  - With a schema, `lineage()` traced columns through a join, `SELECT *`, a nested view and a
    `CREATE VIEW` statement.
  - With an empty schema, it returned placeholders for unqualified columns in a join, and raised an
    error when asked for a column behind `SELECT *`.
  - Columns used only in a join condition were not reported. dbt's and DataHub's lineage leave them
    out too, so "what breaks if I drop this column" needs them collected separately.
- **DataHub builds on sqlglot** and claims lineage for 97-99% of queries. That is coverage, not
  correctness. Table functions, scalar functions and multi-statement scripts are weak spots.
- **Permissions limit views.** PostgreSQL's `information_schema.views` hides the definition unless
  the login has the owner's role. SQL Server returns `NULL` without `VIEW DEFINITION`, and by
  default only `db_owner` may read `sys.sql_expression_dependencies`. So "view definitions" must be
  a checked capability.
- **dbt.** A manifest holds compiled SQL only for nodes that were executed, so `dbt parse` alone
  gives model-level lineage. Read `metadata.dbt_schema_version` first, and ignore unknown fields.
- **OpenLineage.** Pipeline Autopsy parses `RunEvent` only, at dataset level, and keeps unknown
  facets. The specification also has `JobEvent` (lineage without a run) and, since August 2026, a
  separate lineage facet (1-0-0). Wait until a producer a user has emits it.

## Not verified

- The full text of Oracle's Free Use Terms (the site refused the request) and of Microsoft's
  SQL Server EULA. Read both before adding a test container.
- Whether the community extensions are built for DuckDB 1.5.6 on Windows. The compatibility tables
  came back empty.
- The licence of `oracle_scanner`.
- `READ_ONLY` in `mssql`: read in the source of `main` and v0.3.0, not run.
- DuckDB against SeaweedFS or Azurite, and DuckDB reading tables written by PyIceberg: not run.
- Which grants MySQL needs to show a view's SQL, and whether PostgreSQL's `pg_get_viewdef` avoids
  the ownership limit.
- The order of sources is my judgement, not a finding. Ticket 506 can test it.

## Sources

All read on 2027-01-01.

**Interfaces**

- Airbyte: <https://docs.airbyte.com/platform/understanding-airbyte/airbyte-protocol>,
  <https://github.com/airbytehq/airbyte-protocol> (`airbyte_protocol.yaml`)
- Singer: <https://github.com/singer-io/getting-started> (`docs/SPEC.md`, `docs/DISCOVERY_MODE.md`)
- DataHub: <https://github.com/datahub-project/datahub>
  (`metadata-ingestion/src/datahub/ingestion/api/source.py`, `decorators.py`),
  <https://docs.datahub.com/docs/metadata-ingestion/docs/dev_guides/stateful>,
  <https://docs.datahub.com/docs/lineage/sql_parsing>
- DuckDB extensions: <https://duckdb.org/docs/2.0/extensions/overview.html>,
  <https://duckdb.org/docs/1.5/core_extensions/overview.html>,
  <https://duckdb.org/docs/2.0/extensions/community_extensions>

**Sources**

- DuckDB 2.0: <https://duckdb.org/2026/10/21/announcing-duckdb-200>
- DuckDB S3, Iceberg and ODBC: <https://duckdb.org/docs/1.5/core_extensions/httpfs/s3api.html>,
  <https://duckdb.org/docs/1.5/core_extensions/iceberg/overview.html>,
  <https://duckdb.org/2026/05/29/new-iceberg-features.html>,
  <https://duckdb.org/docs/1.5/core_extensions/odbc/overview.html>,
  <https://duckdb.org/docs/1.5/core_extensions/odbc/functions.html>
- Community extensions: <https://github.com/hugr-lab/mssql-extension>,
  <https://hugr-lab.com/docs/mssql-extension/connection/>,
  <https://duckdb.org/community_extensions/extensions/oracle.html>,
  <https://github.com/cofin/duckdb-oracle>,
  <https://duckdb.org/community_extensions/extensions/oracle_scanner>
- SQL Server:
  <https://learn.microsoft.com/en-us/sql/sql-server/editions-and-components-of-sql-server-2025>,
  <https://learn.microsoft.com/en-us/sql/linux/containers/deploy?view=sql-server-ver17>,
  <https://learn.microsoft.com/en-us/sql/linux/quickstart-install-connect-docker?view=sql-server-ver17>
- Oracle:
  <https://docs.oracle.com/en/database/oracle/oracle-database/26/xeinw/licensing-restrictions.html>,
  <https://docs.oracle.com/en/database/oracle/oracle-database/26/dblic/Licensing-Information.html>,
  <https://python-oracledb.readthedocs.io/en/latest/user_guide/installation.html>
- SQLAlchemy: <https://docs.sqlalchemy.org/en/21/dialects/index.html> and its `mssql` and `oracle`
  pages
- Iceberg: <https://github.com/apache/iceberg> (`format/spec.md`),
  <https://py.iceberg.apache.org/configuration/>
- Repository licence and status: <https://github.com/minio/minio>,
  <https://github.com/seaweedfs/seaweedfs>, <https://github.com/Azure/Azurite>

**Lineage**

- sqlglot: <https://github.com/tobymao/sqlglot> (`README.md`, `sqlglot/lineage.py`)
- dbt: <https://docs.getdbt.com/reference/artifacts/dbt-artifacts> and its `manifest-json` and
  `catalog-json` pages, <https://docs.getdbt.com/docs/build/dbt-information-schema>,
  <https://docs.getdbt.com/reference/info-schema>,
  <https://docs.getdbt.com/docs/explore/column-level-lineage>,
  <https://github.com/dbt-labs/dbt-core> (`core/dbt/artifacts/README.md` on `1.8.latest`)
- OpenLineage: <https://github.com/OpenLineage/OpenLineage> (`spec/OpenLineage.json`,
  `spec/Versioning.md`, `spec/facets/`), <https://openlineage.io/docs/spec/object-model>,
  <https://openlineage.io/docs/spec/naming>
- Database dependency views: <https://www.postgresql.org/docs/current/infoschema-views.html>,
  <https://www.postgresql.org/docs/current/infoschema-view-column-usage.html>,
  <https://dev.mysql.com/doc/refman/8.4/en/information-schema-view-table-usage-table.html>,
  <https://learn.microsoft.com/en-us/sql/relational-databases/system-catalog-views/sys-sql-expression-dependencies-transact-sql?view=sql-server-ver17>,
  <https://learn.microsoft.com/en-us/sql/relational-databases/security/metadata-visibility-configuration?view=sql-server-ver17>,
  <https://docs.oracle.com/en/database/oracle/oracle-database/26/refrn/ALL_DEPENDENCIES.html>
