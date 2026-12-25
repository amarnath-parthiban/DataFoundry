"""One detector per failure class, run on a failed WorkflowRun against healthy runs (ticket 210).

Numeric detectors use a robust z: (observed - median) / spread, the spread being 1.4826 times
the MAD and never below a hand-set minimum per unit, so a metric that never varied does not turn
a one-unit change into an infinite deviation. Binary detectors (a schema diff, an absent input,
a failed or unfinished Job) score 1.

A metric measured on a Job's output is attributed to that Job: the output is the evidence of
what the Job did. A dataset no Job writes (a source, such as a landing file) is a node of its
own and is checked for schema changes only.
"""

import math
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from pipeline_autopsy.ingestion.openlineage import broken_references
from pipeline_autopsy.reconstruction.workflow import (
    DatasetState,
    JobRun,
    NodeId,
    WorkflowRun,
)

FailureClass = Literal[
    "late_input", "row_count_drop", "schema_change", "broken_references", "null_shift", "job_error"
]
Unit = Literal["count", "rate", "seconds", "value"]
Direction = Literal["up", "down", "both"]
_MAD_TO_SIGMA = 1.4826
_MIN_SPREAD: dict[Unit, float] = {"count": 1.0, "rate": 0.01, "seconds": 300.0, "value": 0.01}


class InvestigationConfig(BaseModel):
    """Hand-set, never fitted (ticket 210); recorded with every Investigation."""

    model_config = ConfigDict(frozen=True)

    min_healthy_runs: int = Field(default=5, ge=1)
    threshold: float = Field(default=0.3, gt=0, le=1)  # a Suspect counts at this score
    discount: float = Field(default=0.2, ge=0, le=1)  # for a node explained upstream
    z_cap: float = Field(default=10.0, gt=0)  # score = min(|z| / z_cap, 1)
    # The least spread a robust z divides by, per unit. "value" is relative: that share of the
    # healthy median's size, and at least that much. A rate's spread is also never below its
    # sampling error over the rows measured, nor a count's below the square root of its median.
    min_spread: dict[Unit, float] = Field(default_factory=lambda: dict(_MIN_SPREAD))


class Observation(BaseModel):
    """One deviation of one metric, citing the ExecutionEvents it came from (ticket 205)."""

    model_config = ConfigDict(frozen=True)

    detector: FailureClass
    metric: str
    subject: NodeId  # the job run or dataset the metric is about
    observed: float | None = None
    healthy_mean: float | None = None
    healthy_median: float | None = None
    healthy_spread: float | None = None  # the MAD
    deviation: float | None = None  # the robust z; None for a binary detector
    score: float = Field(ge=0, le=1)
    detail: str | None = None
    event_ids: tuple[UUID, ...] = Field(min_length=1)
    observed_at: datetime  # the eventTime of the event that shows it
    # When the deviation began, if earlier: a late start deviates from the time the Job was
    # due, not from the time it started (ticket 211). None: when it was observed.
    began_at: datetime | None = None

    @property
    def onset(self) -> datetime:
        return self.began_at or self.observed_at


@dataclass(frozen=True)
class _Measure:
    detector: FailureClass
    metric: str
    subject: NodeId
    unit: Unit
    direction: Direction
    value: float
    event_ids: tuple[UUID, ...]
    at: datetime
    rows: float | None = None  # for a rate: how many rows it was measured over


_Key = tuple[NodeId, str, NodeId]  # (attributed node, metric, subject)


def source_datasets(run: WorkflowRun) -> dict[NodeId, list[DatasetState]]:
    """Datasets that some job run reads and none writes, with each reading of them."""
    written = {dataset.node for job in run.job_runs for dataset in job.outputs}
    found: dict[NodeId, list[DatasetState]] = {}
    for job in run.job_runs:
        for dataset in job.inputs:
            if dataset.node not in written:
                found.setdefault(dataset.node, []).append(dataset)
    return found


