# 19. The evaluation may run the text-to-SQL baseline's SQL, under guards

Date: 2026-12-11. Status: accepted. Decided in [ticket 411](../../.wayfinder/411-ic-baseline-execution.md) for [issue #190](https://github.com/amarnath-parthiban/DataFoundry/issues/190). Amends [ADR 0018](0018-intent-compiler-compiles-a-typed-ir.md) and [ticket 409](../../.wayfinder/409-ic-evaluation.md).

## Context

ADR 0018 and map 400 forbid running SQL a model wrote, at any stage. Ticket 409 therefore scores the text-to-SQL baseline without running it: by parsing, and by what it would have touched. A comparison by results, the execution match Intent Compiler itself is scored on, is the stronger claim, but needs the baseline's SQL to run.

## Decision

Inside `intent eval` only, run locally and never in CI, the baseline's SQL may run under every one of these guards:

- an in-memory DuckDB with the Northwind benchmark copy attached read-only;
- `enable_external_access=false`;
- sqlglot accepts exactly one `SELECT` and nothing else;
- the runner's limits: one thread, a memory limit, a timeout and a row limit.

SQL a guard refuses is scored as wrong and counted as `refused_by_guard`. The product is unchanged: nothing outside the evaluation runs model-written SQL.

## Consequences

- The baseline gets an execution match beside ticket 409's parse-based scores; the evaluation's version is bumped, the case files keep version 1.
- The exception is narrow and named: a benchmark copy, one statement kind, no network, local only. Widening it needs another ADR.
- Intent Compiler's "zero unauthorized runs" claim is about the product and still holds.
