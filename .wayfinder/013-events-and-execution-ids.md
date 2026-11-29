---
id: "013"
title: Structured events and execution IDs in Phase 1
labels: [wayfinder:grilling]
status: open
assignee:
parent: "000"
blocked_by: []
---

## Question

CLAUDE.md rule 5 says every execution has a traceable ID and important operations emit structured events. [Persistence of snapshots, runs and results](010-persistence.md) fixed the AnalysisRun ID (`uuid4`, on every log line); ExecutionEvent is deferred and OpenTelemetry is deferred. For Phase 1, decide:

- Which commands and operations count as executions and get an ID (`snapshot`, `analyze`, `eval`, `verdict`, `source add`)?
- Which operations emit events, and what an event looks like (fields, format, library).
- Where events go (stderr, a JSONL file, a table) and how long they are kept.
- How this stays compatible with a later ExecutionEvent entity and OpenTelemetry without building either now.