def detect(
    failing: WorkflowRun, healthy: Sequence[WorkflowRun], config: InvestigationConfig
) -> dict[NodeId, list[Observation]]:
    """Every node's observations with a score above 0, keyed by the node they are attributed to."""
    found: dict[NodeId, list[Observation]] = {}

    def add(node: NodeId, observation: Observation) -> None:
        found.setdefault(node, []).append(observation)

    baseline: dict[_Key, list[float]] = {}
    for run in healthy:
        for key, measure in _measures(run).items():
            baseline.setdefault(key, []).append(measure.value)
    for key, measure in _measures(failing).items():
        observation = _robust(measure, baseline.get(key, []), config)
        if observation is not None:
            add(key[0], observation)
    past = [_reference_claims(run) for run in healthy]
    for output, claims in _reference_claims(failing).items():
        checked = [run[output] for run in past if output in run]
        for claim, measure in claims.items():
            # A healthy check without this claim counts as 0. It may also have missed the
            # Relationship; the facet does not tell the two apart (ADR 0024).
            counts = [run[claim].value if claim in run else 0.0 for run in checked]
            observation = _robust(measure, counts, config)
            if observation is not None:
                add(output[0], observation)
    for node, observation in _schema_changes(failing, healthy):
        add(node, observation)
    for node, observation in _absent_inputs(failing, healthy):
        add(node, observation)
    for job in failing.job_runs:
        observation = _job_error(job)
        if observation is not None:
            add(job.node, observation)
    return found


def blind_detectors(
    failing: WorkflowRun, healthy: Sequence[WorkflowRun], config: InvestigationConfig
) -> tuple[FailureClass, ...]:
    """The failure classes whose detector had nothing to compare (ticket 212): no measure in the
    failing run with enough healthy values, or for schemas, no schema facet seen in both. A real
    pipeline without statistics facets leaves row counts, nulls and orphans unseen."""
    counts: dict[_Key, int] = {}
    for run in healthy:
        for key in _measures(run):
            counts[key] = counts.get(key, 0) + 1
    seen: set[FailureClass] = {
        measure.detector
        for key, measure in _measures(failing).items()
        if counts.get(key, 0) >= config.min_healthy_runs
    }
    past = [_reference_claims(run) for run in healthy]
    if any(
        sum(output in run for run in past) >= config.min_healthy_runs
        for output in _reference_claims(failing)
    ):
        seen.add("broken_references")
    if set(_schemas(failing)) & {key for run in healthy for key in _schemas(run)}:
        seen.add("schema_change")
    if failing.job_runs:
        seen.add("job_error")
    return tuple(c for c in get_args(FailureClass) if c not in seen)


def _robust(
    measure: _Measure, healthy: list[float], config: InvestigationConfig
) -> Observation | None:
    if len(healthy) < config.min_healthy_runs:
        return None  # no history for this metric: nothing to compare with
    median = statistics.median(healthy)
    mad = statistics.median(abs(value - median) for value in healthy)
    floor = config.min_spread[measure.unit]
    if measure.unit == "value":
        floor *= max(1.0, abs(median))
    if measure.unit == "rate" and measure.rows:
        share = min(max(median, 0.0), 1.0)
        floor = max(floor, math.sqrt(share * (1 - share) / measure.rows))
    if measure.unit == "count":
        floor = max(floor, math.sqrt(abs(median)))  # a count's Poisson sampling error
    z = (measure.value - median) / max(_MAD_TO_SIGMA * mad, floor)
    if (measure.direction == "up" and z <= 0) or (measure.direction == "down" and z >= 0):
        return None
    if measure.detector == "broken_references" and measure.value <= max(healthy):
        return None  # orphans and keys count only above the healthy maximum (ticket 210)
    score = min(abs(z) / config.z_cap, 1.0)
    if measure.metric == "fileCount" and measure.value < min(healthy):
        score = 1.0  # fewer files than any healthy run read: a partly absent input, as binary
    if score == 0:
        return None
    began_at = None
    if measure.unit == "seconds" and z > 0:  # late: it was already late at the usual time
        began_at = measure.at - timedelta(seconds=measure.value - median)
    return Observation(
        began_at=began_at,
        detector=measure.detector,
        metric=measure.metric,
        subject=measure.subject,
        observed=measure.value,
        healthy_mean=statistics.fmean(healthy),
        healthy_median=median,
        healthy_spread=mad,
        deviation=z,
        score=score,
        event_ids=measure.event_ids,
        observed_at=measure.at,
    )


