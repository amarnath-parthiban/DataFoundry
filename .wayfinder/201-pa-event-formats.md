---
id: "201"
title: OpenLineage and Dagster event formats
labels: [wayfinder:research]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: []
---

## Question

What do the candidate event sources actually carry, and what does each cost to adopt?

- OpenLineage: the RunEvent model (event types, run, job, inputs, outputs) and the facets that bear on failures (error message, row counts and output statistics, schema, data quality metrics and assertions, parent run). The current spec version.
- The `openlineage-python` client: version, licence, dependencies, Python 3.13 and Windows support. Whether events can be read and validated offline without Marquez.
- Marquez: what it adds and what it costs to run locally.
- Dagster: its event log (event types, asset materializations, asset checks, step failures), whether it emits OpenLineage natively or through a maintained integration, and its install footprint on Python 3.13 and Windows.

## Resolution

Researched 2026-12-02. Findings and sources are on branch `research/pa-event-formats`, commit `771df48`, file `research/pa-event-formats.md`, never merged.

- **OpenLineage:** spec 1.55.0 (2026-10-30), core schema 2-0-2. A RunEvent needs `eventTime`, `producer`, `schemaURL`, `run` and `job`; `eventType` is START, RUNNING, COMPLETE, ABORT, FAIL or OTHER. Events for one run accumulate, so a consumer merges them by `runId`.
- **Failure facets:** `errorMessage`, `parent`, `schema`, `inputStatistics` and `outputStatistics` (row count, size, file count), `dataQualityMetrics`, `dataQualityAssertions`. All optional: a FAIL may carry no error text, so Evidence is only as good as the producer.
- **Client:** `openlineage-python` 1.55.0, Apache-2.0, pure Python, supports 3.13, 17 packages. It emits (HTTP, console, file, Kafka) but documents no reader or validator: ingesting means our own parser against the published JSON Schemas. The file transport writes JSONL, which suits fixtures.
- **Marquez:** a store, API and UI, needing two containers. Not needed to read events.
- **Dagster:** no native OpenLineage emission found; `dagster-openlineage` 0.2.1 is community-maintained, swallows failures and documents no error or row-count facets. Dagster's own event log is richer (`STEP_FAILURE` with error source, `ASSET_FAILED_TO_MATERIALIZE`, `ASSET_CHECK_EVALUATION`), but it is a second format and costs about 53 packages including grpcio and pywin32.
- **Bearing on the MVP:** OpenLineage RunEvent JSON parsed by our own code behind an adapter is the cheapest canonical input; Dagster is an optional later source. Not verified: Dagster materialization row counts and its pins against `uv.lock`. Ticket 204 decides.
