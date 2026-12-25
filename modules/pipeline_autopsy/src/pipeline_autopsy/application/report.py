"""An Investigation's report: what `investigation.json` and the offline page are drawn from
(ticket 209). It holds ids, states, scores, statistics and column names, never a row value or an
`errorMessage`."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from pipeline_autopsy.application.ports import (
    Investigation,
    InvestigationRepository,
    RecoveryPlan,
    RecoveryPlanRepository,
    StoredWorkflowRun,
    SuspectVerdict,
    SuspectVerdictRepository,
    WorkflowRunRepository,
)
from pipeline_autopsy.application.verdict import latest
from pipeline_autopsy.reconstruction.workflow import NodeId, reconstruct
from pipeline_autopsy.root_cause.ranking import Suspect


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class ReportNode(_Frozen):
    id: NodeId
    kind: Literal["job", "dataset"]
    state: str | None  # a job run's terminal event type, or "unfinished"; None for a dataset
    suspect: Suspect | None  # None for a dataset no Job reads from outside the run


class InvestigationReport(_Frozen):
    schema_version: Literal[1] = 1
    investigation: Investigation
    workflow_run: StoredWorkflowRun
    nodes: tuple[ReportNode, ...]  # upstream first
    edges: tuple[tuple[NodeId, NodeId], ...]  # (upstream, downstream) LineageEdges
    # The latest Verdict on each Suspect of this Investigation (ticket 217).
    verdicts: tuple[SuspectVerdict, ...] = ()
    # History, not a decision here: the latest Verdict of each other Investigation of the
    # Workflow on a counted Suspect's node and failure class, oldest first.
    history: tuple[SuspectVerdict, ...] = ()
    # The latest RecoveryPlan of this Investigation: advice nobody has checked (ticket 214).
    recovery_plan: RecoveryPlan | None = None

    def counted(self) -> tuple[Suspect, ...]:
        return self.investigation.counted()


def build_report(
    investigation_id: UUID,
    workflow_runs: WorkflowRunRepository,
    investigations: InvestigationRepository,
    verdicts: SuspectVerdictRepository,
    recovery_plans: RecoveryPlanRepository,
) -> InvestigationReport:
    """The stored Investigation, with its WorkflowRun's lineage rebuilt from the events."""
    investigation = investigations.get(investigation_id)
    if investigation is None:
        raise LookupError(f"No Investigation {investigation_id}.")
    stored = workflow_runs.get(investigation.workflow_run_id)
    if stored is None:
        raise LookupError(f"No WorkflowRun {investigation.workflow_run_id}.")
    run = reconstruct(workflow_runs.events(stored.id))
    states = {job.node: job.state for job in run.job_runs}
    suspects = {suspect.node: suspect for suspect in investigation.suspects}
    plans = recovery_plans.for_investigation(investigation_id)

    def same_workflow(verdict: SuspectVerdict) -> bool:
        judged = investigations.get(verdict.investigation_id)
        judged_run = None if judged is None else workflow_runs.get(judged.workflow_run_id)
        return judged_run is not None and judged_run.job_name == stored.job_name

    history: list[SuspectVerdict] = []
    for suspect in investigation.counted():
        earlier: dict[UUID, SuspectVerdict] = {}
        for verdict in verdicts.for_subject(stored.namespace, suspect.node, suspect.failure_class):
            if verdict.investigation_id != investigation_id:
                earlier[verdict.investigation_id] = verdict
        history.extend(filter(same_workflow, earlier.values()))
    return InvestigationReport(
        investigation=investigation,
        workflow_run=stored,
        nodes=tuple(
            ReportNode(
                id=node,
                kind="job" if node in states else "dataset",
                state=states.get(node),
                suspect=suspects.get(node),
            )
            for node in run.order()
        ),
        edges=tuple((edge.upstream, edge.downstream) for edge in run.edges),
        verdicts=tuple(latest(verdicts.for_investigation(investigation_id)).values()),
        history=tuple(sorted(history, key=lambda verdict: verdict.decided_at)),
        recovery_plan=plans[-1] if plans else None,
    )
