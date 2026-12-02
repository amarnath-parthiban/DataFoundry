---
id: "204"
title: Event ingestion and the deferred entities
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: ["201", "203"]
---

## Question

How do execution events enter Pipeline Autopsy, and what are the entities they populate? Decide:

- The source format: OpenLineage, Dagster's event log, DataFoundry's own events, or more than one behind an adapter.
- How events arrive: a file, an HTTP endpoint, or a pipeline that DataFoundry runs.
- What happens to incomplete, duplicated or out-of-order events.
- Glossary definitions for Workflow, WorkflowRun, Job, LineageEdge, ExecutionEvent and Incident, and which of them the MVP needs at all.

## Resolution

Grilled 2026-12-02.

- **Format:** OpenLineage RunEvent JSON (core schema 2-0-2) is the only input, parsed and validated by Pipeline Autopsy's own Pydantic models behind an `EventSource` port. No `openlineage-python` dependency; the simulator writes the JSON itself. A later Dagster adapter (#77) plugs into the same port.
- **Arrival:** one JSONL file per WorkflowRun, read by an `ingest <file>` command. No HTTP endpoint.
- **Messy events:** an event that fails validation rejects the whole file, and nothing is stored. An exact duplicate (same `runId`, `eventType` and `eventTime`) is dropped and counted. Events are ordered by `eventTime`, not file order. A job run with no terminal event (COMPLETE, FAIL or ABORT) is kept and marked unfinished, which is Evidence in itself.
- **Accumulation:** a job run's state is the merge of its events' facets, with the later `eventTime` winning on a clash. Raw ExecutionEvents are kept unchanged and append-only (rule 10).
- **Entities:** Workflow (identified by its OpenLineage job namespace), WorkflowRun (the subject of an investigation), Job (job runs linked to their WorkflowRun by the `parent` facet), ExecutionEvent (one RunEvent as received) and LineageEdge (from a job run's inputs and outputs) enter `GLOSSARY.md`, with "Lineage dataset" for OpenLineage's dataset, which is not a DataAsset. Incident stays deferred (#76).
