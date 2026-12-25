"""A WorkflowRun rebuilt from its ExecutionEvents: job runs and LineageEdges (ticket 204).

Nothing here is stored; it is recomputed from the raw events (ticket 209).
"""

from dataclasses import dataclass, replace
from datetime import datetime
from graphlib import CycleError, TopologicalSorter
from itertools import pairwise
from typing import Any
from uuid import UUID

from pipeline_autopsy.ingestion.openlineage import TERMINAL, EventType, Facets, RunEvent

# A lineage node is a job run or a Lineage dataset, named by these strings.
NodeId = str


def job_node(name: str) -> NodeId:
    return f"job:{name}"


def dataset_node(namespace: str, name: str) -> NodeId:
    return f"dataset:{namespace}/{name}"


class ReconstructionError(ValueError):
    """The events do not make exactly one WorkflowRun."""


@dataclass(frozen=True)
class DatasetState:
    """A Lineage dataset as one job run saw it: its facets merged across that run's events."""

    namespace: str
    name: str
    facets: Facets
    io_facets: Facets
    event_ids: tuple[UUID, ...]

    @property
    def node(self) -> NodeId:
        return dataset_node(self.namespace, self.name)


@dataclass(frozen=True)
class JobRun:
    run_id: UUID
    name: str
    state: str  # COMPLETE, FAIL, ABORT, or "unfinished" when no terminal event arrived
    started_at: datetime | None
    ended_at: datetime | None
    run_facets: Facets
    inputs: tuple[DatasetState, ...]
    outputs: tuple[DatasetState, ...]
    event_ids: tuple[UUID, ...]
    failed_attempts: int = 0  # before this one, which the scheduler retried

    @property
    def node(self) -> NodeId:
        return job_node(self.name)


@dataclass(frozen=True)
class LineageEdge:
    upstream: NodeId
    downstream: NodeId


@dataclass(frozen=True)
class WorkflowRun:
    namespace: str  # with `job_name`, the Workflow
    job_name: str
    run_id: UUID
    state: str
    started_at: datetime  # its earliest eventTime
    job_runs: tuple[JobRun, ...]
    edges: tuple[LineageEdge, ...]
    event_times: dict[UUID, datetime]  # every ExecutionEvent's eventTime, by id

    def ancestors(self, node: NodeId) -> set[NodeId]:
        """Every node upstream of `node` along LineageEdges."""
        upstream: dict[NodeId, set[NodeId]] = {}
        for edge in self.edges:
            upstream.setdefault(edge.downstream, set()).add(edge.upstream)
        found: set[NodeId] = set()
        stack = [node]
        while stack:
            for parent in upstream.get(stack.pop(), set()) - found:
                found.add(parent)
                stack.append(parent)
        return found

    def order(self) -> tuple[NodeId, ...]:
        """Every node, upstream first; the same order in every process."""
        graph: dict[NodeId, set[NodeId]] = {}
        for run in self.job_runs:
            graph.setdefault(run.node, set())
        for edge in self.edges:
            graph.setdefault(edge.downstream, set()).add(edge.upstream)
        # A set of strings iterates differently under each process's hash seed.
        fixed = {node: sorted(parents) for node, parents in graph.items()}
        return tuple(TopologicalSorter(fixed).static_order())


