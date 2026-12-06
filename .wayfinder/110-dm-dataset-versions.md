---
id: "110"
title: Dataset versions and lineage
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "100"
blocked_by: ["108"]
---

## Question

Each `generate` stores an independent SyntheticDataset ([Data Mirage persistence](108-dm-persistence.md)), and [the domain model](005-domain-model.md) left the blueprint's DatasetVersion to the module that first needs it (issue #64). A user cannot ask what changed between last week's dataset and today's, or trace a dataset back through its run, snapshot and source in one view. Decide:

- What a DatasetVersion is in `GLOSSARY.md`, and how a dataset joins a series: named by the user, or implied from its source and config.
- What is stored, and whether it needs a migration, given that `synthetic_dataset` is immutable (CLAUDE.md rule 10, ADR 0003).
- What `dataset diff` compares, and in what form.

## Resolution

Decided by the maintainer on 2026-12-05, on #64.

- **Named by the user.** A series is named on the command line, `generate <run-id> --series <name>`, never implied from the source and config. The name follows the rule for source names (1-63 letters, digits, `_`, `.` or `-`, starting with a letter or digit) and is checked before anything is read. The record checks the same rule. A series holds one DataSource's datasets: generating another source's run into it is refused when generation starts, before anything is written.
- **Entity.** A DatasetVersion is a SyntheticDataset generated into a series (`GLOSSARY.md`). There is no new record: a SyntheticDataset gains `series` and `parent_id`, both None outside a series and in records written before this ticket. The parent is the series' latest version, the newest stored, looked up again just before the record is written rather than when generation starts, minutes earlier; a series' first version has none. Datasets generated without a series keep working as before.
- **Lineage is looked up, not copied.** The run is on the record already, and the run's snapshot is read through Schema Archaeologist's `api`; both are immutable. The config diff is computed against the parent's config, not stored.
- **Migration 0006, written but applied only on request.** The smallest schema change that keeps rule 10: two nullable columns on `synthetic_dataset`, `series` and `parent_id`, with a foreign key from `parent_id` to the same table. Adding a column changes no stored row, the immutability triggers stay, and a new version points at its parent without changing it. The app database needs `uv run alembic upgrade head` before this code uses it: until then `generate`, `dataset list`, `dataset report` and `dataset diff` all fail on the missing columns. They fail safely, with a database error and nothing written or changed. Downgrading drops the two columns: the datasets stay, their series and parents are lost.
- **`dataset diff <a> <b>`** prints text and stores nothing, like `snapshot diff`. One line per fact, `old -> new` where it changed: dataset, series, parent, source, run, snapshot, Data Mirage version and SHA-256; the config fields that differ; the total row count and each table whose count differs; the median of each Fidelity metric family (column, pair, relationship, cross pair) and the uniqueness preserved; and, over the tables with enough held-out rows to be judged by each dataset's own config, the worst exact-copy rate, distance share, membership AUC and rare-copy rate over its bound, and the warning count. Each number shows its delta. The summaries are the ones ticket 106's pass bar uses; neither becomes one overall score ([ticket 103](103-dm-fidelity-metrics.md)). There is no offline page: the shared report kit would still need a new template, its JSON and page tests, so it waits for a user who asks.
- **Narrowed, not guarded:** because the parent is looked up just before the record is written, two overlapping `generate --series` runs fork the series only if both look it up before either stores its record, a window of milliseconds. Two first versions from different sources can still both find the series empty in that window. The latest is still the newest stored. A unique constraint would fail the second run only after its output was written. Revisit if series are generated concurrently, for example from a scheduler.

## Demonstrated

On 2026-12-05, `dataset diff` on seeds 0 and 1 of one series, in memory (PostgreSQL was not reachable, so Pagila waits for the maintainer):

- **Chinook:** config `seed: 0 -> 1` only; 15,607 rows in both, no table changed; median column fidelity 0.949 -> 0.959, pair 0.912 -> 0.909, relationship 1.000 in both, cross pair 0.809 -> 0.832; worst judged distance share 0.516 -> 0.512 and membership AUC 0.509 -> 0.529; no warnings in either.
- **TPC-H:** config `seed: 0 -> 1` only; 86,805 rows in both; median column fidelity 0.995 -> 0.996, pair 0.996 -> 0.998, relationship and cross pair unchanged; worst judged distance share 0.512 -> 0.523 and membership AUC 0.613 -> 0.578; no warnings in either.

These are the expected deltas of a seed change: the lineage and row counts stay, the SHA-256 changes, and each summary moves by a few hundredths at most.
