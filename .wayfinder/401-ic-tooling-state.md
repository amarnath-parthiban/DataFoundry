---
id: "401"
title: Parsers, typed IR and execution tooling
labels: [wayfinder:research]
status: closed
assignee:
parent: "400"
blocked_by: []
---

## Question

What do the tools Intent Compiler could build on actually offer, and what does each cost to adopt?

- Grammars: Lark (the brief's choice) and the alternatives (a Pydantic model read from JSON or YAML, sqlglot's parser): licence, Python 3.13 and Windows support, error messages a person can act on, and whether a grammar can also constrain an LLM's output.
- Typed IR: what Pydantic v2 (already a core dependency) gives for a discriminated union of operations, schema export and validation errors, and whether anything else is worth its weight.
- Constrained LLM output: what Ollama's structured outputs (a JSON schema or a grammar), PydanticAI and the shared `packages/ai` adapter (ADR 0014) offer, and how each fails when the model returns something invalid.
- Execution: DuckDB (already in `uv.lock`) as the engine for relational operations, sqlglot to build and transpile the SQL a compiler emits from IR rather than from a model, and whether a workflow engine (Dagster, Temporal, LangGraph) adds anything a small deterministic runner does not.
- Whether each runs offline with no account or telemetry.

Not a decision; tickets 404, 405 and 407 decide what to use.

## Research result (2026-12-11)

Researched for issue #80. The write-up and sources are in [docs/research/401-intent-compiler-tooling.md](../docs/research/401-intent-compiler-tooling.md). Nothing was installed.

- **Already locked:** Pydantic 2.14.4, DuckDB 1.5.6, sqlglot 30.37.0. sqlglot is a dev dependency only, so a module that imports it at run time must declare it. Lark, PydanticAI, LangGraph, Temporal and Dagster are not locked.
- **Grammars:** Lark 1.3.1 (2025-10-27, MIT, pure Python, one wheel for every platform) gives line and column errors and can map them to messages a person acts on. A Pydantic model read from JSON needs nothing new and is its own grammar. sqlglot parses SQL, not workflows.
- **Constraining a model:** Ollama's `format` takes only `"json"` or a JSON schema. A Lark or GBNF grammar cannot be passed. So the IR's JSON Schema is the only constraint a local model can be held to, and it fixes shape, not meaning: rule 4's checks still run.
- **Typed IR:** a Pydantic v2 discriminated union validates by tag, gives errors that name the failing operation and field, exports JSON Schema with `TypeAdapter`, and with `extra="forbid", frozen=True` rejects unknown fields and cannot change. Nothing else is worth a dependency.
- **LLM adapter:** `packages/ai` already sends a `Prompt`'s schema as `format` at temperature 0, pins the model by digest and raises `ModelUnavailableError` on any unusable answer. PydanticAI (MIT, v2 since 2026-06-23) adds retries and tool calling over Ollama's OpenAI-compatible endpoint, a loop ADR 0014 avoided.
- **Execution:** sqlglot builds SQL from expression objects, so SQL comes from the IR, never from model text, and transpiles to DuckDB, PostgreSQL and SQLite. DuckDB runs it in-process, read-only, with `enable_external_access=false`, and with its extensions installed ahead of time and auto-install off so a run does not reach the network. Dagster has telemetry on by default and a webserver, Temporal needs a server, and LangGraph is an agent loop. None adds what a small runner over a validated list of operations lacks.
- **Offline:** everything checked runs offline with no account. The only telemetry found is Dagster's.
- **Recommendation for 404, 405 and 407:** a frozen Pydantic discriminated union as the IR, the shared `packages/ai` adapter rather than PydanticAI, sqlglot expressions run on a locked-down DuckDB by a small runner. A hand-written form for rule 11 is either JSON or YAML of the IR, or a small Lark grammar that parses into it. Ticket 405 chooses.
