---
id: "401"
title: Parsers, typed IR and execution tooling
labels: [wayfinder:research]
status: open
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
