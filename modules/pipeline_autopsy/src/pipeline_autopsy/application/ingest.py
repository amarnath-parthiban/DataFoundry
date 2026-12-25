"""The `ingest` use case: one OpenLineage JSONL file becomes one stored WorkflowRun (ticket 204)."""

import logging
from datetime import UTC, datetime
from uuid import uuid4

from pipeline_autopsy.application import events
from pipeline_autopsy.application.ports import StoredWorkflowRun, WorkflowRunRepository
from pipeline_autopsy.ingestion.source import EventSource
from pipeline_autopsy.reconstruction.workflow import reconstruct

logger = logging.getLogger(__name__)


class IngestError(ValueError):
    pass


def ingest(
    source: EventSource, workflow_runs: WorkflowRunRepository, *, trace_id: str
) -> StoredWorkflowRun:
    """Store the source's WorkflowRun, or raise and store nothing: an invalid event, events of
    more than one WorkflowRun, or a WorkflowRun stored before."""
    batch = source.read()
    if not batch.events:
        raise IngestError("The file holds no events.")
    workflow_run = reconstruct(batch.events)
    stored = workflow_runs.find(workflow_run.namespace, workflow_run.run_id)
    if stored is not None:
        raise IngestError(
            f"WorkflowRun {workflow_run.run_id} is already stored as {stored.id}; "
            "ExecutionEvents are never stored twice."
        )
    run = StoredWorkflowRun(
        id=uuid4(),
        namespace=workflow_run.namespace,
        job_name=workflow_run.job_name,
        openlineage_run_id=workflow_run.run_id,
        state=workflow_run.state,
        started_at=batch.events[0].eventTime,
        sha256=batch.sha256,
        duplicates=batch.duplicates,
        event_count=len(batch.events),
        ingested_at=datetime.now(UTC),
        trace_id=trace_id,
    )
    workflow_runs.add(run, batch.events, batch.raw)
    logger.info(
        "Ingested WorkflowRun %s",
        run.id,
        extra={
            "event": events.INGEST_COMPLETED,
            "workflow_run_id": str(run.id),
            "events": run.event_count,
            "duplicates": run.duplicates,
            "job_runs": len(workflow_run.job_runs),
        },
    )
    return run
