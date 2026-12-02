---
id: "209"
title: Pipeline Autopsy interface and persistence
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: ["204", "205"]
---

## Question

How is Pipeline Autopsy used, and what does it store? Decide:

- CLI commands and their outputs, the offline report, and the demo.
- Tables for migration `0004` (applied only on request), with append-only events and immutable investigations (rule 10), including Narrations and their ModelInvocations (ticket 208).
- What is never stored or logged.

## Resolution

Grilled 2026-12-02.

- **Commands**, in a `datafoundry autopsy` group:
  - `simulate --scenario <id> --seed <n> --out <dir>` writes the healthy runs and the failing run as JSONL files.
  - `ingest <file>` stores one WorkflowRun and prints its id.
  - `investigate <workflow-run-id>` stores an Investigation and prints the top 3 Suspects.
  - `narrate <investigation-id>` asks Ollama for a Narration (optional).
  - `report <investigation-id>` writes `investigation.json` and an offline `investigation.html` with the lineage graph, Suspects, Evidence and any valid Narration.
  - `eval [--holdout]` writes `autopsy_evaluation.json` and an HTML page.
- **Migration `0004`** (applied only on request): five tables, with UPDATE and DELETE forbidden by triggers as in ticket 010. `workflow_run` (namespace, OpenLineage run id, the ingested file's SHA-256, duplicate count); `execution_event` (each raw event as JSONB); `investigation` (WorkflowRun, healthy run ids, config, algorithm version, Suspects as a JSONB document); `narration` (Investigation, statements, valid or failed, rejection reason); `model_invocation`. Job runs and LineageEdges are not stored; they are recomputed from the events.
- **Never stored or logged:** row values (events carry statistics only, and the simulator emits none). `errorMessage` is stored as received but never logged. Only Evidence is sent to the model. Ticket 013's catalogue gains `ingest.completed`, `investigation.started`, `investigation.completed`, `investigation.failed`, `narration.completed` and `narration.failed`.
- **Demo:** `scripts/demo_autopsy.py` replays the brief's worked example. A late input upstream of the fan-in leaves the reporting table short. "Blame the symptom" names the reporting table; the ranker names the ingest Job, with its Evidence.
- **OpenTelemetry** stays deferred: everything runs in one process. Tracked as #86.
- **ADR 0009** records the module's shape: its own simulated pipeline, its own OpenLineage parser, a hand-set deterministic ranker, and an LLM limited to Narration.
