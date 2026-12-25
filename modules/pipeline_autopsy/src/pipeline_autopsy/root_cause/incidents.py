"""Incidents: a Workflow's failures grouped by their top Suspect (ticket 215, option A).

An Incident is computed on demand from stored Investigations and never stored: it has no
lifecycle, and nothing it groups changes (rule 10)."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from pipeline_autopsy.anomaly_detection.detectors import FailureClass
from pipeline_autopsy.reconstruction.workflow import NodeId

WINDOW_RUNS = 3


class IncidentMember(BaseModel):
    """One failed WorkflowRun in an Incident, through its Investigation."""

    model_config = ConfigDict(frozen=True)

    investigation_id: UUID
    workflow_run_id: UUID
    started_at: datetime
    position: int = Field(ge=0)  # the run's place among the Workflow's runs, earliest 0


class Incident(BaseModel):
    model_config = ConfigDict(frozen=True)

    namespace: str  # with `job_name`, the Workflow
    job_name: str
    node: NodeId
    failure_class: FailureClass
    window_runs: int  # shown with the result, as the Investigation shows its config
    members: tuple[IncidentMember, ...]  # earliest first


Failure = tuple[IncidentMember, NodeId, FailureClass]  # a member and its top Suspect


def group(
    namespace: str,
    job_name: str,
    failures: Sequence[Failure],
    *,
    window_runs: int = WINDOW_RUNS,
) -> tuple[Incident, ...]:
    """Option A: failures whose top Suspect has the same node and failure class join one
    Incident when each lies within `window_runs` consecutive runs of the previous one. Option B
    (connected failed assets) is a later change of this function only."""
    if window_runs < 1:
        raise ValueError(f"The window is {window_runs} runs; it needs at least 1.")
    streaks: dict[tuple[NodeId, FailureClass], list[list[IncidentMember]]] = {}
    for member, node, failure_class in sorted(failures, key=lambda failure: failure[0].position):
        runs = streaks.setdefault((node, failure_class), [])
        if runs and member.position - runs[-1][-1].position < window_runs:
            runs[-1].append(member)
        else:
            runs.append([member])
    incidents = [
        Incident(
            namespace=namespace,
            job_name=job_name,
            node=node,
            failure_class=failure_class,
            window_runs=window_runs,
            members=tuple(members),
        )
        for (node, failure_class), runs in streaks.items()
        for members in runs
    ]
    return tuple(sorted(incidents, key=lambda incident: incident.members[0].position))
