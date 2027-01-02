# App state uses relational rows plus JSONB documents, with immutability enforced by triggers

Amended by [ADR 0026](0026-local-app-state-in-a-sqlite-file.md) (2027-01-01, not built yet): Schema Archaeologist's state may also live in a local SQLite file.

App state in PostgreSQL uses relational rows for everything that has an identity or is referenced: Workspace, DataSource, SchemaSnapshot, AnalysisRun, ColumnProfile, Claim and Verdict (7 tables). Nested documents that are always read whole are JSONB: a snapshot's structure, a profile's statistics, and a claim's subject and Evidence. Pydantic validates every document on write and on read, and each one carries a `schema_version`. Columns have no surrogate IDs; they are identified by (asset qualified name, column name) within a snapshot. An Alembic-created trigger raises on UPDATE or DELETE for the snapshot, run, profile, claim and Verdict tables, so immutability holds even outside the repositories.

## Considered Options

- Fully normalized (about 12 tables: assets, columns, key columns, evidence items, rivals): nothing queries those across runs, so it is cost without a reader.
- One JSONB document per snapshot and per run: fewest tables, but a Verdict could not have a real foreign key to the Claim it judges.
- Immutability by repository convention only: a stray UPDATE or a migration would silently break rule 10.

## Consequences

- Stored rows are never migrated. Until the first tagged release the app database is disposable, so a breaking change means a reset. After that release, readers must accept every older `schema_version`.
- There is no delete. You reset by dropping the app database.
- An AnalysisRun and all its results are inserted in one transaction at the end, so no run row is ever updated.
- JSONB and triggers are PostgreSQL-specific. Domain logic stays database-free behind repositories, and evaluation and unit tests use in-memory repositories.

Source: `.wayfinder/010-persistence.md`.
