---
id: "010"
title: Persistence of snapshots, runs and results
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["006"]
---

## Question

Where and in what format are SchemaSnapshots, AnalysisRuns and their results (ColumnProfiles, Keys, Relationships, Findings, Evidence, Verdicts) stored? How are snapshot immutability, append-only results and traceable run IDs enforced? How is "what changed between two snapshots" answered? Terms are defined in GLOSSARY.md.

## Resolution

Grilled 2026-11-28. Input: [Phase 1 stack and dev environment](006-phase1-stack.md). The storage shape and how immutability is enforced are in [ADR 0003](../docs/adr/0003-hybrid-app-state-with-trigger-immutability.md). **Claim** is added to [GLOSSARY.md](../GLOSSARY.md).

- **Tables (hybrid):** `workspace` (one seeded row), `data_source`, `schema_snapshot`, `analysis_run`, `column_profile`, `claim` and `verdict`.
  - A snapshot's structure (assets, columns, types, nullability, declared Keys and Relationships) is one JSONB document with a canonical content hash.
  - Profile statistics, and a claim's `subject` and `evidence`, are JSONB.
  - Columns are identified by (asset qualified name, column name) within a snapshot.
  - Every JSONB document carries a `schema_version` and is validated by Pydantic.
- **Claim table:** one table with a `kind` of key, relationship or finding. Its columns are `subject`, `subject_key` (canonical text, indexed with the DataSource), `confidence`, `matches_declared` and `evidence`. The domain keeps a separate Pydantic class for each kind.
- **Immutability:** repositories offer no update or delete. A PostgreSQL trigger raises on UPDATE or DELETE for the snapshot, run, profile, claim and Verdict tables, and a test proves it. DataSource and Workspace stay editable. There is no delete command; you reset by dropping the app database.
- **Schema evolution:** stored rows are never migrated. Until the first tagged release, a breaking change resets the app database. After it, readers accept every older `schema_version`.
- **Run lifecycle:** the run ID is a `uuid4` generated when the run starts, and every log line carries it (amended by [Structured events and execution IDs in Phase 1](013-events-and-execution-ids.md): every line carries the invocation's `trace_id`, and run and phase lines carry the run ID). Inference runs in memory. The run row and all its results are inserted in one transaction at the end.
  - A run that fails with a caught error is recorded with status `failed`, the error class and message, and no results.
  - A killed process leaves only its log lines.
  - The application generates every ID (`uuid4`); the database generates none.
- **Snapshots:** an unchanged content hash returns the existing snapshot, reported as "unchanged". `analyze` reads the structure again and refuses to run on a hash mismatch. Data itself is never snapshotted: a run records what it saw, including row counts, and benchmark reproducibility comes from the hashed dumps.
- **Snapshot diff:** a pure domain function over two structure documents. It reports added, removed and changed assets, columns (type and nullability), and declared Keys and Relationships. A rename shows as a removal plus an addition. It is exposed as `datafoundry snapshot diff <a> <b>`, prints text, and is not stored.
- **Verdicts:** append-only, and the latest Verdict on a claim counts. A Verdict is stored against the claim it was made on. A later claim in the same DataSource with the same `subject_key` shows it as "accepted or rejected in run X". It is display only and never changes a score. (Amended 2026-12-06 by [ticket 017](017-sa-verdict-learning.md), issue #152: in later runs of the same DataSource, a claim whose latest Verdict is a reject is lowered just below its kind's selection threshold before selection, so it is not selected again; a rejected Key also takes out the Relationships that reference it. The run config records the IDs of those Verdicts. A Verdict still never changes a stored claim or the scoring model.) `decided_by` defaults to the OS username, with a `--by` override.
- **Secrets:** a DataSource stores its URL without the password, plus the name of the environment variable that holds the password. `source add` rejects a URL with an embedded password. No secret appears in app state or in a report.
- **Evaluation:** `eval` uses in-memory repositories and never writes to the app database. Its JSON report, with its own ID, is its record.
- **Model artifact:** a versioned JSON file committed in the module, `sa-model-<version>.json`, written by the training step of `eval`. The model `analyze` ships with is trained on all five benchmark databases. Each run's config stores the model version, the file's sha256 and the coefficients.
- **Exports:** PostgreSQL is the canonical store. The run's JSON export is a view built from it with the same Pydantic models and `schema_version`.
- **Raw values:** at most 10 sample values per profile or Finding, and never whole rows. Record this in `THREAT_MODEL.md`. There is no redaction option.
