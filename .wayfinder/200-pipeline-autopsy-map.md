---
id: "200"
title: Pipeline Autopsy spec
labels: [wayfinder:map]
status: closed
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

- [Events from external pipelines](212-pa-external-sources.md) (after the MVP, #77): any OpenLineage producer by file, with no dependency; `autopsy split` makes one file per WorkflowRun from Airflow's file transport; an Investigation records `blind`, the failure classes whose detector had no input; a hand-built Airflow-shaped fixture is a test, not a score; Dagster and live pulls wait for a user.
- [Symptom-first Failure scenarios](211-pa-symptom-first-cases.md) (after the MVP, #122): three `late_start` scenarios whose symptom's event comes before its cause's; manifest version 2, 126 cases; a deviation begins at its onset, so a late start dates from when the Job was due (algorithm version 2); the earliest-anomaly baseline stays by `eventTime`; pass bar version 1 unchanged.
- [A held-out set for Narration](213-pa-narration-holdout.md) (after the MVP): 126 held-out cases (seeds 301-303, magnitudes 0.4 and 0.6), scored once per prompt version; prompt version 2 cites before two short sentence fields; `qwen3:8b` 126/126 on both sets.
- [Pipeline Autopsy interface and persistence](209-pa-interface-persistence.md): `datafoundry autopsy` with `simulate`, `ingest`, `investigate`, `narrate`, `report` and `eval`; migration `0004` with five trigger-immutable tables; no row values, `errorMessage` never logged; six new log events; the brief's worked example as the demo; OpenTelemetry deferred; ADR 0009.
- [The LLM's role](208-pa-llm-role.md): optional Ollama Narration of the top 3 Suspects, never re-ranking; validated JSON whose citations and numbers must match the Investigation; a separate command, so ranking works without it; immutable Narration plus ModelInvocation records; local evaluation with validity and agreement ≥ 0.95; model chosen by a 2-model run; `AI_ENGINEERING.md` when it lands.
- [Anomaly detection and root-cause ranking](210-pa-ranking-method.md): one detector per failure class with robust z on 5+ healthy runs; upstream-and-earlier anomalies explain a node (×0.2); score `min(|z|/10, 1)`, threshold 0.3; hand-set and recorded; Evidence names the detector and "explained by"; stdlib `graphlib`, no NetworkX.
- [Reusing Schema Archaeologist and Data Mirage](207-pa-reuse-modules.md): Chinook through `schema_archaeologist.api` as the pipeline's input, batched with sampled noise; the simulator emits its own quality facets; no SA step and no Data Mirage; imports only SA's `api`; nothing moves to `packages/`.
- [Pipeline Autopsy evaluation suite](206-pa-evaluation.md): 18 failure scenarios × 2 magnitudes × 3 seeds with healthy noise; AC@k, false positives, evidence coverage and latency; three baselines; pass bar AC@1 ≥ 0.70, AC@3 ≥ 0.90, beats baselines, FP ≤ 0.10, under 5 s; miss classes; sealed holdout of unseen seeds and magnitudes; in CI.
- [Evidence and Findings across modules](205-pa-evidence-findings.md): own Evidence and Suspect classes, no shared code; Suspects ranked by an immutable Investigation, all kept with their rank; Evidence is observations that must cite ExecutionEvent ids; no Findings and no Verdicts in the MVP.
- [Event ingestion and the deferred entities](204-pa-event-ingestion.md): OpenLineage JSON only, own Pydantic parser behind an `EventSource` port, no client dependency; one JSONL file per WorkflowRun via `ingest`; invalid file rejected whole, duplicates dropped, `eventTime` order, unfinished job runs kept; raw events append-only; Workflow, WorkflowRun, Job, ExecutionEvent, LineageEdge and Lineage dataset in the glossary.
- [Pipeline Autopsy MVP scope](203-pa-mvp-scope.md): only a shipped simulated pipeline (5–8 Jobs, a fan-in, OpenLineage JSONL); six failure classes; a root cause is one lineage node with a class; top 3 of a ranking with Evidence, not calibrated; at least 5 healthy runs of history; one investigation per failed WorkflowRun; no recovery.
- [OpenLineage and Dagster event formats](201-pa-event-formats.md): OpenLineage RunEvents carry optional failure facets and need our own parser (the client only emits); Marquez not needed; Dagster's event log is richer but heavy and a second format.
- [Prior art for root-cause ranking](202-pa-rca-prior-art.md): no public pipeline-failure benchmark, so we build one; AC@k metrics; simple n-sigma plus a known lineage graph is competitive; LLMs only explain or re-rank, checked structurally.

## Not yet specified

- Nothing left in the MVP. Every MVP ticket is closed.

## Post-MVP triage (2026-12-06, decided)

Tickets 214-220 decide the issues ruled out of this map (#75, #76, #78, #82, #83, #84, #85). The maintainer accepted each ticket's Recommendation on 2026-12-06; each Resolution lists the questions still open before building. #75 and #83 are deferred.

Priority order (value for the portfolio against cost):

1. [#85 LLM re-ranking](220-pa-llm-reranking.md): start with the one-hour headroom check on the ranker's AC@k. Everything else on the LLM side depends on its answer.
2. [#84 Data Mirage copies](219-pa-mirage-copies.md): 3-5 hours through a SQLite file, and the only item that joins modules 2 and 3.
3. [#76 Incidents](215-pa-incidents.md): the most visible product feature; build the single-Workflow grouping first.
4. [#82 Verdicts on Suspects](217-pa-suspect-verdicts.md): after #76, because a Verdict is most meaningful on a recurring failure.
5. [#78 calibrated confidence](216-pa-calibrated-confidence.md): report-only, and only if #85 shows the benchmark has wrong rankings to calibrate.
6. [#75 recovery planning](214-pa-recovery-planning.md): deferred; if taken up, a rule-based plan only. Verification in the simulator is close to circular. Taken up on 2026-12-24 as the rule-based plan.
7. [#83 Schema Archaeologist check step](218-pa-sa-check-step.md): defer until an external pipeline lacks quality facets. Taken up on 2026-12-24 as option A on broken references: see the ticket's note.

Dependencies: #85 informs #78 (headroom); #76 comes before #82 and #75 (both are stronger on a group of failures); #84 and #83 are independent, and #83 only matters once #77's external sources are real. #84 and #85 are cheap enough to do first.

Worth doing for the portfolio: #85 as a written result, #84, and #76 in its small form. Not worth it as features: #83, the verification half of #75, and a fitted confidence in #78.

## Out of scope

Each ruled-out feature is kept as a GitHub issue in the "Planned for later" milestone. Out of this map does not mean dropped.

- Specs for ContractBreaker (#79) and Intent Compiler (#80). Each gets its own map.
- Changes to Schema Archaeologist's inference or Data Mirage's generation. Pipeline Autopsy only reads their `api`.
- Replacing Datadog, Monte Carlo or a production orchestrator. This is a permanent boundary, not a feature.
- Multi-tenant hardening (#81), and a web UI (#70).
- From [Pipeline Autopsy MVP scope](203-pa-mvp-scope.md): recovery planning and verification (#75); grouping failures across runs into Incidents (#76); ingest from external pipelines such as Dagster or Airflow (#77); calibrated confidence for root-cause candidates (#78).
- From [Evidence and Findings across modules](205-pa-evidence-findings.md): Verdicts on Suspects (#82).
- From [Reusing Schema Archaeologist and Data Mirage](207-pa-reuse-modules.md): a Schema Archaeologist analysis as a pipeline check step (#83); investigating failures on Data Mirage copies (#84).
- From [The LLM's role](208-pa-llm-role.md): LLM re-ranking of Suspects (#85).
- From [Pipeline Autopsy interface and persistence](209-pa-interface-persistence.md): OpenTelemetry tracing (#86).
