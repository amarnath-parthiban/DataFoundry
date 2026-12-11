# Parsers, typed IR and execution tooling for Intent Compiler (ticket 401)

Researched on 2026-12-11 for issue #80. Nothing was installed or run. The versions are from PyPI
mirrors, project documentation and `uv.lock` at `16c06a5`. Licences are given as the projects
state them. Check a version on PyPI before you pin it: some of the mirrors disagreed.

## Question

What do the tools Intent Compiler could build on offer, and what does each cost to adopt?
Tickets 404, 405 and 407 decide which to use.

## What is already locked

`uv.lock` holds Pydantic 2.14.4, DuckDB 1.5.6 (a dependency of three modules and of
`packages/source_access`) and sqlglot 30.37.0. sqlglot is a dev dependency only (root
`pyproject.toml`), so a runtime import from a module needs it moved into that module's
dependencies. Lark, PydanticAI, LangGraph, Temporal and Dagster are not in the lock.

## Grammars: three ways to write a workflow

- **Lark** (the brief's choice). The current release is 1.3.1 (2025-10-27). There was no 2026
  release in the sources checked. It is MIT licensed, pure Python, with one wheel for every
  platform and Python 3.8 or later, so 3.13 and Windows are not a risk. It has Earley and LALR(1)
  parsers. LALR gives the more precise errors (`UnexpectedToken` with the expected terminals, line
  and column), and Lark can match an error against example bad inputs to give a message a person
  can act on. A grammar is a second language to document and keep in step with the IR.
- **A Pydantic model read from JSON or YAML.** It needs no new dependency for JSON. YAML needs
  PyYAML, which is not locked. The "grammar" is then the IR's own schema, so there is nothing to
  keep in step, and Pydantic's errors name the field path. It is verbose for a person to write by
  hand.
- **sqlglot's parser.** It parses SQL, not workflows. It is useful to check or build SQL (see
  Execution), not as the workflow language.

**Can a grammar constrain an LLM?** Ollama's API accepts only `"json"` or a JSON schema in
`format`. It turns the schema into a llama.cpp grammar inside the server. Raw GBNF or Lark
grammars are not exposed: requests for that exist as issues and pull requests, with no sign they
were merged. llama.cpp itself takes GBNF, and through llguidance a Lark variant that is not
drop-in compatible with Lark. So with Ollama, the constraint an LLM can be held to is a JSON
schema, which is what a Pydantic IR exports. A Lark grammar cannot constrain Ollama's output.

## Typed IR: Pydantic v2

A discriminated union (`Annotated[A | B | ..., Field(discriminator="op")]`) selects the
operation model by a literal tag. That makes validation fast, and the errors name the failing
operation and field, not every branch of the union. `TypeAdapter(...).json_schema()` exports the
same union as JSON Schema with a `oneOf` and a `discriminator` mapping. That is the schema for
Ollama's `format`, and it documents the IR. `model_config = ConfigDict(extra="forbid",
frozen=True)` rejects unknown fields and makes a parsed workflow immutable (rule 10). Nothing
else checked is worth a new dependency for this: attrs and msgspec duplicate what Pydantic
already does in the repository.

## Constrained LLM output

- **Ollama structured outputs.** Pass a JSON schema as `format`. Its documentation warns that
  this can be slower and that complex schemas may need larger models. It also says Ollama's
  cloud does not support it, which does not matter, since only local use is in scope. Community
  reports say a model can still send something that parses but means nothing, for example
  invented values in free-text fields. The schema fixes shape, not meaning, so rule 4's
  validation still runs.
- **`packages/ai` (ADR 0014).** It already does this: `OllamaNarrator.answer(prompt)` sends
  `prompt.schema()` as `format` at temperature 0, against a model pinned by digest. It raises
  `ModelUnavailableError` when Ollama is unreachable, the model or digest is wrong, or the reply
  is not a JSON object, and it returns `ModelReply.text = None` on a timeout. It imports only the
  standard library. The name and the one-sentence helpers are narration-shaped, but `Prompt` is
  a general protocol: an IR prompt fits it without changing the adapter.
- **PydanticAI.** It is MIT licensed. Its v2 line started on 2026-06-23, and a mirror lists
  2.74.0 (2026-11-25), which the official changelog did not confirm. It talks to a local Ollama
  through the OpenAI-compatible endpoint (`http://localhost:11434/v1`), validates the reply
  against a Pydantic type, and retries with the validation error when it fails. That is an agent
  framework with many transitive dependencies. It adds retries and tool calling, which ADR 0014
  avoided on purpose: one call, then a check, with no loop.

