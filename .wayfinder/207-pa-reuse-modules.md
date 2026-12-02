---
id: "207"
title: Reusing Schema Archaeologist and Data Mirage
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: ["203"]
---

## Question

What does Pipeline Autopsy take from the first two modules, through their `api` only? Decide:

- Whether the benchmark's pipelines run on the benchmark databases, on Data Mirage copies, or both, and whether Data Mirage generates the failing data.
- Whether a Schema Archaeologist analysis is a pipeline step whose results (snapshot diffs, orphaned values, violated declarations) become Evidence.
- What, if anything, moves into `packages/`.

## Resolution

Grilled 2026-12-02.

- **Source data:** Chinook, through `schema_archaeologist.api` (`load_benchmark` and `prepare_benchmark`, which gives the stripped SQLite copy CI already downloads by hash). The simulator exports it as daily file batches and samples rows per batch for the healthy noise.
- **No Schema Archaeologist step:** the simulator emits its own data-quality facets (row counts, null rates, orphan counts) in the OpenLineage events, so the ranker reads one format. An SA analysis as a check step is later (#83).
- **No Data Mirage:** investigating failures on Data Mirage copies is later (#84).
- **Boundaries:** new import-linter contracts. `pipeline_autopsy` imports only `schema_archaeologist.api` and never `data_mirage`; neither other module imports `pipeline_autopsy`. Nothing moves into `packages/`.
