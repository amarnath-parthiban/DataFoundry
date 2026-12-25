"""The evaluation suite (ticket 206): every Failure scenario at each magnitude and seed, healthy
controls, three baselines, and a versioned pass bar.

A miss is reported, never tuned away. The holdout (5 unseen seeds, 2 unseen magnitudes) is
scored once per release with `--holdout`; the thresholds are never adjusted on it (ticket 210).
"""

import random
import statistics
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from pipeline_autopsy.anomaly_detection.detectors import (
    FailureClass,
    InvestigationConfig,
    source_datasets,
)
from pipeline_autopsy.evaluation.simulator import (
    HEALTHY_RUNS,
    WORKFLOW_JOB,
    Chinook,
    Injection,
    ScenarioManifest,
    run_pipeline,
)
from pipeline_autopsy.reconstruction.workflow import NodeId, WorkflowRun, reconstruct
from pipeline_autopsy.root_cause.ranking import ALGORITHM_VERSION, Suspect, above, rank
from report_kit import environment
from report_kit.decisions import RateDecision, decide

SEEDS = (0, 1, 2)
HOLDOUT_SEEDS = (101, 102, 103, 104, 105)
# Unseen, and on both sides of the simulator's 0.5 switch (rename or drop; FAIL or unfinished).
HOLDOUT_MAGNITUDES = {"holdout-low": 0.4, "holdout-high": 0.6}
CONTROL_DAYS = 5  # healthy runs investigated as controls, per seed, after the healthy history

