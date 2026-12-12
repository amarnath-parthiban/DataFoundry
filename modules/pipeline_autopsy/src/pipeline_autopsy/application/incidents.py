"""The `incidents` use case: group a Workflow's investigated failures into Incidents, computed
on demand from stored Investigations and never stored (ticket 215)."""

from uuid import UUID

from pipeline_autopsy.application.ports import (
    Investigation,
    InvestigationRepository,
    WorkflowRunRepository,
)
from pipeline_autopsy.root_cause.incidents import (
    WINDOW_RUNS,
    Failure,
    Incident,
    IncidentMember,
    group,
)


def incidents(
    namespace: str,
    workflow_runs: WorkflowRunRepository,
    investigations: InvestigationRepository,
    *,
    window_runs: int = WINDOW_RUNS,
) -> tuple[Incident, ...]:
    """The Workflow's Incidents, earliest first. A run's latest Investigation speaks for it;
    a run whose Investigation found no anomaly is in none."""
    runs = workflow_runs.runs(namespace)
    if not runs:
        raise LookupError("No WorkflowRun in that Workflow.")  # the name stays out of the log
    position = {run.id: index for index, run in enumerate(runs)}
    latest: dict[UUID, Investigation] = {}
    for found in investigations.for_workflow_runs(tuple(position)):
        kept = latest.get(found.workflow_run_id)
        if kept is None or (found.created_at, str(found.id)) > (kept.created_at, str(kept.id)):
            latest[found.workflow_run_id] = found
    failures: list[Failure] = []
    for run_id, found in latest.items():
        counted = found.counted()
        if not counted or counted[0].failure_class is None:
            continue
        run = runs[position[found.workflow_run_id]]
        member = IncidentMember(
            investigation_id=found.id,
            workflow_run_id=run_id,
            started_at=run.started_at,
            position=position[found.workflow_run_id],
        )
        failures.append((member, counted[0].node, counted[0].failure_class))
    return group(namespace, failures, window_runs=window_runs)
