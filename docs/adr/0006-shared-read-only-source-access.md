# 6. Read-only source access moves into `packages/source_access`

Date: 2026-11-30. Status: accepted.

## Context

Data Mirage fits its generators on a source's values. Schema Archaeologist's `ColumnProfile` and `ProbeSession` hold statistics only, never values, and its `api` offers no way to read rows. The code that attaches a source to DuckDB read-only, and keeps the PostgreSQL password out of the `ATTACH` string in a temporary secret, lives in Schema Archaeologist's `infrastructure/probe.py`. [ADR 0004](0004-schema-archaeologist-owns-the-catalog.md) says code moves into `packages/` when a second module needs the code itself. Decided in [Reusing Schema Archaeologist](../../.wayfinder/102-dm-reuse-schema-archaeologist.md).

## Decision

The read-only attach code becomes the first shared package, `packages/source_access`. Schema Archaeologist's DuckDB probe and Data Mirage's value reader both import it. Schema Archaeologist's `ProbeSession` stays statistics only; only Data Mirage's reader returns values, which stay in memory and never reach a log. Data Mirage gets structure, Keys, Relationships and Verdicts through `schema_archaeologist.api` only. Import-linter gains contracts: `packages` never imports `modules`, and modules import each other only through `api`.

## Consequences

- One copy of the security-relevant attach and secret handling, used by both modules.
- Schema Archaeologist's "never values" contract is unchanged.
- Data Mirage holds source values in memory, so its logs, records and reports need their own rules ([ADR 0008](0008-data-mirage-shows-aggregate-values.md)).