def _measures(run: WorkflowRun) -> dict[_Key, _Measure]:
    measures: dict[_Key, _Measure] = {}

    def add(node: NodeId, measure: _Measure) -> None:
        measures[(node, measure.metric, measure.subject)] = measure

    for job in run.job_runs:
        if job.started_at is not None:
            add(
                job.node,
                _Measure(
                    "late_input",
                    "startOffsetSeconds",
                    job.node,
                    "seconds",
                    "up",
                    (job.started_at - run.started_at).total_seconds(),
                    job.event_ids[:1],
                    job.started_at,
                ),
            )
        for dataset in job.inputs:
            files = _number(_facet(dataset.io_facets, "inputStatistics").get("fileCount"))
            if files is not None:
                at = _first(run, dataset.event_ids)
                add(
                    job.node,
                    _Measure(
                        "late_input",
                        "fileCount",
                        dataset.node,
                        "count",
                        "down",
                        files,
                        dataset.event_ids,
                        at,
                    ),
                )
        for dataset in job.outputs:
            for measure in _output_measures(run, job, dataset):
                add(job.node, measure)
    return measures


def _output_measures(run: WorkflowRun, job: JobRun, dataset: DatasetState) -> Iterable[_Measure]:
    at = job.ended_at or _first(run, dataset.event_ids)
    ids = dataset.event_ids
    node = dataset.node
    rows = _number(_facet(dataset.io_facets, "outputStatistics").get("rowCount"))
    if rows is not None:
        yield _Measure("row_count_drop", "rowCount", node, "count", "down", rows, ids, at)
    quality = _facet(dataset.io_facets, "dataQualityMetrics")
    measured = _number(quality.get("rowCount"))
    columns = quality.get("columnMetrics")
    if not isinstance(columns, dict):
        return
    for column, metrics in sorted(columns.items()):
        if not isinstance(metrics, dict):
            continue
        nulls = _number(metrics.get("nullCount"))
        if nulls is not None and measured:
            rate = nulls / measured
            yield _Measure(
                "null_shift", f"nullRate {column}", node, "rate", "both", rate, ids, at, measured
            )
        distinct = _number(metrics.get("distinctCount"))
        if distinct is not None and measured:
            # Per row, so a healthy run's sample size is not read as a distribution shift.
            ratio = distinct / measured
            yield _Measure(
                "null_shift",
                f"distinctRatio {column}",
                node,
                "rate",
                "both",
                ratio,
                ids,
                at,
                measured,
            )
        # A key moved past every healthy maximum is the writing Job's broken reference; the
        # orphans only show where the key is joined, downstream.
        top = _number(metrics.get("max"))
        if top is not None:
            yield _Measure("broken_references", f"max {column}", node, "value", "up", top, ids, at)
        orphans = _number(metrics.get("orphanCount"))
        if orphans is not None:
            yield _Measure(
                "broken_references", f"orphanCount {column}", node, "count", "up", orphans, ids, at
            )


def _schemas(run: WorkflowRun) -> dict[tuple[NodeId, NodeId], tuple[DatasetState, datetime]]:
    """Each schema facet, keyed by (attributed node, dataset): a Job's outputs, and sources."""
    found: dict[tuple[NodeId, NodeId], tuple[DatasetState, datetime]] = {}
    for job in run.job_runs:
        for dataset in job.outputs:
            if "schema" in dataset.facets:
                at = job.ended_at or _first(run, dataset.event_ids)
                found[(job.node, dataset.node)] = (dataset, at)
    for node, readings in source_datasets(run).items():
        for dataset in readings:
            if "schema" in dataset.facets:
                found.setdefault((node, node), (dataset, _first(run, dataset.event_ids)))
    return found


