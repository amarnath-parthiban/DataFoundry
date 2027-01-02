---
id: "013"
title: Structured events and execution IDs in Phase 1
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: []
---

## Question

CLAUDE.md rule 5 says every execution has a traceable ID and important operations emit structured events. [Persistence of snapshots, runs and results](010-persistence.md) fixed the AnalysisRun ID (`uuid4`, on every log line); ExecutionEvent is deferred and OpenTelemetry is deferred. For Phase 1, decide:

- Which commands and operations count as executions and get an ID (`snapshot`, `analyze`, `eval`, `verdict`, `source add`)?
- Which operations emit events, and what an event looks like (fields, format, library).
- Where events go (stderr, a JSONL file, a table) and how long they are kept.
- How this stays compatible with a later ExecutionEvent entity and OpenTelemetry without building either now.

## Resolution

Grilled 2026-11-28. Inputs: [Persistence of snapshots, runs and results](010-persistence.md), [Module boundaries and shared packages](012-module-boundaries.md). No ADR: nothing here is hard to reverse.

- **Not ExecutionEvents.** ExecutionEvent stays deferred and means an event from a WorkflowRun under investigation (Pipeline Autopsy). DataFoundry's own events are operational log records, not a domain entity, and get no glossary entry. "Compatible later" means compatible with OpenTelemetry only.
- **Trace ID:** every CLI invocation (`source add`, `snapshot`, `snapshot diff`, `analyze`, `report`, `verdict`, `eval`) gets a `trace_id`: a `uuid4` as 32 lowercase hex characters (the W3C trace-id shape). `apps/cli` generates it. Entity IDs (run, snapshot, verdict, eval report) stay separate. The AnalysisRun's metadata document and the eval JSON report record the `trace_id`.
- **Events are stdlib `logging` records** with an `event` name and fields passed via `extra=`. `apps/cli` installs the handlers: a JSON formatter and a filter that stamps `trace_id` from a contextvar. Modules call only `logging.getLogger(__name__)`. `domain` logs nothing; use cases log counts from what the domain returns. No structlog, no event bus, no port.
- **Run ID:** every line carries `trace_id`. Only `run.*` and `phase.*` lines carry `run_id`, via a `LoggerAdapter` in the use case. One invocation runs at most one AnalysisRun, so `trace_id` maps to it. This amends "every log line carries the run ID" in [Persistence of snapshots, runs and results](010-persistence.md).
- **Sinks:**
  - One JSONL file per invocation at DEBUG, named `<utc-timestamp>-<command>-<trace_id>.jsonl`, in `DATAFOUNDRY_LOG_DIR` (default `~/.datafoundry/logs`). Each line is flushed as written, so a killed process leaves its lines.
  - Human-readable lines on stderr at INFO; a global `-v` switches to DEBUG. stdout holds only results and printed IDs.
  - No database table: `eval` never writes to the app database.
- **Line shape:** a flat JSON object. Reserved keys use OpenTelemetry log-model names: `timestamp` (RFC 3339 UTC, milliseconds), `severity`, `event`, `trace_id`, `logger`, and `message` when there is free text. Event fields are top-level; a field that collides with a reserved key fails a test. `schema_version: 1` appears only on `command.started`.
- **Catalogue** (event names are string constants in one module per emitting layer; no generic function tracing):
  - All commands: `command.started` (command, DataFoundry version, Python version, platform, `schema_version`), then `command.completed` (duration_ms, exit code) or `command.failed` (error class, message, traceback).
  - `snapshot`: `snapshot.created` or `snapshot.unchanged` (snapshot ID, asset and column counts, duration).
  - `analyze`: `run.started` (run ID, snapshot ID, model version); one `phase.completed` per phase (read structure, profile, generate candidates, prune, probe containment, score, select, reconcile, derive Findings, persist) with duration_ms and counts in and out; then `run.completed` (Key, Relationship and Finding counts) or `run.failed`. (Amended 2026-12-06, issue #152: `run.completed` also carries `verdicts_applied`, the number of reject Verdicts that lowered a candidate, [ticket 017](017-sa-verdict-learning.md).) (Amended 2026-12-23, roadmap item S1.1: it also carries `undecided_count`, the number of undecided claims stored.) Phase timings are computed once, stored in the run's metadata for the report, and emitted.
  - DuckDB probe: `probe.batch` at DEBUG (batch size, duration).
  - `generate` (added 2026-11-30, [Data Mirage map](100-data-mirage-map.md)): `generation.started` (dataset ID, run ID, seed), then `generation.completed` (table and row counts, duration_ms) or `generation.failed` (error class). No values. Amended 2026-12-04 (issue 65): `generation.completed` also carries `phase_ms`, each phase's duration (read, baseline, generate, fidelity, integrity, privacy, charts, write, record). Amended 2026-12-23 ([ADR 0020](../docs/adr/0020-schema-graph-contract.md)): `generation.graph_read` (run ID, and the Keys and Relationships used, counted by reason) follows `generation.started`.
  - Pipeline Autopsy (added 2026-12-02, [Pipeline Autopsy map](200-pipeline-autopsy-map.md)): `ingest.completed`, `investigation.started`, `investigation.completed`, `investigation.failed`, `narration.completed` and `narration.failed`. No values, and never an `errorMessage`. Added 2026-12-24 ([ticket 214](214-pa-recovery-planning.md)): `recovery_plan.recorded` (recovery_plan_id, investigation_id, steps, rules_version), never a Job's name.
  - `analyze --narrate` (added 2026-12-05, [ticket 018](018-sa-narration.md)): a `narrate` phase, then `narration.completed` (model, digest, prompt version, claim and valid counts, failure classes, latency_ms) or `narration.failed` at WARNING when the model is unavailable. Never the prompt or the model's text.
  - `verdict.recorded`, `source.added`. Amended 2026-12-24 ([ticket 413](413-ic-source-permissions.md), issue #185): `source.added` also carries `production`, and `source.marked` (source ID, name, `production`) is emitted each time the flag is set or cleared.
  - Any command on the local app state (added 2027-01-02, [ADR 0026](../docs/adr/0026-local-app-state-in-a-sqlite-file.md)): `state.created` (the file's version) and `state.upgraded` (the version before and after). The message names the file.
  - `eval`: `eval.fold.completed` per held-out database (metrics), `eval.completed` (pass-bar status, report ID).
- **Never logged:** raw argv, connection URLs, sample values, row data. Allowed: IDs, counts, durations, names of DataSources, assets and columns, error class and message. Driver messages may echo a value; record that in `THREAT_MODEL.md`.
- **Retention:** kept forever, with no rotation or cleanup command. The user deletes the directory. Documented in the README and `THREAT_MODEL.md` (logs hold asset and column names).
- **Tests:** (1) `analyze` on SQLite Chinook with in-memory repositories: every line parses and has `trace_id`; the sequence is `command.started`, `run.started`, phases in order, `run.completed`, `command.completed`; the run's metadata records the same `trace_id`. (2) `source add` with a password URL: the password appears nowhere in the log file.
- **OpenTelemetry** stays out until a second process exists (a worker or the API). Its logs bridge hooks stdlib `logging` then.

- **Answered by the maintainer on 2026-12-11 (issue #86):** `datafoundry serve` does not meet the trigger: it is one CLI invocation with one trace ID (ticket 019). The trigger is a separate worker (`apps/worker`) or a producer sending events live. When built, spans go to the console or a file only, with no collector service.
