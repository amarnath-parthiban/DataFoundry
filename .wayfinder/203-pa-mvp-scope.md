---
id: "203"
title: Pipeline Autopsy MVP scope
labels: [wayfinder:grilling]
status: closed
assignee: Amarnath Parthiban
parent: "200"
blocked_by: ["201", "202"]
---

## Question

What does the Pipeline Autopsy MVP investigate, within 50–70 hours? Decide:

- Which pipelines: a simulated pipeline DataFoundry runs itself, external pipelines (Dagster or others), or both.
- Which failure classes it covers (for example late or missing input, row-count drop, schema change, orphaned keys, failed check, job error).
- What a root cause is: a job, an event, a data asset, or a pair of them.
- What the ranking outputs: how many candidates, with what confidence and Evidence.
- Whether recovery planning and verification are in the MVP.

## Resolution

Grilled 2026-12-02.

- **Pipelines:** only a pipeline DataFoundry ships and runs itself: a small multi-stage ETL in Python and DuckDB (ingest files, stage, join, build a reporting table) that emits OpenLineage RunEvents as JSONL. It is one Workflow of 5–8 Jobs with at least one fan-in, so a symptom can sit downstream of two possible causes. External pipelines are later (#77), through the same ingest adapter.
- **Failure classes:** six. Late or missing input; row-count drop; schema change (column dropped, renamed or retyped); broken references (orphaned foreign-key values); null or distribution shift in a column; job error (an exception in a step). They cover loud failures (a FAIL event) and silent ones (a COMPLETE run with bad data).
- **Root cause:** one node of the WorkflowRun's lineage graph, a Job run or a dataset, labelled with one failure class. The benchmark scores the right node at top-k; the class is reported but not required for a hit.
- **Ranking output:** every candidate node is ranked; the top 3 are shown, each with a score, a failure class and its Evidence (deviation, timing, upstream state). The score ranks; it is not a calibrated probability (calibration is #78).
- **History:** an investigation compares the failed WorkflowRun with earlier healthy runs of the same Workflow and needs at least 5; with fewer it refuses with a clear error. The simulator runs the pipeline healthy before each injected failure.
- **One investigation per failed WorkflowRun.** Grouping failures across runs into Incidents is later (#76).
- **Recovery** planning and verification are out of this map (#75).
- Every feature ruled out of this map is a GitHub issue in the "Planned for later" milestone.
