---
id: "102"
title: Reusing Schema Archaeologist
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "100"
blocked_by: ["101"]
---

## Question

How does Data Mirage get the structure, Keys, Relationships and value distributions it generates from, while importing only `schema_archaeologist.api` (CLAUDE.md rule 2, the `lint-imports` contracts in `pyproject.toml`)? Decide:

- Which Keys and Relationships drive generation: declared ones from the snapshot, inferred ones from a chosen AnalysisRun, or both; and whether a `reject` Verdict removes an inferred one.
- Where value distributions come from. `ColumnProfile` holds no values, and Schema Archaeologist's probe is statistics only. Options: Schema Archaeologist's `api` gains a read-only reader; Data Mirage attaches the source itself with its own DuckDB adapter; or the read-only attach code is promoted into the first shared package in `packages/`.
- What Schema Archaeologist's `api` must add, and which import-linter contracts are added or changed.

## Resolution

Grilled 2026-11-30.

- **Input:** one AnalysisRun. Generation uses the snapshot's declared Keys and Relationships plus the run's inferred ones, minus any whose latest Verdict is `reject`. Declared-only generation means running `analyze` first. *Amended 2026-12-05 (issue #57):* the run's role claims, minus those whose latest Verdict is `reject`, set each table's rule under a scale ([ticket 101](101-dm-mvp-scope.md)); they are read from the same report, through `schema_archaeologist.api`.
- **Reading values:** the read-only DuckDB attach code moves from Schema Archaeologist's `infrastructure/probe.py` into the first shared package, `packages/source_access`. Schema Archaeologist's probe and Data Mirage's reader both import it. Schema Archaeologist's `ProbeSession` stays statistics only; only Data Mirage's reader returns values, which stay in memory and never reach a log. Recorded in an ADR.
- **Contracts:** `data_mirage` joins `root_packages`; Data Mirage gets a layers contract and a framework-free contract for its domain and application (numpy and scipy allowed there); modules import each other only through `api`; `packages` never imports `modules`; the CLI imports only `schema_archaeologist.api` and `data_mirage.api`.
