# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Status

Pre-code (Phase 0: definition and architecture). The repo holds only two planning docs:

- `datafoundry_architecture_and_roadmap.md` — the authoritative blueprint. Read the relevant section before designing or building anything.
- `descripton_of_modules.md` — original per-module idea brief (stacks, MVP scope, hard problems).

There is no `pyproject.toml`, test suite, or CI yet, so no build/lint/test commands exist. Planned tooling (decided in `.wayfinder/006-phase1-stack.md`): uv workspaces with Python 3.13; ruff, strict mypy, pytest + Hypothesis; mutmut 3 for mutation testing (needs `fork`, so run it in WSL2 or Linux CI, not native Windows); PostgreSQL via `docker compose` on Docker Engine in WSL2; GitHub Actions. Architecture decisions are recorded in `docs/adr/`. Add the real commands here once they exist. The roadmap says to start code only after the Phase 0 foundational artifacts (ADRs, domain model, module boundaries) are written.

## What DataFoundry is

An AI-assisted data engineering and operational intelligence platform: one modular monolith with five independently usable modules. It is a portfolio piece first. Modules are built one at a time, and each must be evaluated and demoable before the next starts. Build order (decided in `.wayfinder/001-module-scope.md`, which revises the blueprint's order):

1. **Schema Archaeologist** (flagship) — discover, profile, and infer relationships in undocumented databases; versioned schema snapshots. MVP: PostgreSQL + SQLite. Core is statistical/structural inference, not LLM descriptions.
2. **Data Mirage** — synthetic relational data with fidelity and privacy auditing; reuses Schema Archaeologist's profiling and relationship graph. SDV is BSL-licensed, so it is optional, not core. Statistical similarity does not prove privacy.
3. **Pipeline Autopsy** (stretch) — evidence-backed root-cause ranking for pipeline failures, using OpenLineage. The LLM is an investigator, not the source of truth.

Planned, not scheduled:

- **ContractBreaker** — API and data contract testing built on Hypothesis and Schemathesis (wraps them, does not replace them). LLM proposes hypotheses; deterministic infrastructure decides pass/fail.
- **Intent Compiler** — natural language to typed IR to deterministic execution. The LLM is a front end to a conventional compiler; it never runs arbitrary SQL or Python.

Open planning decisions live in the wayfinder map at `.wayfinder/000-map.md`.

## Architecture

- Modular monolith with independently executable workers. Do not split into microservices.
- Stack: Python, Pydantic v2, SQLAlchemy 2, Alembic; Typer CLI (`datafoundry`) plus static HTML reports; FastAPI and React + TypeScript are deferred until after the Schema Archaeologist MVP (`.wayfinder/009-phase1-interface.md`); PostgreSQL for app state, DuckDB for analytics; Ollama for local LLM inference; Dagster, OpenLineage, OpenTelemetry. Everything runs locally at $0.
- Target layout (create directories as needed, not all at once):
  - `apps/` — `cli` (composition root for `datafoundry`), later `api`, `web`, `worker`
  - `packages/` — shared: `core`, `metadata`, `execution`, `ai`, `observability`, `integrations`
  - `modules/` — one folder per module. Most use `domain/ application/ infrastructure/ evaluation/`. `intent_compiler` uses `parser/ ir/ validation/ compiler/ runtime/ evaluation/`. `pipeline_autopsy` uses `ingestion/ reconstruction/ anomaly_detection/ root_cause/ recovery/ evaluation/`.
  - `tests/`, `benchmarks/`, `examples/`, `docs/`, `infra/`
- Shared entities and their vocabulary are defined in `GLOSSARY.md` (Workspace, DataSource, DataAsset, SchemaSnapshot, AnalysisRun, Key, Relationship, Finding, Evidence, Verdict, …). Use those terms, and reuse those entities rather than inventing module-local equivalents. Blueprint entities not yet in the glossary (DatasetVersion, Workflow, Incident, …) are defined by the module that first needs them.
- Promote code into `packages/` only when at least two modules need it.

## Rules

1. Modules may depend on shared packages; shared packages never depend on modules.
2. Cross-module communication goes through documented interfaces or events.
3. Domain logic must not depend on FastAPI, React, or a specific database.
4. Validate every LLM response before it enters domain logic.
5. Every execution has a traceable ID; important operations emit structured events.
6. Every AI-dependent feature has an evaluation suite: versioned dataset, expected outcome, success criterion, model/config versions, latency, failure classification.
7. Every architectural change has a documented reason (ADR).
8. External integrations sit behind adapters.
9. Destructive actions require explicit authorization. Default to read-only DB access; ask before migrations.
10. Immutability: schema snapshots and dataset versions are immutable, execution events are append-only, findings keep their evidence. Never overwrite prior runs or incident data.
11. The platform must work without an LLM. Profiling, generation, testing, deterministic workflows, and event-based reconstruction must still function when Ollama is down.
12. Do not build a custom data catalog or fuzzing engine.

## Docs and Claude Code setup

- Keep this file concise. Put detailed procedures in `docs/` and `.claude/skills/`.
- Planned docs: `PROJECT.md`, `VISION.md`, `ROADMAP.md`, `ARCHITECTURE.md`, `DOMAIN_MODEL.md`, `MODULE_BOUNDARIES.md`, `ENGINEERING_STANDARDS.md`, `AI_ENGINEERING.md`, `EVALUATION_STRATEGY.md`, `THREAT_MODEL.md`, `DEFINITION_OF_DONE.md`.
- Planned subagents in `.claude/agents/`: architect (read-only), backend-engineer, data-engineer, ai-engineer, qa-engineer, security-reviewer. Prefer skills, hooks, and subagents over adding MCP integrations.
