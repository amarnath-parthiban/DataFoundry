---
id: "108"
title: Data Mirage persistence
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "100"
blocked_by: ["101", "102"]
---

## Question

What does Data Mirage persist, and where? CLAUDE.md rule 10 says dataset versions are immutable, and [Persistence of snapshots, runs and results](010-persistence.md) keeps Schema Archaeologist's records in PostgreSQL with triggers that forbid UPDATE and DELETE (ADR 0003). Decide:

- What a generated dataset is in the domain and in `GLOSSARY.md` (the blueprint's DatasetVersion, or another name), and what identifies it.
- Where its record lives: new tables in the app database (a migration, which needs the user's OK first), files under `~/.datafoundry/`, or both.
- Where the generated data lives, and whether it carries a content hash.
- Whether fitted generator parameters are stored, given that they can hold source values (category labels, quantiles).
- How a fidelity and privacy report links to its dataset.

## Resolution

Grilled 2026-11-30.

- **Entity:** a **SyntheticDataset**, added to `GLOSSARY.md`. Identified by a UUID; records the AnalysisRun ID, seed, config (k, holdout share, categorical threshold), Data Mirage version and the output file's SHA-256. Immutable. There is no separate GenerationRun record: the dataset carries its run's facts and `trace_id`.
- **Record:** a new `synthetic_dataset` table in the app database, with JSONB for config, metrics and privacy results, and UPDATE, DELETE and TRUNCATE triggers as in ADR 0003. Alembic migration `0003`; it is applied to the user's database only when the user asks.
- **Data:** the SQLite file goes to `~/.datafoundry/datasets/<id>.sqlite` or `--out PATH`. The record keeps its SHA-256, and an existing file is never overwritten.
- **Fitted parameters:** never stored, since they hold source values. Regenerating uses the source, seed and config.
- **Reports:** `dataset.json` and `dataset.html` are built from the stored record, so the report links to its dataset by ID.
