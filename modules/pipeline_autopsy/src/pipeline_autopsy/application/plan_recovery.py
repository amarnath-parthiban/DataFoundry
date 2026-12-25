"""The `plan_recovery` use case: read recovery steps from a stored Investigation and store them
as an immutable RecoveryPlan (ticket 214). It is advice that nobody has checked, and nothing
carries it out. The Investigation never changes."""

import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pipeline_autopsy.application import events
from pipeline_autopsy.application.ports import (
    InvestigationRepository,
    RecoveryPlan,
    RecoveryPlanRepository,
    WorkflowRunRepository,
)
from pipeline_autopsy.reconstruction.workflow import reconstruct
from pipeline_autopsy.root_cause.recovery import RULES_VERSION, recovery_steps

logger = logging.getLogger(__name__)


def plan_recovery(
    investigation_id: UUID,
    workflow_runs: WorkflowRunRepository,
    investigations: InvestigationRepository,
    recovery_plans: RecoveryPlanRepository,
    *,
    trace_id: str,
) -> RecoveryPlan:
    """Plan for the Investigation's top Suspect at or above the threshold."""
    investigation = investigations.get(investigation_id)
    if investigation is None:
        raise LookupError(f"No Investigation {investigation_id}.")
    failed = reconstruct(workflow_runs.events(investigation.workflow_run_id))
    edges = list(failed.edges)
    # A Job that failed names no output, and the Jobs after it never start: only the last
    # healthy run (they are kept earliest first) still shows what is downstream.
    for healthy in investigation.healthy_run_ids[-1:]:
        edges.extend(reconstruct(workflow_runs.events(healthy)).edges)
    top = next(iter(investigation.counted()), None)
    node, failure_class = (None, None) if top is None else (top.node, top.failure_class)
    steps, no_plan_reason = recovery_steps(
        node, failure_class, edges, {job.node for job in failed.job_runs}
    )
    plan = RecoveryPlan(
        id=uuid4(),
        investigation_id=investigation_id,
        created_at=datetime.now(UTC),
        trace_id=trace_id,
        rules_version=RULES_VERSION,
        node=node,
        failure_class=failure_class,
        steps=steps,
        no_plan_reason=no_plan_reason,
    )
    recovery_plans.add(plan)
    # The Jobs' names are a producer's text and stay out of the log.
    logger.info(
        "RecoveryPlan %s of Investigation %s",
        plan.id,
        investigation_id,
        extra={
            "event": events.RECOVERY_PLAN_RECORDED,
            "recovery_plan_id": str(plan.id),
            "investigation_id": str(investigation_id),
            "steps": len(steps),
            "rules_version": RULES_VERSION,
        },
    )
    return plan
