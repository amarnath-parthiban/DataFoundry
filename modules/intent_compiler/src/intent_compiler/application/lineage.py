"""A PlanRun as OpenLineage RunEvents (core schema 2-0-2) that `autopsy ingest` reads (issue #187).

The PlanRun is the WorkflowRun and each Step that ran is a Job run with the PlanRun as its
parent. The Workflow, the namespace every Job is in, is the Intent: every run of the same
Intent is a run of the same Workflow, so Pipeline Autopsy compares a failed run with the
earlier healthy runs of that Intent.

Datasets: a `read` Step reads its source table, every other Step reads the tables of the Steps
it reads, an `export` writes its folder (named under `exports/`, never a local path), and every
Step that returns a table writes a table named for it. Facets carry column names and families,
row counts and the failure's class, rule and count: never a value read from the source, nor
DuckDB's message, which can quote one (ticket 407).

Only durations are stored per Step, and the Steps run one after another, so a Step starts when
the one before it ended, counted from the PlanRun's start. A Step that failed ends when the
PlanRun did; the Steps after it did not run and have no events. A failure after every Step
ran (the result over the row limit) is on the WorkflowRun alone.
"""

import json
import uuid
from datetime import datetime, timedelta
from typing import Any

from intent_compiler.application import events
from intent_compiler.application.report import PlanRunReport
from intent_compiler.ir.model import SINKS, Export, Read, inputs

RUN_EVENT_SCHEMA = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"
PRODUCER = "urn:datafoundry:intent-compiler:1"
WORKFLOW_JOB = "plan_run"
STEPS = "duckdb://plan_run"  # the run's own tables, which die with it
EXPORTS = "file://exports"

_FACET_VERSIONS = {
    "ParentRunFacet": "1-1-0",
    "ErrorMessageRunFacet": "1-0-1",
    "SchemaDatasetFacet": "1-1-1",
    "OutputStatisticsOutputDatasetFacet": "1-0-2",
}


def workflow_namespace(intent_hash: str) -> str:
    return f"datafoundry.intent.{intent_hash[:16]}"


def lineage_events(report: PlanRunReport) -> list[dict[str, Any]]:
    """The PlanRun's RunEvents, in `eventTime` order."""
    run = report.run
    plan = report.plan.attempt.plan
    assert plan is not None  # a PlanRun is only ever of a compiled Plan
    namespace = workflow_namespace(plan.intent_hash)
    source = f"{plan.source_kind}://{plan.source}"
    columns = {step.name: step.columns for step in plan.steps}
    finished = {
        str(e.payload["step"]): e.payload
        for e in report.events
        if e.name == events.PLAN_RUN_STEP_FINISHED
    }
    parent = {
        "parent": _facet(
            "ParentRunFacet",
            job={"namespace": namespace, "name": WORKFLOW_JOB},
            run={"runId": str(run.id)},
        )
    }
    error = _error(run.failure_class, run.check_rule, run.check_count)

    def event(
        kind: str,
        at: datetime,
        run_id: uuid.UUID,
        job: str,
        run_facets: dict[str, Any],
        **datasets: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "eventType": kind,
            "eventTime": min(at, run.finished_at).isoformat(),
            "run": {"runId": str(run_id), "facets": run_facets},
            "job": {"namespace": namespace, "name": job},
            "inputs": datasets.get("inputs", []),
            "outputs": datasets.get("outputs", []),
            "producer": PRODUCER,
            "schemaURL": RUN_EVENT_SCHEMA,
        }

    by_name = {step.name: step for step in plan.intent.steps}
    # The order the Steps ran in: the runner writes exports and reports after every table.
    ran = list(finished)
    if run.failed_step is not None and run.failed_step not in finished:
        ran.append(run.failed_step)
    found = [event("START", run.started_at, run.id, WORKFLOW_JOB, {})]
    at = run.started_at
    for name in ran:
        step, done = by_name[name], finished.get(name)
        step_id = uuid.uuid5(run.id, step.name)
        read = (
            [{"namespace": source, "name": step.table}]
            if isinstance(step, Read)
            else [{"namespace": STEPS, "name": name} for name in inputs(step)]
        )
        found.append(event("START", at, step_id, step.name, parent, inputs=read))
        written: list[dict[str, Any]] = []
        if isinstance(step, Export):
            written.append({"namespace": EXPORTS, "name": step.folder})
        elif step.op not in SINKS:
            fields = [{"name": c.name, "type": c.family} for c in columns[step.name] or ()]
            table: dict[str, Any] = {
                "namespace": STEPS,
                "name": step.name,
                "facets": {"schema": _facet("SchemaDatasetFacet", fields=fields)},
            }
            if done is not None and done.get("rows") is not None:
                table["outputFacets"] = {
                    "outputStatistics": _facet(
                        "OutputStatisticsOutputDatasetFacet", rowCount=done["rows"]
                    )
                }
            written.append(table)
        if done is None:
            failed = {**parent, **error}
            found.append(event("FAIL", run.finished_at, step_id, step.name, failed, inputs=read))
            break
        at += timedelta(milliseconds=int(done["duration_ms"]))
        found.append(event("COMPLETE", at, step_id, step.name, parent, outputs=written))
    if run.outcome == "completed":
        found.append(event("COMPLETE", run.finished_at, run.id, WORKFLOW_JOB, {}))
    else:
        found.append(event("FAIL", run.finished_at, run.id, WORKFLOW_JOB, error))
    return found


def lineage_jsonl(report: PlanRunReport) -> str:
    return "".join(json.dumps(e, sort_keys=True) + "\n" for e in lineage_events(report))


def _error(failure: str | None, rule: str | None, count: int | None) -> dict[str, Any]:
    if failure is None:
        return {}
    message = failure if rule is None else f"{failure}: the {rule} check found {count} rows"
    return {
        "errorMessage": _facet("ErrorMessageRunFacet", message=message, programmingLanguage="sql")
    }


def _facet(name: str, **fields: Any) -> dict[str, Any]:
    version = _FACET_VERSIONS[name]
    return {
        "_producer": PRODUCER,
        "_schemaURL": f"https://openlineage.io/spec/facets/{version}/{name}.json#/$defs/{name}",
        **fields,
    }
