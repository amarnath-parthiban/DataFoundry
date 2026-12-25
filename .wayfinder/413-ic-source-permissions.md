---
id: "413"
title: Per-table permissions and production sources
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "400"
blocked_by: ["406"]
---

## Question

Issue #185. In the MVP any registered DataSource may be read, always read-only, and registering is the only permission (ticket 406). Should a workflow's reads be limited per table, or a source be marked as production so that it is never read?

## Resolution

Decided by the maintainer on 2026-12-11.

- **Not now.** Nothing is built until a source that is not a copy is plausible. The docs keep telling people to register a reader role on a non-production copy.
- **First step when built: a production flag only.** It is a catalog fact of the DataSource, set and read through Schema Archaeologist's `api` (ADR 0004), and it binds every module: `analyze`, `generate`, Intent Compiler and the rest refuse to read a flagged source. It needs a migration, applied only when the maintainer asks.
- **Per-table limits, if ever:** tables only, no columns, declared in the app database, never in a file inside a workflow.

**Taken up on 2026-12-24.** The maintainer asked for the open issues to be worked, #185 among them, although no source that is not a copy is in use yet. Only the first step is built; per-table limits stay as decided above.

- **The flag:** `production`, a column of `data_source` (migration `0015`), false for every source registered before it. `source add --production` sets it, and `source mark <name> --production` or `--not-production` changes it. It is a setting of the DataSource, so it is updated in place; rule 10 covers snapshots, runs, claims and Verdicts, which are untouched. Each change emits `source.marked`.
- **The check:** `readable_source` in Schema Archaeologist's `api` returns a DataSource to open, or raises `ProductionSourceError`. It reads the flag from the catalog each time, so a DataSource fetched earlier does not slip through. `take_snapshot` and `analyze` make the same check themselves; Data Mirage and Intent Compiler get their source from it.
- **Intent Compiler** refuses at `compile` too, with the code `production_source`, although compiling reads only the snapshot: such a Plan could not run. `run` refuses whatever the Approval says, and stores no PlanRun.
- **ContractBreaker and Pipeline Autopsy** open no DataSource, so they have nothing to refuse. A feature that makes them open one uses `readable_source`.
- **Left out:** a reason or a name kept with the flag, and matching two registrations of one database.