def _reference_claims(run: WorkflowRun) -> dict[tuple[NodeId, NodeId], dict[str, _Measure]]:
    """What a check step found, for each Job and output it checked: Schema Archaeologist's
    broken-reference claims, each a count of values without a match (ticket 218). An output
    that was checked and has no claim is there, empty."""
    return {
        (job.node, dataset.node): {
            found.claim: _Measure(
                "broken_references",
                found.claim,
                dataset.node,
                "count",
                "up",
                found.missingCount,
                dataset.event_ids,
                job.ended_at or _first(run, dataset.event_ids),
            )
            for found in facet.findings
        }
        for job in run.job_runs
        for dataset in job.outputs
        if (facet := broken_references(dataset.io_facets)) is not None
    }


def _schema_changes(
    failing: WorkflowRun, healthy: Sequence[WorkflowRun]
) -> Iterable[tuple[NodeId, Observation]]:
    """An exact diff against the last healthy run that saw the same schema (ticket 210)."""
    last: dict[tuple[NodeId, NodeId], DatasetState] = {}
    for run in sorted(healthy, key=lambda run: run.started_at):
        for key, (dataset, _) in _schemas(run).items():
            last[key] = dataset
    for key, (dataset, at) in _schemas(failing).items():
        before = last.get(key)
        if before is None:
            continue
        diff = _diff(_fields(before), _fields(dataset))
        if diff:
            yield (
                key[0],
                Observation(
                    detector="schema_change",
                    metric="schema",
                    subject=key[1],
                    score=1.0,
                    detail=diff,
                    event_ids=dataset.event_ids,
                    observed_at=at,
                ),
            )


def _fields(dataset: DatasetState) -> dict[str, str]:
    fields = _facet(dataset.facets, "schema").get("fields")
    if not isinstance(fields, list):
        return {}
    return {
        str(field["name"]): str(field.get("type", ""))
        for field in fields
        if isinstance(field, dict) and "name" in field
    }


def _diff(before: dict[str, str], after: dict[str, str]) -> str:
    parts = []
    if dropped := sorted(before.keys() - after.keys()):
        parts.append("dropped " + ", ".join(dropped))
    if added := sorted(after.keys() - before.keys()):
        parts.append("added " + ", ".join(added))
    retyped = sorted(name for name in before.keys() & after.keys() if before[name] != after[name])
    if retyped:
        parts.append(
            "retyped " + ", ".join(f"{name} {before[name]} -> {after[name]}" for name in retyped)
        )
    return "; ".join(parts)


def _absent_inputs(
    failing: WorkflowRun, healthy: Sequence[WorkflowRun]
) -> Iterable[tuple[NodeId, Observation]]:
    """An input every healthy run of the Job read, missing from the failed run's job run."""
    for job in failing.job_runs:
        seen = [
            {dataset.node for dataset in other.inputs}
            for run in healthy
            for other in run.job_runs
            if other.name == job.name
        ]
        if not seen or job.started_at is None:
            continue
        for node in sorted(set.intersection(*seen) - {d.node for d in job.inputs}):
            yield (
                job.node,
                Observation(
                    detector="late_input",
                    metric="input",
                    subject=node,
                    score=1.0,
                    detail="input absent",
                    event_ids=job.event_ids[:1],
                    observed_at=job.started_at,
                ),
            )


def _job_error(job: JobRun) -> Observation | None:
    """A FAIL or ABORT event, or a job run with no terminal event at all. The errorMessage is
    never copied into Evidence: only whether there was one."""
    if job.state == "COMPLETE":
        return None
    if job.state == "unfinished":
        detail = "no terminal event"
        at = job.started_at
    else:
        has_message = "errorMessage" in job.run_facets
        detail = f"{job.state} event" + (" with errorMessage" if has_message else "")
        at = job.ended_at
    if at is None:
        return None
    return Observation(
        detector="job_error",
        metric="state",
        subject=job.node,
        score=1.0,
        detail=detail,
        event_ids=job.event_ids[-1:],
        observed_at=at,
    )


def _facet(facets: dict[str, Any], name: str) -> dict[str, Any]:
    facet = facets.get(name)
    return facet if isinstance(facet, dict) else {}


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _first(run: WorkflowRun, event_ids: tuple[UUID, ...]) -> datetime:
    return min(run.event_times[event_id] for event_id in event_ids)
