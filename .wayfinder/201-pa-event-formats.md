---
id: "201"
title: OpenLineage and Dagster event formats
labels: [wayfinder:research]
status: open
assignee:
parent: "200"
blocked_by: []
---

## Question

What do the candidate event sources actually carry, and what does each cost to adopt?

- OpenLineage: the RunEvent model (event types, run, job, inputs, outputs) and the facets that bear on failures (error message, row counts and output statistics, schema, data quality metrics and assertions, parent run). The current spec version.
- The `openlineage-python` client: version, licence, dependencies, Python 3.13 and Windows support. Whether events can be read and validated offline without Marquez.
- Marquez: what it adds and what it costs to run locally.
- Dagster: its event log (event types, asset materializations, asset checks, step failures), whether it emits OpenLineage natively or through a maintained integration, and its install footprint on Python 3.13 and Windows.
