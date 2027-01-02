---
id: "504"
title: Connector interfaces, and where lineage can be read for free
labels: [wayfinder:research]
status: closed
assignee:
parent: "500"
blocked_by: []
---

## Question

What should a connector promise, and which systems can be read at $0 on one machine?

- Interfaces: Airbyte's protocol, Singer, DataHub's ingestion sources and DuckDB's extensions. How each declares capabilities, keeps its place between runs and checks health.
- Next sources after the five kinds supported today (PostgreSQL, SQLite, MySQL and MariaDB, DuckDB files, Parquet or CSV folders): SQL Server, Oracle, Iceberg and object storage. Whether a free local edition exists to test against, its licence terms, and whether DuckDB or SQLAlchemy reads it.
- Lineage and dependency inputs: view definitions parsed with sqlglot, dbt's `manifest.json` and `catalog.json`, and OpenLineage events. What each gives (table or column level), and how stable its format is.

Not a decision. It recommends inputs for tickets 512 and 515.

## Research result (2027-01-01)

The write-up and sources are in [docs/research/504-connectors-and-lineage-inputs.md](../docs/research/504-connectors-and-lineage-inputs.md). Nothing was downloaded. Most pages were read through a summarising tool, so check a detail before relying on it.

- **The contract (for 512):** keep `SchemaReader` and `DataProbe`, and add a list of capabilities and a check that says, for each one, whether it works and how to fix it. Cursors and checkpoints serve copying tools; DataFoundry reads a whole snapshot, so it needs neither in a connector.
- **Next sources (for 512):** object storage first, then SQL Server when a user has one, then Iceberg read-only, then Oracle for a named user only. All four can be tested locally at no cost. The order is a judgement that [Talk to three to five data engineers](506-df2-user-conversations.md) can test.
- **SQL Server:** DuckDB's community `mssql` extension calls itself experimental, and no read-only check was found for one of its functions. The `odbc` route describes no read-only mode. Either way the login itself must be read-only, and a community extension needs an ADR and a threat model entry.
- **Lineage (for 515):** view definitions through sqlglot, then dbt's `manifest.json` and `catalog.json`, then OpenLineage's column facet. Promise table level, and keep a column link only when both ends are columns in a snapshot.
- **What views need:** snapshots do not store a view's SQL today. That SQL can hold literal values, so `--no-values` needs a rule for it. sqlglot needs the schema to trace columns, and does not report a column used only in a join condition.
- **DuckDB 2.0** came out on 2026-10-21, and earlier versions cannot read the files it creates. The repository pins an earlier version.
- **Not verified:** Oracle's and Microsoft's licence texts, the extensions on Windows, DuckDB against a local object store, and which grants show a view's SQL.
