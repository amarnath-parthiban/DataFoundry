# 18. Intent Compiler compiles a typed IR; the model never writes what runs

Date: 2026-12-11. Status: proposed. It becomes accepted when Intent Compiler's MVP is built and ticket 409's ceiling run passes. Decided in tickets [404](../../.wayfinder/404-ic-ir-operations.md), [405](../../.wayfinder/405-ic-front-end.md), [407](../../.wayfinder/407-ic-execution-safety.md) and [410](../../.wayfinder/410-ic-interface-persistence.md), from the research of [ticket 401](../research/401-intent-compiler-tooling.md).

## Context

Intent Compiler turns a person's Request into something that runs against their data. The usual shortcut is to ask a model for SQL and run it. That makes the model the author of what executes:

- a wrong or hostile answer reads, writes or exports what nobody approved;
- validating free SQL after the fact is a parser problem with no end.

Rule 11 also requires the module to work with Ollama down, so the model cannot be the only way in.

Ollama can hold a model's answer to a JSON schema, but it accepts no other grammar (ticket 401).

## Decision

- **The IR:** a workflow is an Intent, a frozen Pydantic v2 model of 13 typed Operations whose Steps name earlier Steps. Expressions are trees of a fixed set of nodes. Its JSON Schema is the only thing the model is held to.
- **The model's role:** it produces only the written form of that IR (or a classed refusal), with a schema narrowed to the source. Its answer goes through exactly the passes a hand-written YAML Intent does. Expression strings in the written form are parsed into the whitelisted tree and never run.
- **The compiler:** it builds one SQL statement per Step as sqlglot expression objects from the checked IR, in DuckDB's dialect. Names are quoted identifiers and literals are typed. sqlglot is pinned to its locked major version, and golden tests fix the SQL of each operation.
- **The runner:** it runs the compiled Steps on an in-memory DuckDB with the source attached read-only through `source_access` (ADR 0006), deterministically and within memory, time and row limits. It publishes outputs only after every Step succeeds.
- **The boundary:** no SQL or code written by a model runs at any stage, in the evaluation included.

## Consequences

- What can run is limited to what the 13 operations can express. A Request outside them is refused, not approximated.
- The Plan a person approves is rendered from the IR by the compiler, and the Plan that runs is matched to it by hash, so the model cannot word a Plan to mislead.
- The evaluation's text-to-SQL baseline cannot be scored by its results (ticket 409; issue #190). Amended by [ADR 0019](0019-evaluation-runs-baseline-sql-under-guards.md): the evaluation may run it under named guards.
- Moving from DuckDB to another engine changes the compiler's dialect and the runner, not the IR or the front end. Replacing the model changes the front end only.
- The IR is stored with `schema_version`. Changing an operation means a new version that readers of older stored Intents still accept.
