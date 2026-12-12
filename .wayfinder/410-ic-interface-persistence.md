---
id: "410"
title: Interface and persistence
labels: [wayfinder:grilling]
status: closed
assignee:
parent: "400"
blocked_by: ["404", "406", "407", "408"]
---

## Question

How is Intent Compiler used, and what does it keep? Decide:

- The CLI under `datafoundry` (for example compile, plan, approve, run, report, eval), and the demo script.
- The plan shown before execution (the brief's execution visualization): in the terminal, as an offline page with the shared report kit (ADR 0012), or both.
- What is persisted, append-only (rule 10): the request, the IR, the validation result, the plan, the approval, the run and its events; in which tables, in migration `0010`, applied only on request.
- What is never stored: rows read from a source, credentials, and a model's raw output beyond what the evaluation needs.
- Structured events and a trace ID per run (rule 5).
- Whether the local HTTP API (ticket 019) gets read-only endpoints, and whether approval can be given there.
- Whether a hard-to-reverse choice needs an ADR.

Needs the maintainer's decision: the migration and any ADR.

## Resolution (2026-12-11)

The maintainer chose migration `0010`, ADR 0018 and a CLI-only MVP on 2026-12-11. Terms are as in [404](404-ic-ir-operations.md) and `GLOSSARY.md`.

- **CLI**, under `datafoundry intent`:
  - `compile --source <name> (--file <intent.yaml> | --request "<text>")`: reads the written form or asks the model (405), runs the passes (406) and the optimizer, compiles (407), stores the attempt, and prints the Plan with its id and hash. It exits 1 on a refusal, which is stored with its validation result.
  - `plan <plan-id> [--out <dir>]`: prints the Plan again, or writes `plan.json` and an offline `plan.html` into a new folder.
  - `approve <plan-id> [--by <name>]`: records an Approval (406).
  - `run <plan-id> [--out <dir>] [--memory-limit] [--timeout] [--max-rows]`: runs the Plan (407), stores the PlanRun and its events, and prints the result's first rows and the run folder.
  - `report <run-id> [--out <dir>]`: writes `plan_run.json` and an offline `plan_run.html` holding:
    - the Plan, the Approval and the outcome;
    - the failed Step and its class, if any;
    - the result's columns, row count and hash.

    It holds no rows: those are in the run folder and in what the Intent exported or reported.
  - `eval [--reference] [--holdout] [--model <name>]`: ticket 409's evaluation. It writes `intent_evaluation.json` and its page into a new folder.
- **Demo:** `scripts/demo_intent.py` registers Northwind (through Schema Archaeologist's `api`, 408) in in-memory app state and takes its snapshot. It then:
  1. compiles the shipped `late_orders.yaml`, prints its Plan and writes `plan.html`;
  2. approves the Plan, because it exports;
  3. runs it, exporting the late orders by country to a new folder;
  4. writes the reports.

  If Ollama is up, it also compiles ticket 403's Request and shows that Plan beside the written one. With Ollama down, it says so and still finishes (rule 11).
- **The Plan is shown both ways:** as numbered Steps in the terminal, and as an offline, scriptless `plan.html` built with the shared report kit (ADR 0012), with every name escaped, as `contract_run.html` is.
- **Migration `0010`**, applied only when the maintainer asks (rule 9). Every table is append-only, with PostgreSQL triggers refusing UPDATE, DELETE and TRUNCATE (ADR 0003). Every JSONB document carries `schema_version` (ticket 010).
  - `intent`:
    - the IR document, its SHA-256 hash, its origin (`file` or `request`) and the DataSource;
    - the Request text when the origin is `request`.
  - `intent_plan`, one row per compile attempt:
    - the Intent and the snapshot it was checked against, and the outcome (`planned` or `refused`);
    - the validation result with its rule codes;
    - for a Plan: the optimized Steps and the dropped ones, the SQL compiled for each Step, the output types, the warnings, the read tables' structure hashes, whether approval is needed, the Plan's hash and the compiler's version.
  - `intent_approval`: the Plan, its hash, who approved and when.
  - `intent_model_invocation`: one per model call (405). It holds the model, digest, prompt version, temperature, latency, token counts, the outcome and failure class, and the Intent it produced. The raw answer is kept only when it failed validation, capped at 16 KB, to classify the miss. A valid answer is kept as its Intent.
  - `plan_run`: the Plan, the Approval if one was needed, the trace ID and the start and end times. Also the outcome, the failed Step and its failure class, check counts, the limits used, the result's columns, row count and SHA-256, and the run folder and export folder. It is written once, when the run ends.
  - `plan_run_event`: append-only events of a PlanRun, kept apart from Pipeline Autopsy's ExecutionEvents, which are received, not emitted.
- **Never stored in the app database:**
  - rows read from a source or computed from them: the result is a Parquet file in the run folder, and exports and reports are the files the Intent asked for (407);
  - credentials;
  - DuckDB's error messages, which can quote a value (407);
  - a model's raw answer when it was valid.

  The Request text is stored with its Intent, because a person approves the Plan beside it. It is never logged.
- **Rule 5:** each compile and each run has a trace ID. The events are `intent.compiled`, `intent.refused`, `plan.approved`, `plan_run.started`, `plan_run.step_finished`, `plan_run.completed` and `plan_run.failed`. They carry ids, hashes, rule codes, failure classes, counts and durations, never the Request, a value, SQL or the model's text.
- **HTTP API: none in the MVP.** Read-only endpoints, and approval over HTTP, are issue #189.
- **ADR:** [ADR 0018](../docs/adr/0018-intent-compiler-compiles-a-typed-ir.md) (proposed). The model produces only the written form of a typed IR. The compiler builds SQL from that IR with sqlglot and runs it on DuckDB, with the source attached read-only. No SQL or code from a model ever runs.

## HTTP API, issue #189 (2026-12-11)

- `datafoundry serve` lists and reports Intent Compiler's records, read-only: `GET /api/plans` (every compile, a Plan or a refusal, newest first, with its source, origin, Step count and whether it is approved), `/api/plans/{id}` (the same JSON as `plan.json`), `/api/plan-runs` (newest first, with outcome, failed Step, failure class and result row count) and `/api/plan-runs/{id}` (as `plan_run.json`). An unknown id is 404.
- The IntentStore gains `attempts()` and `runs()`, newest first.
- Nothing compiles, approves or runs over HTTP. An Approval over HTTP would need the CSRF token Verdicts use (ADR 0015) and its own threat-model work: a page that approves sends the Plan to run with the serving user's name. It stays a CLI command.
