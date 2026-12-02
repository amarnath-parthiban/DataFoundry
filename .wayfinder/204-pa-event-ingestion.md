---
id: "204"
title: Event ingestion and the deferred entities
labels: [wayfinder:grilling]
status: open
assignee:
parent: "200"
blocked_by: ["201", "203"]
---

## Question

How do execution events enter Pipeline Autopsy, and what are the entities they populate? Decide:

- The source format: OpenLineage, Dagster's event log, DataFoundry's own events, or more than one behind an adapter.
- How events arrive: a file, an HTTP endpoint, or a pipeline that DataFoundry runs.
- What happens to incomplete, duplicated or out-of-order events.
- Glossary definitions for Workflow, WorkflowRun, Job, LineageEdge, ExecutionEvent and Incident, and which of them the MVP needs at all.