def reconstruct(events: tuple[RunEvent, ...]) -> WorkflowRun:
    """Events in `eventTime` order, as `EventSource.read` gives them."""
    parents = {event.parent_run_id for event in events} - {None}
    if not parents:  # only the WorkflowRun's own events: it ended before any Job started
        parents = {event.run.runId for event in events}
    if len(parents) != 1:
        raise ReconstructionError(
            f"Expected events of one WorkflowRun, found {len(parents)} parent runs."
        )
    (parent,) = parents
    assert parent is not None
    by_run: dict[UUID, list[RunEvent]] = {}
    for event in events:
        if event.parent_run_id is None and event.run.runId != parent:
            raise ReconstructionError(f"Run {event.run.runId} has no parent facet.")
        by_run.setdefault(event.run.runId, []).append(event)
    own = by_run.pop(parent, [])
    namespaces = {event.job.namespace for event in events}
    if len(namespaces) != 1:
        raise ReconstructionError(f"Expected one Workflow namespace, found {len(namespaces)}.")
    job_runs = _last_attempts(
        [_job_run(run_id, run_events) for run_id, run_events in by_run.items()]
    )
    edges = sorted(
        {LineageEdge(dataset.node, run.node) for run in job_runs for dataset in run.inputs}
        | {LineageEdge(run.node, dataset.node) for run in job_runs for dataset in run.outputs},
        key=lambda edge: (edge.upstream, edge.downstream),
    )
    run = WorkflowRun(
        namespace=namespaces.pop(),
        job_name=events[0].workflow_job,
        run_id=parent,
        state=_state(own),
        started_at=min(event.eventTime for event in events),
        job_runs=job_runs,
        edges=tuple(edges),
        event_times={event.event_id: event.eventTime for event in events},
    )
    try:
        run.order()
    except CycleError:
        raise ReconstructionError(
            "The lineage has a cycle: a Job reads a dataset that it, or a Job after it, writes."
        ) from None
    return run


def _last_attempts(job_runs: list[JobRun]) -> tuple[JobRun, ...]:
    """Each Job's last attempt, in the order the Jobs first ran. Earlier runs of a Job are its
    retries' failed attempts when each failed before the next started; anything else, such as
    mapped tasks that share a name, is more than one run of the Job and is refused."""
    attempts: dict[str, list[JobRun]] = {}
    for run in job_runs:
        attempts.setdefault(run.name, []).append(run)
    last = []
    for runs in attempts.values():
        for run, following in pairwise(runs):
            if (
                run.state not in ("FAIL", "ABORT")
                or run.ended_at is None
                or following.started_at is None
                or following.started_at < run.ended_at
            ):
                raise ReconstructionError("A Job ran more than once in one WorkflowRun.")
        last.append(replace(runs[-1], failed_attempts=len(runs) - 1))
    return tuple(last)


def _state(events: list[RunEvent]) -> str:
    terminal = [event.eventType for event in events if event.eventType in TERMINAL]
    return str(terminal[-1]) if terminal else "unfinished"


def _job_run(run_id: UUID, events: list[RunEvent]) -> JobRun:
    names = {event.job.name for event in events}
    if len(names) != 1:
        raise ReconstructionError(f"Run {run_id} names {len(names)} Jobs.")
    starts = [event.eventTime for event in events if event.eventType == EventType.START]
    ends = [event.eventTime for event in events if event.eventType in TERMINAL]
    run_facets: Facets = {}
    for event in events:  # the later eventTime wins on a clash (ticket 204)
        run_facets.update(event.run.facets)
    return JobRun(
        run_id=run_id,
        name=names.pop(),
        state=_state(events),
        started_at=min(starts) if starts else None,
        ended_at=max(ends) if ends else None,
        run_facets=run_facets,
        inputs=_datasets(events, "inputs", "inputFacets"),
        outputs=_datasets(events, "outputs", "outputFacets"),
        event_ids=tuple(event.event_id for event in events),
    )


def _datasets(events: list[RunEvent], side: str, io_field: str) -> tuple[DatasetState, ...]:
    merged: dict[tuple[str, str], tuple[Facets, Facets, list[UUID]]] = {}
    for event in events:
        for dataset in getattr(event, side):
            facets, io_facets, ids = merged.setdefault(
                (dataset.namespace, dataset.name), ({}, {}, [])
            )
            facets.update(dataset.facets)
            io: dict[str, Any] = getattr(dataset, io_field)
            io_facets.update(io)
            ids.append(event.event_id)
    return tuple(
        DatasetState(namespace, name, facets, io_facets, tuple(ids))
        for (namespace, name), (facets, io_facets, ids) in sorted(merged.items())
    )
