---
id: "212"
title: Events from external pipelines (Dagster, Airflow)
labels: [wayfinder:grilling]
status: open
assignee: Amarnath Parthiban
parent: "200"
blocked_by: ["201", "204"]
---

## Question

Issue #77. Pipeline Autopsy only investigates the simulated pipeline it ships. How should it read events from pipelines that run elsewhere? Decide:

- Which sources come first: OpenLineage emitted by Airflow, OpenLineage emitted by Dagster, or Dagster's own event log.
- How the events arrive: files as today, a pull from a store (Marquez, Dagster's instance), or an HTTP endpoint.
- What a real source lacks that the detectors need (statistics facets, the `parent` facet, a stable Workflow namespace), and what an Investigation says when it is missing.
- Which new dependencies, if any, it may add. Each one needs the maintainer's OK.
- How it is evaluated, with no ground truth from a real pipeline.

## Known (tickets 201, 204)

- **The port exists.** `EventSource` (`ingestion/source.py`) gives an `EventBatch`; `JsonlEventSource` is the only adapter. A new source is another adapter that yields OpenLineage RunEvents, so reconstruction, detection and ranking stay unchanged.
- **Airflow** emits OpenLineage through its own provider (`apache-airflow-providers-openlineage`). Its file or HTTP transport can write the same JSONL we read. The task-level `parent` facet links tasks to the DAG run. Whether it emits `outputStatistics` or `dataQualityMetrics` depends on the operator. Not verified here.
- **Dagster** has no first-party OpenLineage emitter: `dagster-openlineage` 0.2.1 is community-maintained and swallows failures. Its own event log is richer (`STEP_FAILURE`, `ASSET_FAILED_TO_MATERIALIZE`, `ASSET_CHECK_EVALUATION`). But it is a second format, and the `dagster` package brings about 53 packages, grpcio among them.
- **Without statistics facets**, only three detectors have input: start offsets, schema diffs and job errors. Row-count, null and orphan detectors see nothing. That is the common case for a real pipeline.

## Options

1. **Airflow and any OpenLineage producer, by file. No dependency.** Document how to point Airflow's OpenLineage file transport at a directory, and ingest one JSONL file per DAG run. The parser already accepts any OpenLineage 2-0-x RunEvent. Add a fixture recorded from a real Airflow run. Report which detectors had no input, so a thin Investigation says it is thin.
2. **Option 1, plus a Dagster event-log adapter.** It reads an exported Dagster event log (JSON), with no `dagster` dependency, and maps steps and asset materializations to RunEvents. Our own mapping, so it is ours to keep correct.
3. **Option 1, plus a live pull** from Marquez's API or Dagster's GraphQL with `httpx`: one new dependency, and a network adapter to secure.
4. **Not yet.** Keep #77 for later.

## Recommendation

Option 1 now. It adds no dependency and uses the port as designed. Its new work is the honest part: telling the user which detectors had nothing to look at. Option 2 is next if a Dagster user needs it. Option 3 waits until there is an API or a worker to host it (#70).

## Evaluation

A real pipeline has no ground truth. The simulator stays the benchmark. A recorded fixture from each real source checks that it parses and reconstructs, and shows which detectors get input. Both checks are tests, not a score.

## Resolution

Not decided yet.
