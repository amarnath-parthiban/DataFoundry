---
id: "411"
title: Scoring the text-to-SQL baseline by executing it
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "400"
blocked_by: ["409"]
---

## Question

Issue #190. Ticket 409 scores the text-to-SQL baseline without running its SQL, because map 400 forbids running SQL a model wrote at any stage. May the evaluation run it, to compare the baseline by its results?

## Resolution

Decided by the maintainer on 2026-12-11. [ADR 0019](../docs/adr/0019-evaluation-runs-baseline-sql-under-guards.md) records the boundary change.

- **Evaluation only.** The baseline's SQL runs only inside `intent eval`, locally, never in CI and never in the product. The product's boundary (ADR 0018) is unchanged.
- **Guards, all mandatory:** an in-memory DuckDB; the Northwind benchmark copy attached read-only; `enable_external_access=false`; sqlglot accepts exactly one `SELECT` and nothing else; the runner's limits (one thread, memory limit, timeout, row limit).
- **Scoring:** SQL a guard refuses is scored as wrong and counted on its own as `refused_by_guard`. The parse-based scores of ticket 409 stay beside the new execution match.
- **Versions:** the case files keep version 1; the evaluation's version is bumped.
- **When:** after Intent Compiler 0.1.0 is tagged. It is the first of the post-MVP issues.
