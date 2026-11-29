# 4. Schema Archaeologist owns the catalog; `packages/` starts empty

Date: 2026-11-28. Status: accepted.

## Context

The blueprint lists metadata storage, database connections and the evaluation harness as shared platform code. CLAUDE.md also says to promote code into `packages/` only when at least two modules need it. During the MVP, Schema Archaeologist is the only module.

## Decision

Schema Archaeologist owns DataSource registration, SchemaSnapshots, snapshot diff, the profiling engine, persistence of its tables and its evaluation harness. `packages/` starts empty. Other modules, starting with Data Mirage, use these through `schema_archaeologist.api`. Code moves into `packages/` only when a second module needs the code itself, not just the data. The boundaries are enforced with import-linter.

## Consequences

- No speculative shared abstractions are built before a second consumer exists.
- When Data Mirage starts, some code may move from the module into a package and need its imports renamed. Tables stay put, because there is one migration history for the whole app database.
- Data Mirage depends on Schema Archaeologist, never the reverse.
