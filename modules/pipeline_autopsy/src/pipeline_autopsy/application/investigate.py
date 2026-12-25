"""The `investigate` use case: rank a stored WorkflowRun's lineage nodes against the Workflow's
earlier healthy runs, and store the result as an immutable Investigation (tickets 205, 210)."""

import logging
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pipeline_autopsy.anomaly_detection.detectors import InvestigationConfig, blind_detectors
from pipeline_autopsy.application import events
from pipeline_autopsy.application.ports import (
    BaselinePolicy,
    ExcludedRun,
    Investigation,
    InvestigationRepository,
    StoredWorkflowRun,
    SuspectVerdictRepository,
    WorkflowRunRepository,
)
from pipeline_autopsy.application.verdict import latest
from pipeline_autopsy.reconstruction.workflow import ReconstructionError, reconstruct
from pipeline_autopsy.root_cause.ranking import ALGORITHM_VERSION, InvestigationError, rank

logger = logging.getLogger(__name__)

BASELINE_WINDOW = 30  # hand-set: recent behaviour, not everything the Workflow ever did


def select_baseline(
    completed: Sequence[StoredWorkflowRun], accepted: Mapping[UUID, UUID], *, minimum: int
) -> tuple[tuple[StoredWorkflowRun, ...], BaselinePolicy]:
    """The latest BASELINE_WINDOW of `completed` (earliest first), without the runs `accepted`
    names, each with the Investigation in which a person accepted a Suspect."""
    healthy: list[StoredWorkflowRun] = []
    excluded: list[ExcludedRun] = []
    for run in reversed(completed):
        if len(healthy) == BASELINE_WINDOW:
            break
        if run.id in accepted:
            excluded.append(
                ExcludedRun(
                    workflow_run_id=run.id,
                    reason="accepted_suspect",
                    investigation_id=accepted[run.id],
                )
            )
        else:
            healthy.append(run)
    policy = BaselinePolicy(
        window=BASELINE_WINDOW,
        minimum=minimum,
        excluded=tuple(reversed(excluded)),
        older=len(completed) - len(healthy) - len(excluded),
    )
    return tuple(reversed(healthy)), policy


def _accepted(
    runs: Sequence[StoredWorkflowRun],
    investigations: InvestigationRepository,
    verdicts: SuspectVerdictRepository,
) -> dict[UUID, UUID]:
    """Each run with an accepted Suspect, and the latest Investigation that has one."""
    found = investigations.for_workflow_runs([run.id for run in runs])
    return {
        investigation.workflow_run_id: investigation.id
        for investigation in sorted(found, key=lambda i: (i.created_at, i.id))
        if any(
            verdict.decision == "accept"
            for verdict in latest(verdicts.for_investigation(investigation.id)).values()
        )
    }


def investigate(
    run_id: UUID,
    workflow_runs: WorkflowRunRepository,
    investigations: InvestigationRepository,
    verdicts: SuspectVerdictRepository,
    *,
    trace_id: str,
    code_commit: str | None = None,
    config: InvestigationConfig | None = None,
) -> Investigation:
    """Investigate one stored WorkflowRun. The healthy runs are the Workflow's latest
    COMPLETE runs that started before it, as `select_baseline` picks them; with fewer than the
    config's minimum, it raises and stores nothing."""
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
        completed = workflow_runs.history(stored.namespace, stored.job_name, stored.started_at)
        healthy, policy = select_baseline(
            completed,
            _accepted(completed, investigations, verdicts),
            minimum=config.min_healthy_runs,
        )
        if policy.excluded and len(healthy) < policy.minimum:
            raise InvestigationError(
                f"An Investigation needs at least {policy.minimum} healthy runs of the Workflow"
                f" before this one; found {len(healthy)}, after leaving out"
                f" {len(policy.excluded)} with an accepted Suspect."
            )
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
        baseline=policy,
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
            "excluded_runs": len(policy.excluded),
            "suspects": len(investigation.counted()),
            "duration_ms": round((time.perf_counter() - started) * 1000),
            **log,
        },
    )
    return investigation
