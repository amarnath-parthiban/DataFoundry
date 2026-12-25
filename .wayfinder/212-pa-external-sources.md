---
id: "212"
title: Events from external pipelines (Dagster, Airflow)
labels: [wayfinder:grilling]
status: closed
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

Option 1, chosen by the maintainer on 2026-12-05. No dependency is added.

- **Reading files.** `JsonlEventSource` stays the only adapter: it already reads any OpenLineage 2-0-x RunEvent. `datafoundry autopsy split <file> --out <dir>` turns a file of many runs (Airflow's file transport with `append` on) into one file per WorkflowRun. It groups lines by the `parent` facet's runId, or the event's own runId when it has none. It keeps each line as received and checks every line before it writes anything. It never overwrites a file.
- **Thin Investigations say they are thin.** `blind_detectors` lists the failure classes whose detector had nothing to compare. For a statistic, that means no measure in the failing run with at least `min_healthy_runs` healthy values. For a schema, it means no schema facet in both the failing run and a healthy run. `job_error` is blind only when there is no job run. The Investigation stores the list as `blind` in its `results`. Investigations stored before this read as `None`, meaning not recorded. Results schema version 1 is unchanged, and no migration is needed. `investigate` prints the list, and the report shows it. The ranking and algorithm version 2 are unchanged.
- **Evaluation.** The simulator stays the benchmark, and its Investigations have no blind detector. A hand-built fixture in the shape Airflow's provider documents is a test, not a score. A DAG run whose task runs carry a `parent` facet must reconstruct, and must name `row_count_drop`, `broken_references` and `null_shift` as blind.
- **Known limits.**
  - The fixture is not a recording from a real Airflow run: recording one needs an Airflow install, which is not a dependency here. Replace it with a recording when one is available.
  - A retried task makes two job runs of one Job in a DAG run, and `reconstruct` refused that until the amendment of 2026-12-25 below.
  - The provider facts are checked against its docs (provider 2.x, on 2026-12-05): the `[openlineage] transport` key, the file transport's `log_file_path` and `append`, and the parent facet on task events. The job-name format and the retry runId are not checked.
- **Recording (2026-12-24, roadmap item S4.1):** 24 runs of a DAG in a real Airflow 3.4.1 with provider 2.21.2 are now a fixture, beside the hand-built one, which still covers a schema facet. They split and reconstruct unchanged. Checked by it: the file transport's settings, the parent facet on task events, the job name `<dag>.<task>`, and that a task skipped after an upstream failure emits no event. Python tasks with inlets and outlets carry no schema and no statistics, so `schema_change` is blind too. The retry runId is still not checked. Every DAG of an instance shares the configured namespace, which this module reads as one Workflow: a new known limit. Results are in `docs/EVALUATION_STRATEGY.md`.
- Options 2 (a Dagster event-log adapter) and 3 (a live pull) stay open, for when a user needs them.

**Amendment (2026-12-24, status: accepted by the maintainer on 2026-12-25):** the shared-namespace limit that the recording showed is lifted by ticket 204's amendment of the same day.

**Amendment (2026-12-25, status: accepted by the maintainer on 2026-12-25, roadmap item S4.3):** `reconstruct` accepts a retried Job. Its earlier job runs count as failed attempts when each ended in FAIL or ABORT before the next one started. The last attempt is the Job's run, and `failed_attempts` counts the others; their ExecutionEvents stay stored. Any other repeat of a Job in one WorkflowRun is still refused, such as mapped tasks that share a name, or an attempt with no terminal event. The simulator emits this shape; it has not been checked on a retry recorded from a real Airflow.
