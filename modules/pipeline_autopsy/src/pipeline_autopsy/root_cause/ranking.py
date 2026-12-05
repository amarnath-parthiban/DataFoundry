"""Rank every node of a failed WorkflowRun as a Suspect (tickets 205, 210, 211).

A node's raw score is its strongest observation's. A node is explained, and keeps its score times
the discount, when an anomalous node upstream of it along LineageEdges started deviating earlier;
at a fan-in each anomalous branch keeps its own root. A deviation starts at its onset: a late
start, from the time the Job was due, even if its START event comes after a symptom downstream.
Ties go to the earlier first deviation, then to the more upstream node. Nothing here is fitted:
the config and algorithm version are recorded with the Investigation.
"""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from pipeline_autopsy.anomaly_detection.detectors import (
    FailureClass,
    InvestigationConfig,
    Observation,
    detect,
    source_datasets,
)
from pipeline_autopsy.reconstruction.workflow import NodeId, WorkflowRun

ALGORITHM_VERSION = "2"  # 2: a deviation begins at its onset, not when observed (ticket 211)


class InvestigationError(ValueError):
    pass


class UpstreamState(BaseModel):
    """A job run that wrote one of the node's inputs: its state and when it ended."""

    model_config = ConfigDict(frozen=True)

    node: NodeId
    state: str
    ended_at: datetime | None


class Evidence(BaseModel):
    """What a Suspect's rank rests on. `event_ids` are the node's own ExecutionEvents; every
    observation cites events too, so Evidence never stands without one (ticket 205)."""

    model_config = ConfigDict(frozen=True)

    event_ids: tuple[UUID, ...] = Field(min_length=1)
    observations: tuple[Observation, ...]  # strongest first
    started_at: datetime | None  # the job run's START; None for a source dataset
    upstream: tuple[UpstreamState, ...]
    explained_by: tuple[NodeId, ...]  # anomalous upstream nodes that deviated earlier


class Suspect(BaseModel):
    """A job run or source dataset ranked as a possible root cause. The score ranks; it is not
    a probability (ticket 203)."""

    model_config = ConfigDict(frozen=True)

    rank: int = Field(ge=1)
    node: NodeId
    failure_class: FailureClass | None  # of its strongest observation; None without any
    score: float = Field(ge=0, le=1)
    raw_score: float = Field(ge=0, le=1)  # before the discount
    first_seen: datetime | None  # the earliest onset of its anomalous observations
    evidence: Evidence


def rank(
    failing: WorkflowRun, healthy: Sequence[WorkflowRun], config: InvestigationConfig
) -> tuple[Suspect, ...]:
    """Every job run and source dataset of `failing`, best Suspect first."""
    if len(healthy) < config.min_healthy_runs:
        raise InvestigationError(
            f"An Investigation needs at least {config.min_healthy_runs} healthy runs of the"
            f" Workflow before this one; found {len(healthy)}."
        )
    observations = detect(failing, healthy, config)
    sources = source_datasets(failing)
    jobs = {job.node: job for job in failing.job_runs}
    writers = {dataset.node: job for job in failing.job_runs for dataset in job.outputs}
    order = {node: index for index, node in enumerate(failing.order())}
    nodes = sorted([*jobs, *sources], key=order.__getitem__)

    def strongest(node: NodeId) -> list[Observation]:
        return sorted(observations.get(node, []), key=lambda o: (-o.score, o.onset))

    raw = {node: max((o.score for o in observations.get(node, [])), default=0.0) for node in nodes}
    seen = {
        node: min(
            (o.onset for o in observations.get(node, []) if o.score >= config.threshold),
            default=None,
        )
        for node in nodes
    }
    suspects = []
    for node in nodes:
        mine = strongest(node)
        since = seen[node] or min((o.onset for o in mine), default=None)
        explained_by = tuple(
            other
            for other in sorted(failing.ancestors(node) & set(nodes), key=order.__getitem__)
            if (first := seen[other]) is not None and since is not None and first < since
        )
        job = jobs.get(node)
        upstream = (
            ()
            if job is None
            else tuple(
                UpstreamState(
                    node=writers[d.node].node,
                    state=writers[d.node].state,
                    ended_at=writers[d.node].ended_at,
                )
                for d in job.inputs
                if d.node in writers
            )
        )
        event_ids = (
            job.event_ids
            if job is not None
            else tuple(dict.fromkeys(i for d in sources[node] for i in d.event_ids))
        )
        suspects.append(
            Suspect(
                rank=1,  # set below
                node=node,
                failure_class=mine[0].detector if mine else None,
                score=raw[node] * (config.discount if explained_by else 1.0),
                raw_score=raw[node],
                first_seen=seen[node],
                evidence=Evidence(
                    event_ids=event_ids,
                    observations=tuple(mine),
                    started_at=None if job is None else job.started_at,
                    upstream=upstream,
                    explained_by=explained_by,
                ),
            )
        )
    latest = datetime.max.replace(tzinfo=failing.started_at.tzinfo)
    suspects.sort(key=lambda s: (-s.score, s.first_seen or latest, order[s.node]))
    return tuple(
        suspect.model_copy(update={"rank": index}) for index, suspect in enumerate(suspects, 1)
    )


def above(suspects: Sequence[Suspect], config: InvestigationConfig) -> list[Suspect]:
    """The Suspects that count: a score of at least the threshold (ticket 210)."""
    return [suspect for suspect in suspects if suspect.score >= config.threshold]
