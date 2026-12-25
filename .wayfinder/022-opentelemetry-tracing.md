---
id: "022"
title: OpenTelemetry tracing (#86)
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "000"
blocked_by: ["013", "019"]
---

Status: decided 2026-12-25 (see Resolution). Drafted 2026-12-24 from issue #86.

## Question

[Ticket 013](013-events-and-execution-ids.md) settled when OpenTelemetry is added: when a separate worker or a live event producer exists, with spans to the console or a file only. Neither exists. Does that decision stand, and if so, does issue #86 need to stay open?

## What exists now

- **One process for each operation.** Every command, and `datafoundry serve`, is one invocation with one trace ID. No `apps/worker` exists. Pipeline Autopsy reads event files, and nothing sends it events live.
- **Durations are logged.** `probe.batch` and the events of an analysis, an investigation, a contract run and `generate` carry `duration_ms`, and `generate` also logs the time of each phase.
- **The names already fit.** The trace ID has OpenTelemetry's form (32 lowercase hex characters), and an exporter could read the events from stdlib `logging`, so waiting costs nothing later.
- **The conditions are written down.** [Document 10](../docs/project-reinvention/10_PERFORMANCE_RELIABILITY_AND_OPERATIONS.md) asks for two processes in one operation, or a question about time that the logs could not answer twice. It marks both as not met.

## Options

### A. Keep the decision, close the issue

Ticket 013 keeps the trigger. #86 closes as not planned, and the ticket or ADR that adds a worker or a live producer takes tracing up as part of its own work.
- Cost: none.

### B. Keep the decision, keep the issue open

As today, without the `needs-decision` label, because the decision is made.
- Cost: none. The backlog keeps an item that nobody can start.

### C. Build it now, for one process

An adapter in `apps/cli` turns the existing events into spans and writes them to a file, behind an option.
- Cost: a direct dependency on the OpenTelemetry SDK (only its `opentelemetry-api` package is installed today, through another package), an adapter, and tests that no span holds a value the logs may not hold.
- Risk: low, but so is the gain. The file repeats what the JSONL log already says, in a format that needs a viewer.

## Recommendation

**A.** The trigger is a good one and has not fired. An open issue adds nothing that ticket 013 does not already say.

## Questions for the maintainer

1. Close #86 (A), keep it open without the label (B), or build the file exporter now (C)?

## Resolution

Decided by the maintainer on 2026-12-25.

- **Option A: not planned.** Issue #86 is closed.
- Ticket 013 keeps the trigger, a separate worker or a live event producer. The ticket or ADR that adds either one decides on tracing too.
