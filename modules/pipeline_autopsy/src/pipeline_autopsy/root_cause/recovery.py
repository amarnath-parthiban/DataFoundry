"""Recovery steps read from an Investigation's top Suspect (ticket 214, option A).

The steps are advice from one hand-written table: nobody has checked them, and nothing here or
elsewhere in DataFoundry carries them out (rule 9). No model is asked (rule 11).
"""

from collections.abc import Collection, Iterable
from graphlib import CycleError, TopologicalSorter

from pydantic import BaseModel, ConfigDict

from pipeline_autopsy.anomaly_detection.detectors import FailureClass
from pipeline_autopsy.reconstruction.workflow import LineageEdge, NodeId, job_node

RULES_VERSION = "1"  # recorded with every RecoveryPlan; raise it when the texts or rules change

# Shown wherever a plan is shown.
UNCHECKED = (
    "Nobody has checked this plan. It is advice from fixed rules, and DataFoundry runs none of"
    " it. Before you rerun a Job, check that a second run does not duplicate its output."
)

# What to do at the Suspect. A fix is named in general words only (ticket 214, question 3).
_AT_THE_SUSPECT: dict[FailureClass, str] = {
    "late_input": "Wait until every input of this Job has arrived in full, then rerun it.",
    "row_count_drop": "Find where this Job loses rows and fix it, then rerun it.",
    "schema_change": "Fix the mapping in this Job to fit the changed schema, then rerun it.",
    "broken_references": "Fix the keys this Job writes so that they match again, then rerun it.",
    "null_shift": "Find why the values this Job writes changed and fix it, then rerun it.",
    "job_error": "Fix the error that stopped this Job, then rerun it.",
}
_RERUN = "Rerun this Job after the steps above it."
_RUN = "Run this Job after the steps above it: it has no job run in the failed WorkflowRun."


class RecoveryStep(BaseModel):
    """What to do at one Job. A plan has at most one step for each Job."""

    model_config = ConfigDict(frozen=True)

    job: NodeId
    action: str


def recovery_steps(
    node: NodeId | None,
    failure_class: FailureClass | None,
    edges: Iterable[LineageEdge],
    ran: Collection[NodeId],
) -> tuple[tuple[RecoveryStep, ...], str | None]:
    """The steps for the top Suspect at `node`, every Job after the Jobs it depends on; or no
    steps and the reason there is no plan. `ran` holds the Jobs with a job run in the failed
    WorkflowRun. A Suspect that is a source dataset is recovered at each Job that reads it."""
    if node is None:
        return (), "The Investigation found no anomaly."
    if failure_class is None:
        return (), "The top Suspect has no failure class."
    sorter: TopologicalSorter[NodeId] = TopologicalSorter({node: ()})
    downstream: dict[NodeId, list[NodeId]] = {}
    # Sorted, so that the order of the steps never depends on the order of the edges.
    for edge in sorted(set(edges), key=lambda edge: (edge.upstream, edge.downstream)):
        sorter.add(edge.downstream, edge.upstream)
        downstream.setdefault(edge.upstream, []).append(edge.downstream)
    try:
        order = tuple(sorter.static_order())
    except CycleError:
        return (), "The lineage has a cycle, so there is no order to rerun its Jobs in."
    fix = {node} if _is_job(node) else set(downstream.get(node, []))
    affected = set(fix)
    stack = list(fix)
    while stack:
        for after in downstream.get(stack.pop(), []):
            if after not in affected:
                affected.add(after)
                stack.append(after)
    return tuple(
        RecoveryStep(
            job=job,
            action=_AT_THE_SUSPECT[failure_class] if job in fix else _RERUN if job in ran else _RUN,
        )
        for job in order
        if job in affected and _is_job(job)
    ), None


def _is_job(node: NodeId) -> bool:
    return node.startswith(job_node(""))
