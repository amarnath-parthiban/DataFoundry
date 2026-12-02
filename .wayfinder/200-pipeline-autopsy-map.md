---
id: "200"
title: Pipeline Autopsy spec
labels: [wayfinder:map]
status: open
---

## Destination

A build-ready spec for the Pipeline Autopsy MVP: which failures it investigates, how it ingests execution events and lineage, how it ranks root causes with Evidence, the LLM's role, how it is evaluated, its interface and what it persists. Coding can start with nothing left to decide.

## Notes

- Pipeline Autopsy is module 3, a stretch, in [Module scope and order for 6 months](001-module-scope.md). Opened from issue #72 on 2026-12-02; #72 closes when this map closes.
- Gate (decided 2026-12-02): "evaluated and demoable" means evaluated honestly, with misses reported and tracked. Schema Archaeologist's recall miss (#36) and Data Mirage's rare-copy misses (#51, #52) do not block this module.
- Budget: 50–70 hours for the whole MVP, build and evaluation included. Every ticket is scoped to fit it.
- The original brief is in `docs/background/` (blueprint §4.5 and Phase 5, module brief §1). It is historical: the maps override it. Its core idea stands: the LLM is an investigator, not the source of truth; root-cause candidates need observable Evidence.
- Already fixed by earlier decisions:
  - CLAUDE.md rules 4 (validate LLM output), 6 (an evaluation suite for every AI-dependent feature), 8 (adapters), 10 (execution events append-only, findings keep their evidence) and 11 (works without an LLM).
  - A module imports another module's `api` only, enforced by import-linter; code moves into `packages/` only when two modules need the code itself ([Module boundaries and shared packages](012-module-boundaries.md)).
  - Workflow, WorkflowRun, Job, LineageEdge, ExecutionEvent and Incident were deferred to the module that needs them ([Shared domain model and glossary](005-domain-model.md)). ExecutionEvent means an event from a WorkflowRun under investigation, not DataFoundry's own log records ([Structured events and execution IDs](013-events-and-execution-ids.md)).
  - Dagster, OpenLineage, OpenTelemetry and Ollama were deferred to their module ([Phase 1 stack and dev environment](006-phase1-stack.md)). The OpenLineage client is Apache-2.0; pin it behind an adapter ([Tooling landscape check](002-tooling-landscape.md)).
- Facts that shape the questions (checked 2026-12-02 at `07492d9`):
  - Schema Archaeologist's `Finding` has four fixed kinds (`orphaned_values`, `declared_key_violated`, `declared_relationship_violated`, `asset_without_key`), and its `Evidence` holds model features, contributions, rivals and observations. Both are its own domain classes, exported through `schema_archaeologist.api`.
  - `packages/` holds only `source_access`. No `ModelInvocation` code exists yet.
  - OpenLineage, Dagster, NetworkX and OpenTelemetry are not in `uv.lock`. Ollama 0.40.19 is installed with no models pulled.
  - Migrations `0001` to `0003` exist; the next is `0004`, applied only on request.
- Each grilling ticket is the user's decision. Record vocabulary in `GLOSSARY.md` and hard-to-reverse choices in `docs/adr/`.

## Decisions so far

- [OpenLineage and Dagster event formats](201-pa-event-formats.md): OpenLineage RunEvents carry optional failure facets and need our own parser (the client only emits); Marquez not needed; Dagster's event log is richer but heavy and a second format.
- [Prior art for root-cause ranking](202-pa-rca-prior-art.md): no public pipeline-failure benchmark, so we build one; AC@k metrics; simple n-sigma plus a known lineage graph is competitive; LLMs only explain or re-rank, checked structurally.

## Not yet specified

- OpenTelemetry: ticket 013 deferred it until a second process exists; revisit if the MVP runs pipelines in their own process.
- How anomalies are detected (statistical tests, Isolation Forest or other), once the failure classes are known.
- Recovery planning and verification, if the MVP scope keeps recovery in.
- An Ollama model bake-off task, if the LLM's role keeps an LLM.
- Approvals for new dependencies (OpenLineage client, NetworkX, Dagster), once ingestion is decided.
- ADRs the answers force.

## Out of scope

- Specs for ContractBreaker and Intent Compiler. Each gets its own map.
- Changes to Schema Archaeologist's inference or Data Mirage's generation. Pipeline Autopsy only reads their `api`.
- Replacing Datadog, Monte Carlo or a production orchestrator.
- Multi-tenant hardening, and a web UI (issue #70).