## Execution

- **DuckDB** (MIT, locked) runs relational operations in-process with no server. It reads
  Parquet, CSV and SQLite, and PostgreSQL through an extension. Extensions such as
  `postgres_scanner` and `sqlite_scanner` download on first use unless they are installed ahead
  of time. Set `autoinstall_known_extensions` and `autoload_known_extensions` off and install
  them explicitly so a run does not reach the network. For safety, a connection can be opened
  read-only, and `enable_external_access=false` stops a query from reading files or URLs not
  given to it. Ticket 407 should rely on both.
- **sqlglot** (MIT, locked as dev) builds SQL from expression objects (`exp.select(...)`), so a
  compiler emits SQL from the IR and never from a model's text. It transpiles to DuckDB,
  PostgreSQL and SQLite, and it parses SQL back, which a validator can use to check generated SQL
  touches only allowed tables. Its releases come often (major 30 in the lock), so pin it.
- **Workflow engines.**
  - Dagster (Apache-2.0) sends telemetry unless `telemetry: enabled: false` is in
    `$DAGSTER_HOME/dagster.yaml`. It brings a webserver and its own storage.
  - Temporal needs a separate server process.
  - LangGraph is an agent-loop library: the loop is what an LLM-free runner avoids.
  None adds anything ticket 407 needs that a small runner over a validated, acyclic list of
  operations does not: the run IDs, events and storage already exist in the repository's own
  pattern (rule 5, migrations).

## Offline, no account, no telemetry

Lark, Pydantic, sqlglot and DuckDB run offline and need no account. DuckDB's extensions must be
installed ahead of time, as above. Ollama runs locally, and the repository's adapter pins the
model by digest. PydanticAI makes no call to a hosted model unless one is set, but it is a
larger surface to audit. Dagster is the only one checked with telemetry on by default.

## Recommendation for 404, 405 and 407

- **404:** Make the IR a Pydantic v2 discriminated union, frozen, with unknown fields
  forbidden. It is its own schema and the JSON Schema Ollama is held to.
- **405:** Use the shared adapter in `packages/ai`, not PydanticAI: one call, the schema as
  `format`, then rule 4's checks. If people should write workflows by hand (rule 11), decide
  between JSON or YAML of the same IR (no new language) and a small Lark grammar that parses into
  the IR (nicer to write, but a second thing to keep in step). Only the IR can constrain the
  model either way.
- **407:** Compile to sqlglot expressions and run them on DuckDB, read-only with external access
  off, its extensions installed ahead of time. Write a small runner rather than adopt a workflow
  engine.

## Sources

- Lark on PyPI: <https://pypi.org/project/lark/>
- Ollama structured outputs: <https://docs.ollama.com/capabilities/structured-outputs>
- Ollama grammar requests: <https://github.com/ollama/ollama/pull/4525>,
  <https://github.com/ollama/ollama/pull/2404>
- llguidance in llama.cpp: <https://github.com/guidance-ai/llguidance>
- PydanticAI with Ollama: <https://pydantic.dev/docs/ai/models/ollama/>; changelog:
  <https://pydantic.dev/docs/ai/project/changelog/>
- Dagster telemetry: <https://docs.dagster.io/about/telemetry>