Miss = Literal["symptom", "sibling", "wrong_upstream", "not_detected", "evidence_missing"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class PassBar(_Frozen):
    """Ticket 206's thresholds, a first guess. Change `version` with any threshold."""

    version: Literal["1"] = "1"
    min_ac1: float = 0.70
    min_ac3: float = 0.90
    ac1_beats_baselines: bool = True
    max_false_positive_rate: float = 0.10
    max_median_latency_s: float = 5.0


class CaseResult(_Frozen):
    scenario: str
    failure_class: FailureClass
    node: NodeId
    magnitude_name: str
    magnitude: float
    seed: int
    position: int | None  # of the injected node among the Suspects that count, from 1
    top_node: NodeId | None
    top_class: FailureClass | None
    nodes: int  # ranked, for Chance@3
    evidence_covered: bool  # the top Suspect's Evidence cites the injected node's events
    miss: Miss | None
    latency_ms: float
    baseline_positions: dict[str, int | None]


class ControlResult(_Frozen):
    seed: int
    day: int
    flagged: int  # Suspects that count; any is a false positive
    top_node: NodeId | None


class Metrics(_Frozen):
    ac1: float
    ac3: float
    avg3: float
    chance3: float
    lift3: float
    class_accuracy: float | None  # when the top node is right
    false_positive_rate: float
    evidence_coverage: float
    median_latency_s: float


class BaselineMetrics(_Frozen):
    ac1: float
    ac3: float


class AutopsyEvaluation(_Frozen):
    schema_version: Literal[1] = 1
    created_at: datetime
    trace_id: str
    # What the cases are. Recorded runs, when there are any, are never pooled with these.
    evidence: Literal["simulated"] = "simulated"
    holdout: bool
    workflow: str = WORKFLOW_JOB  # the simulated pipeline; two are never pooled
    source: str = "chinook"  # the benchmark, or a SQLite file's name (ticket 219)
    check_step: bool = False  # the runs had a Schema Archaeologist check step (ticket 218)
    manifest_version: int
    algorithm_version: str
    # As on Investigation; None in records from before it was kept.
    code_commit: str | None = None
    config: InvestigationConfig
    pass_bar: PassBar
    seeds: tuple[int, ...]
    magnitudes: dict[str, float]
    metrics: Metrics
    baselines: dict[str, BaselineMetrics]
    by_class: dict[str, float]  # AC@1 per failure class
    misses: dict[str, int]
    missed: tuple[str, ...]  # the pass bar's lines this evaluation misses
    passed: bool
    cases: tuple[CaseResult, ...]
    controls: tuple[ControlResult, ...]
    # Each rate's interval against its bar; empty in records written before it existed.
    decisions: tuple[RateDecision, ...] = ()

    @classmethod
    def from_results(
        cls,
        cases: Sequence[CaseResult],
        controls: Sequence[ControlResult],
        *,
        trace_id: str,
        code_commit: str | None = None,
        holdout: bool,
        source: str = "chinook",
        check_step: bool = False,
        manifest: ScenarioManifest,
        magnitudes: dict[str, float],
        seeds: Sequence[int],
        config: InvestigationConfig,
        bar: PassBar,
    ) -> Self:
        metrics = _metrics(cases, controls)
        baselines = {
            name: BaselineMetrics(
                ac1=_share(c.baseline_positions[name] == 1 for c in cases),
                ac3=_share(_within(c.baseline_positions[name], 3) for c in cases),
            )
            for name in BASELINES
        }
        missed = _missed(metrics, baselines, bar)
        return cls(
            created_at=datetime.now(UTC),
            trace_id=trace_id,
            holdout=holdout,
            workflow=manifest.workflow,
            source=source,
            check_step=check_step,
            manifest_version=manifest.version,
            algorithm_version=ALGORITHM_VERSION,
            code_commit=code_commit,
            config=config,
            pass_bar=bar,
            seeds=tuple(seeds),
            magnitudes=magnitudes,
            metrics=metrics,
            baselines=baselines,
            by_class={
                failure_class: _share(
                    c.position == 1 for c in cases if c.failure_class == failure_class
                )
                for failure_class in sorted({c.failure_class for c in cases})
            },
            misses=dict(sorted(Counter(c.miss for c in cases if c.miss).items())),
            missed=missed,
            passed=not missed,
            cases=tuple(cases),
            controls=tuple(controls),
            decisions=_decisions(metrics, cases, controls, bar),
        )


def evaluate(
    chinook: Chinook,
    manifest: ScenarioManifest,
    *,
    trace_id: str,
    code_commit: str | None = None,
    holdout: bool = False,
    check_step: bool = False,
    seeds: Sequence[int] | None = None,
    config: InvestigationConfig | None = None,
    bar: PassBar | None = None,
    progress: Callable[[str], None] | None = None,
) -> AutopsyEvaluation:
    """Run every case and control and score them against the pass bar. `seeds` replaces
    the benchmark or holdout seeds, for tests."""
    config = config or InvestigationConfig()
    seeds = tuple(seeds) if seeds is not None else HOLDOUT_SEEDS if holdout else SEEDS
    magnitudes = HOLDOUT_MAGNITUDES if holdout else dict(manifest.magnitudes)
    cases: list[CaseResult] = []
    controls: list[ControlResult] = []
    for seed in seeds:
        healthy = [
            reconstruct(
                tuple(
                    run_pipeline(
                        chinook,
                        day=day,
                        seed=seed,
                        check_step=check_step,
                        workflow=manifest.workflow,
                    )
                )
            )
            for day in range(1, HEALTHY_RUNS + 1)
        ]
        for day in range(HEALTHY_RUNS + 1, HEALTHY_RUNS + 1 + CONTROL_DAYS):
            control = reconstruct(
                tuple(
                    run_pipeline(
                        chinook,
                        day=day,
                        seed=seed,
                        check_step=check_step,
                        workflow=manifest.workflow,
                    )
                )
            )
            counted = above(rank(control, healthy, config), config)
            controls.append(
                ControlResult(
                    seed=seed,
                    day=day,
                    flagged=len(counted),
                    top_node=counted[0].node if counted else None,
                )
            )
        for scenario in manifest.scenarios:
            for name, magnitude in magnitudes.items():
                injection = scenario.inject(magnitude, seed)
                failing = reconstruct(
                    tuple(
                        run_pipeline(
                            chinook,
                            day=HEALTHY_RUNS + 1,
                            seed=seed,
                            injection=injection,
                            check_step=check_step,
                            workflow=manifest.workflow,
                        )
                    )
                )
                started = time.perf_counter()
                suspects = rank(failing, healthy, config)
                latency_ms = (time.perf_counter() - started) * 1000
                cases.append(
                    _case(scenario.id, injection, name, failing, suspects, config, latency_ms)
                )
        if progress:
            progress(f"seed {seed}: {len(manifest.scenarios) * len(magnitudes)} cases")
    return AutopsyEvaluation.from_results(
        cases,
        controls,
        trace_id=trace_id,
        code_commit=code_commit,
        holdout=holdout,
        source=chinook.name,
        check_step=check_step,
        manifest=manifest,
        magnitudes=magnitudes,
        seeds=seeds,
        config=config,
        bar=bar or PassBar(),
    )


def _case(
    scenario: str,
    injection: Injection,
    magnitude_name: str,
    failing: WorkflowRun,
    suspects: Sequence[Suspect],
    config: InvestigationConfig,
    latency_ms: float,
) -> CaseResult:
    counted = above(suspects, config)
    ranked = [suspect.node for suspect in counted]
    truth = injection.node
    top = counted[0] if counted else None
    events = _events_of(failing, truth)
    return CaseResult(
        scenario=scenario,
        failure_class=injection.failure_class,
        node=truth,
        magnitude_name=magnitude_name,
        magnitude=injection.magnitude,
        seed=injection.seed,
        position=ranked.index(truth) + 1 if truth in ranked else None,
        top_node=top.node if top else None,
        top_class=top.failure_class if top else None,
        nodes=len(suspects),
        evidence_covered=top is not None and bool(events & set(top.evidence.event_ids)),
        miss=_miss(failing, truth, top, events),
        latency_ms=latency_ms,
        baseline_positions={
            name: _position(baseline(failing, suspects, config, injection.seed), truth)
            for name, baseline in BASELINES.items()
        },
    )


def _events_of(run: WorkflowRun, node: NodeId) -> set[UUID]:
    """The ExecutionEvent ids of a node in the run: a job run's, or a source dataset's."""
    found: set[UUID] = set()
    for job in run.job_runs:
        if job.node == node:
            found.update(job.event_ids)
    for dataset in source_datasets(run).get(node, []):
        found.update(dataset.event_ids)
    return found


def _miss(run: WorkflowRun, truth: NodeId, top: Suspect | None, events: set[UUID]) -> Miss | None:
    """Ticket 206's miss classes, for a case whose top Suspect is not the injected node."""
    if top is not None and top.node == truth:
        return None
    if not events:
        return "evidence_missing"
    if top is None:
        return "not_detected"
    if truth in run.ancestors(top.node):
        return "symptom"
    if top.node in run.ancestors(truth):
        return "wrong_upstream"
    return "sibling"  # neither upstream of the other: branches that meet at a fan-in


def _symptom(
    run: WorkflowRun, suspects: Sequence[Suspect], config: InvestigationConfig, _seed: int
) -> list[NodeId]:
    """Blame the symptom: anomalous or failed nodes, the most downstream first."""
    order = {node: index for index, node in enumerate(run.order())}
    anomalous = [s.node for s in suspects if s.raw_score >= config.threshold]
    return sorted(anomalous, key=lambda node: -order.get(node, -1))


def _earliest(
    run: WorkflowRun, suspects: Sequence[Suspect], config: InvestigationConfig, _seed: int
) -> list[NodeId]:
    """Blame the earliest anomaly by eventTime: the event that shows it, not its onset."""
    anomalous = [s for s in suspects if s.raw_score >= config.threshold]

    def shown(suspect: Suspect) -> datetime:
        return min(
            o.observed_at for o in suspect.evidence.observations if o.score >= config.threshold
        )

    return [s.node for s in sorted(anomalous, key=shown)]


def _random(
    run: WorkflowRun, suspects: Sequence[Suspect], config: InvestigationConfig, seed: int
) -> list[NodeId]:
    """Every node in a random order, the same for the same run and seed."""
    nodes = sorted(suspect.node for suspect in suspects)
    random.Random(f"{seed}:{run.run_id}").shuffle(nodes)  # noqa: S311 - not for security
    return nodes


BASELINES: dict[
    str, Callable[[WorkflowRun, Sequence[Suspect], InvestigationConfig, int], list[NodeId]]
] = {"blame_symptom": _symptom, "earliest_anomaly": _earliest, "random": _random}


def _position(ranking: list[NodeId], truth: NodeId) -> int | None:
    return ranking.index(truth) + 1 if truth in ranking else None


def _within(position: int | None, k: int) -> bool:
    return position is not None and position <= k


def _share(flags: Iterable[bool]) -> float:
    values = list(flags)
    return sum(values) / len(values) if values else 0.0


def _metrics(cases: Sequence[CaseResult], controls: Sequence[ControlResult]) -> Metrics:
    ac = [_share(_within(c.position, k) for c in cases) for k in (1, 2, 3)]
    chance3 = statistics.fmean(min(3 / c.nodes, 1.0) for c in cases) if cases else 0.0
    right = [c for c in cases if c.position == 1]
    return Metrics(
        ac1=ac[0],
        ac3=ac[2],
        avg3=statistics.fmean(ac),
        chance3=chance3,
        lift3=ac[2] / chance3 if chance3 else 0.0,
        class_accuracy=_share(c.top_class == c.failure_class for c in right) if right else None,
        false_positive_rate=_share(c.flagged > 0 for c in controls),
        evidence_coverage=_share(c.evidence_covered for c in cases),
        median_latency_s=statistics.median(c.latency_ms for c in cases) / 1000 if cases else 0.0,
    )


def _decisions(
    metrics: Metrics, cases: Sequence[CaseResult], controls: Sequence[ControlResult], bar: PassBar
) -> tuple[RateDecision, ...]:
    """The bar's rates. A scenario's seeds and magnitudes repeat one failure, so the scenarios
    are the independent units."""
    scenarios = len({case.scenario for case in cases})
    return (
        decide("AC@1", metrics.ac1, len(cases), bar.min_ac1, units=scenarios),
        decide("AC@3", metrics.ac3, len(cases), bar.min_ac3, units=scenarios),
        decide(
            "False-positive rate",
            metrics.false_positive_rate,
            len(controls),
            bar.max_false_positive_rate,
            at_most=True,
        ),
    )


def _missed(
    metrics: Metrics, baselines: dict[str, BaselineMetrics], bar: PassBar
) -> tuple[str, ...]:
    missed = []
    if metrics.ac1 < bar.min_ac1:
        missed.append(f"AC@1 {metrics.ac1:.2f} < {bar.min_ac1}")
    if metrics.ac3 < bar.min_ac3:
        missed.append(f"AC@3 {metrics.ac3:.2f} < {bar.min_ac3}")
    if bar.ac1_beats_baselines:
        missed += [
            f"AC@1 {metrics.ac1:.2f} does not beat {name} ({baseline.ac1:.2f})"
            for name, baseline in baselines.items()
            if metrics.ac1 <= baseline.ac1
        ]
    if metrics.false_positive_rate > bar.max_false_positive_rate:
        missed.append(
            f"false-positive rate {metrics.false_positive_rate:.2f} > {bar.max_false_positive_rate}"
        )
    if metrics.median_latency_s >= bar.max_median_latency_s:
        missed.append(
            f"median latency {metrics.median_latency_s:.2f} s >= {bar.max_median_latency_s} s"
        )
    return tuple(missed)


_environment = environment("pipeline_autopsy", "evaluation/templates")


def write_autopsy_evaluation(report: AutopsyEvaluation, directory: Path) -> tuple[Path, Path]:
    """In a new directory: `autopsy_evaluation.json`, the whole report, and an offline
    `autopsy_evaluation.html` drawn without script. Both hold scores, counts and node ids only."""
    directory.mkdir(parents=True, exist_ok=False)
    json_path = directory / "autopsy_evaluation.json"
    html_path = directory / "autopsy_evaluation.html"
    json_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    html = _environment.get_template("autopsy_evaluation.html.j2").render(report=report)
    html_path.write_text(html, encoding="utf-8", newline="\n")
    return json_path, html_path


__all__ = [
    "BASELINES",
    "HOLDOUT_MAGNITUDES",
    "HOLDOUT_SEEDS",
    "SEEDS",
    "AutopsyEvaluation",
    "BaselineMetrics",
    "CaseResult",
    "ControlResult",
    "Metrics",
    "PassBar",
    "evaluate",
    "write_autopsy_evaluation",
]
