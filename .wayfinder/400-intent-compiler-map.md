---
id: "400"
title: Intent Compiler spec
labels: [wayfinder:map]
status: closed
---

## Destination

A build-ready spec for the Intent Compiler MVP: what a request can ask for, the typed intermediate representation (IR) and its operations, how a request becomes IR (a written workflow language, the LLM, or both), the validation and permission passes, how a plan is approved and executed deterministically, what it reuses from the earlier modules, how it is evaluated, its interface and what it persists. Coding can start with nothing left to decide.

## Notes

- Intent Compiler is the planned module after ContractBreaker. [Module scope and order for 6 months](001-module-scope.md) deferred it as the hardest module, and the maintainer confirmed the order on 2026-12-05 (`decision-questions.md`, #79 and #80). Opened from issue #80 on 2026-12-11, after ContractBreaker 0.1.0 shipped (tag `cb-v0.1.0`); #80 closes when this PR merges (it asks only to open the map).
- Gate (decided 2026-12-02): "evaluated and demoable" means evaluated honestly, with misses reported and tracked. Earlier modules' known misses, ContractBreaker 0.1.0's included, do not block this one.
- Budget: about 60 hours (ticket 403, 2026-12-11); every later ticket is scoped to it.
- The original brief is in `docs/background/` (blueprint §4.4, module brief §4). It is historical: the maps override it. Its core ideas stand: natural language is a source language and a workflow is the target; the LLM is a probabilistic front end to a conventional compiler; it never runs arbitrary SQL or Python; a plan is shown, and approved where needed, before it runs. The brief's MVP: 10–15 typed operations, a small workflow language, IR validation, deterministic execution, the plan shown before execution, human approval. Deferred by the brief: an unrestricted autonomous agent and a general-purpose natural-language programming language.
- Already fixed by earlier decisions:
  - CLAUDE.md rules 4 (validate every LLM response before it enters domain logic), 5 (a traceable ID per execution), 6 (an evaluation suite for every AI-dependent feature), 8 (adapters), 9 (destructive actions need explicit authorization; read-only by default), 10 (immutable records, append-only execution events) and 11 (works without an LLM). Rule 11 matters most here: with Ollama down, a workflow must still be written, validated, planned and run, so the front end cannot be the only way in.
  - CLAUDE.md's layout gives this module `parser/ ir/ validation/ compiler/ runtime/ evaluation/` instead of the four layers the other modules use.
  - A module imports another module's `api` only, enforced by import-linter; code moves into `packages/` only when two modules need the code itself ([Module boundaries and shared packages](012-module-boundaries.md)).
  - The LLM pattern: optional, validated against the Evidence or a schema, evaluated separately, pinned by digest, local only ([The LLM's role](208-pa-llm-role.md), ticket 018, [ADR 0014](../docs/adr/0014-shared-ai-package.md), `docs/AI_ENGINEERING.md`).
  - A shipped subject with known ground truth and a sealed holdout is the evaluation pattern (tickets 206 and 308).
- Facts that shape the questions (checked 2026-12-11 at `8ab4320`):
  - `modules/` holds `schema_archaeologist`, `data_mirage`, `pipeline_autopsy` and `contract_breaker`; `packages/` holds `ai` (the Ollama adapter and the shared answer checks), `report_kit` and `source_access`.
  - DuckDB and Pydantic are in `uv.lock`. sqlglot is a dev dependency only. Lark, PydanticAI, LangGraph, Temporal and Dagster are not in `uv.lock`.
  - Schema Archaeologist's `api` exports DataSources, snapshots, Claims (Keys and Relationships with Evidence), Findings, table Roles and Verdicts; Data Mirage's exports SyntheticDatasets that can be written as SQLite, Parquet or a new PostgreSQL database; Pipeline Autopsy reads OpenLineage events; ContractBreaker tests HTTP services. All are candidate inputs to typing and execution (ticket 408).
  - `GLOSSARY.md` has no Workflow (as a thing a user writes), IR, Operation, Plan or Approval. Pipeline Autopsy defines Workflow, WorkflowRun and Job for the pipelines it investigates; ticket 404 decides whether Intent Compiler reuses those words or needs its own.
  - Migrations `0001` to `0009` exist; the next is `0010`, applied only on request.
  - Unlike every earlier module, Intent Compiler would carry out actions a person asked for in words, including writes and exports, so permission checks and approval (ticket 406) are new ground for the threat model.
- Each grilling ticket is the user's decision. Tickets marked "Needs the maintainer's decision" cannot be settled from the repository alone. Record vocabulary in `GLOSSARY.md` and hard-to-reverse choices in `docs/adr/`.

## Order

1. Tickets 401 and 402 (research) in parallel: neither is blocked.
2. Ticket 403 (scope), which fixes the budget, the data a workflow may touch, and whether the LLM front end is in the MVP.
3. Tickets 404 (the IR and its operations), 406 (validation and permissions), 407 (execution and safety), 408 (reuse of the earlier modules) and 409 (evaluation), in any order once 403 is closed; 404 also waits for 401, and 409 for 402.
4. Ticket 405 (the front end: a written language and the LLM), after 404 and 409.
5. Ticket 410 (interface and persistence), after 404, 406, 407 and 408.

## Decisions so far

The research of 401 and 402 closed on 2026-12-11 (#176), and every grilling ticket closed the same day with the maintainer's decisions recorded in each. The map is closed: the MVP is ready to build.

Later issues settled on 2026-12-11, none started before Intent Compiler 0.1.0 is tagged: [411](411-ic-baseline-execution.md) (#190: the evaluation may run the baseline's SQL under guards, ADR 0019; first), [412](412-ic-ambiguous-requests.md) (#188: up to 3 candidate Plans, after the front end meets its pass bar), [413](413-ic-source-permissions.md) (#185: not now; a platform-wide production flag first, built on 2026-12-24), [414](414-ic-database-writes.md) (#184: deferred; a new DuckDB or SQLite file only; taken up on 2026-12-24).

- [Parsers, typed IR and execution tooling](401-ic-tooling-state.md): Ollama is held only to a JSON schema, so the IR's schema is what constrains the model, not a grammar. Recommends a frozen Pydantic discriminated union as the IR, the existing `packages/ai` adapter rather than PydanticAI, and sqlglot expressions run on a locked-down DuckDB by a small runner rather than a workflow engine.
- [Prior art for natural language to workflows](402-ic-prior-art.md): Spider and BIRD are share-alike and badly annotated, so the evaluation set is our own. It is scored by IR match and execution match, outcome per class (compile, hold for approval, reject) and a count of unauthorized runs that must be zero. Recommends 409's dataset, metrics and first-guess pass bars.
- [403](403-ic-mvp-scope.md), closed:
  - a budget of about 60 hours;
  - read-only reads of registered DataSources and local CSV or Parquet, and no production source;
  - outputs are a result table, an offline report, and CSV or Parquet export to a new folder; no database writes;
  - the LLM front end is in the MVP with its evaluation, beside a written way in that works without it;
  - the demo is Northwind late orders by country;
  - one simple optimizer pass that drops redundant operations; the plan shown is the plan run.
- [404](404-ic-ir-operations.md), closed:
  - 13 typed operations: read, select, rename, filter, join, derive, aggregate, sort, limit, distinct, check, export and report;
  - Steps name earlier Steps, so every Intent is acyclic;
  - expressions are whitelisted trees, never SQL text;
  - Schema Archaeologist's type families, and every type error found before anything runs;
  - `schema_version`, and a hash per Intent;
  - Request, Intent, Step, Operation, Plan, Approval and PlanRun added to `GLOSSARY.md`.
- [406](406-ic-validation-permissions.md), closed:
  - five passes before anything runs: well-formed, source and permission, types, semantic checks (errors and warnings), and whether approval is needed;
  - reads of registered DataSources only, read-only; exports only into a new folder under `--out`;
  - an Approval, tied to the Plan's hash, for every Plan from a Request and every export, never the model's to decide;
  - refusals name a stable rule code.
- [407](407-ic-execution-safety.md), closed:
  - one SQL statement per Step, built as sqlglot expressions from the IR, run on an in-memory DuckDB with the source attached read-only through `source_access`;
  - a three-rule optimizer;
  - deterministic outputs, and memory, time and row limits;
  - a refused run when a read table's structure changed;
  - nothing published unless every Step succeeds;
  - no OpenLineage output in the MVP.
- [408](408-ic-reuse-modules.md), closed:
  - Schema Archaeologist's `api` only: sources, snapshots, declared and Verdict-accepted Keys, Findings;
  - Northwind through `prepare_postgres`, Chinook for tests without a server;
  - nothing from Data Mirage, Pipeline Autopsy or ContractBreaker;
  - `source_access`, `ai` and `report_kit` reused, and nothing new in `packages/`;
  - the import-linter boundaries.
- [409](409-ic-evaluation.md), closed:
  - a hand-written, versioned case set over Northwind: 40 development cases and a sealed holdout of 15, each with an expected outcome and a reference YAML Intent;
  - execution match, IR match, outcome accuracy, a reliability score, a per-case proof of zero unauthorized runs, determinism and miss classes;
  - the reference Intents as the ceiling, and a text-to-SQL baseline scored without running its SQL;
  - pass bar version 1.
- [405](405-ic-front-end.md), closed:
  - YAML of the IR, read safely, with expression strings parsed into the whitelisted tree;
  - `qwen3:8b`, pinned, given names and types but never rows, answering with the written form or a classed refusal under a schema narrowed to the source;
  - the same passes as a written Intent, and one call with no retries;
  - ambiguous Requests refused with a reason;
  - `--file` works without Ollama.
- [410](410-ic-interface-persistence.md), closed:
  - `datafoundry intent compile|plan|approve|run|report|eval` and `scripts/demo_intent.py`;
  - the Plan shown in the terminal and as an offline page;
  - migration `0010`, with six append-only tables;
  - no source rows, credentials, engine messages or valid raw model answers stored;
  - CLI only;
  - [ADR 0018](../docs/adr/0018-intent-compiler-compiles-a-typed-ir.md) (proposed).

## Not yet specified

Nothing.

## Out of scope

- An unrestricted autonomous agent, and a general-purpose natural-language programming language (the brief's Defer).
- Running SQL or Python as an LLM wrote it, at any stage. This is a permanent boundary, not a feature.
- Changes to Schema Archaeologist's inference, Data Mirage's generation, Pipeline Autopsy's ranking and ContractBreaker's checks. Intent Compiler only reads their `api`.
- Multi-tenant hardening (#81), and a web UI beyond what ticket 410 decides (#70).
- Features the tickets rule out are kept as GitHub issues in the "Planned for later" milestone:
  - writing to a database (#184);
  - per-source and per-table permissions, and production marks (#185);
  - reordering in the optimizer (#186);
  - OpenLineage events for PlanRuns (#187);
  - clarifying questions for ambiguous Requests (#188);
  - HTTP API endpoints (#189);
  - scoring the text-to-SQL baseline by executing it, which would change the boundary above (#190).
