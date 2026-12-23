"""The `investigate` use case: rank a stored WorkflowRun's lineage nodes against the Workflow's
earlier healthy runs, and store the result as an immutable Investigation (tickets 205, 210)."""

import logging
import time
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pipeline_autopsy.anomaly_detection.detectors import InvestigationConfig, blind_detectors
from pipeline_autopsy.application import events
from pipeline_autopsy.application.ports import (
    Investigation,
    InvestigationRepository,
    WorkflowRunRepository,
)
from pipeline_autopsy.reconstruction.workflow import ReconstructionError, reconstruct
from pipeline_autopsy.root_cause.ranking import ALGORITHM_VERSION, InvestigationError, rank

logger = logging.getLogger(__name__)


def investigate(
    run_id: UUID,
    workflow_runs: WorkflowRunRepository,
    investigations: InvestigationRepository,
    *,
    trace_id: str,
    code_commit: str | None = None,
    config: InvestigationConfig | None = None,
) -> Investigation:
    """Investigate one stored WorkflowRun. The healthy runs are the Workflow's COMPLETE runs
    that started before it; with fewer than the config's minimum, it raises and stores nothing."""
    config = config or InvestigationConfig()
    stored = workflow_runs.get(run_id)
    if stored is None:
        raise LookupError(f"No WorkflowRun {run_id}.")
    log = {"workflow_run_id": str(run_id)}
    logger.info(
        "Investigating WorkflowRun %s",
        run_id,
        extra={"event": events.INVESTIGATION_STARTED, **log},
    )
    started = time.perf_counter()
    try:
        healthy = workflow_runs.history(stored.namespace, stored.started_at)
        failing = reconstruct(workflow_runs.events(run_id))
        baseline = [reconstruct(workflow_runs.events(run.id)) for run in healthy]
        suspects = rank(failing, baseline, config)
    except (InvestigationError, ReconstructionError) as error:
        logger.warning(
            "Investigation of WorkflowRun %s failed",
            run_id,
            extra={"event": events.INVESTIGATION_FAILED, "reason": type(error).__name__, **log},
        )
        raise
    investigation = Investigation(
        id=uuid4(),
        workflow_run_id=run_id,
        healthy_run_ids=tuple(run.id for run in healthy),
        created_at=datetime.now(UTC),
        trace_id=trace_id,
        algorithm_version=ALGORITHM_VERSION,
        code_commit=code_commit,
        config=config,
        suspects=suspects,
        blind=blind_detectors(failing, baseline, config),
    )
    investigations.add(investigation)
    logger.info(
        "Investigation %s of WorkflowRun %s",
        investigation.id,
        run_id,
        extra={
            "event": events.INVESTIGATION_COMPLETED,
            "investigation_id": str(investigation.id),
            "healthy_runs": len(healthy),
            "suspects": len(investigation.counted()),
            "duration_ms": round((time.perf_counter() - started) * 1000),
            **log,
        },
    )
    return investigation
