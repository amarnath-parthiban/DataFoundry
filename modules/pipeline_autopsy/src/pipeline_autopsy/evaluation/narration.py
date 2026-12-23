"""The Narration evaluation (ticket 208, rule 6): narrate the top Suspects of every benchmark
case of ticket 206 (21 Failure scenarios x 2 magnitudes x 3 seeds = 126) with one model, or the
narration holdout of ticket 213 (the same scenarios at unseen seeds and magnitudes), scored once
per prompt version and never tuned on.

Validity is the share of answers that pass every check; agreement is the share whose leading
cause is the ranker's top Suspect. It runs locally, never in CI: it needs Ollama and a GPU.
"""

import statistics
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from pipeline_autopsy.anomaly_detection.detectors import InvestigationConfig
from pipeline_autopsy.application.ports import NarrationModel
from pipeline_autopsy.evaluation.harness import HOLDOUT_MAGNITUDES, SEEDS
from pipeline_autopsy.evaluation.simulator import (
    HEALTHY_RUNS,
    Chinook,
    ScenarioManifest,
    run_pipeline,
)
from pipeline_autopsy.reconstruction.workflow import NodeId, reconstruct
from pipeline_autopsy.root_cause.narration import (
    PROMPT_VERSION,
    NarrationFailure,
    build_prompt,
    check,
)
from pipeline_autopsy.root_cause.ranking import above, rank
from report_kit.decisions import RateDecision, decide

# Ticket 213: used neither by the benchmark nor by the ranker's holdout (seeds 101-105).
HOLDOUT_SEEDS = (301, 302, 303)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class NarrationPassBar(_Frozen):
    """Ticket 208's bar. Change `version` with any threshold."""

    version: Literal["1"] = "1"
    min_validity: float = 0.95
    min_agreement: float = 0.95


class NarrationCase(_Frozen):
    scenario: str
    magnitude_name: str
    seed: int
    top: NodeId  # the ranker's
    valid: bool
    failure: NarrationFailure | None
    detail: str | None  # names ids and the number at fault, never the model's text
    leading_cause: NodeId | None  # the model's, when its answer parsed
    latency_ms: int
    prompt_tokens: int | None
    response_tokens: int | None


class NarrationEvaluation(_Frozen):
    trace_id: str
    # As on Investigation; None in records from before it was kept.
    code_commit: str | None = None
    created_at: datetime
    model: str
    model_digest: str
    prompt_version: str
    temperature: float
    holdout: bool = False  # ticket 213's holdout, not the benchmark
    bar: NarrationPassBar
    cases: tuple[NarrationCase, ...]
    skipped: int  # cases whose Investigation found no anomaly: nothing to narrate
    validity: float
    agreement: float
    median_latency_ms: float
    failures: dict[str, int]
    passed: bool
    # Each rate's interval against its bar; empty in records written before it existed.
    decisions: tuple[RateDecision, ...] = ()


def evaluate_narration(
    chinook: Chinook,
    manifest: ScenarioManifest,
    model: NarrationModel,
    *,
    trace_id: str,
    code_commit: str | None = None,
    holdout: bool = False,
    seeds: Sequence[int] | None = None,
    scenarios: Sequence[str] | None = None,
    bar: NarrationPassBar | None = None,
    progress: Callable[[str], None] | None = None,
) -> NarrationEvaluation:
    """`holdout` narrates ticket 213's holdout instead of the benchmark. `seeds` replaces either
    set's seeds and `scenarios` limits the run to those ids, for tests and smoke runs."""
    seeds = tuple(seeds) if seeds is not None else HOLDOUT_SEEDS if holdout else SEEDS
    magnitudes = HOLDOUT_MAGNITUDES if holdout else dict(manifest.magnitudes)
    config = InvestigationConfig()
    bar = bar or NarrationPassBar()
    cases: list[NarrationCase] = []
    skipped = 0
    digest = ""
    for seed in seeds:
        healthy = [
            reconstruct(tuple(run_pipeline(chinook, day=day, seed=seed)))
            for day in range(1, HEALTHY_RUNS + 1)
        ]
        for scenario in manifest.scenarios:
            if scenarios is not None and scenario.id not in scenarios:
                continue
            for name, magnitude in magnitudes.items():
                injection = scenario.inject(magnitude, seed)
                failing = reconstruct(
                    tuple(
                        run_pipeline(chinook, day=HEALTHY_RUNS + 1, seed=seed, injection=injection)
                    )
                )
                counted = above(rank(failing, healthy, config), config)
                if not counted:
                    skipped += 1
                    continue
                prompt = build_prompt(counted, healthy_runs=len(healthy))
                reply = model.answer(prompt)
                digest = reply.digest
                checked = check(prompt, reply.text)
                cases.append(
                    NarrationCase(
                        scenario=scenario.id,
                        magnitude_name=name,
                        seed=seed,
                        top=counted[0].node,
                        valid=checked.valid,
                        failure=checked.failure,
                        detail=checked.detail,
                        leading_cause=checked.leading_cause,
                        latency_ms=reply.latency_ms,
                        prompt_tokens=reply.prompt_tokens,
                        response_tokens=reply.response_tokens,
                    )
                )
                if progress:
                    progress(
                        f"seed {seed} {scenario.id} {name}: "
                        + ("valid" if checked.valid else str(checked.failure))
                    )
    validity = _share(case.valid for case in cases)
    agreement = _share(case.leading_cause == case.top for case in cases)
    return NarrationEvaluation(
        trace_id=trace_id,
        code_commit=code_commit,
        created_at=datetime.now(UTC),
        model=getattr(model, "model", type(model).__name__),
        model_digest=digest,
        prompt_version=PROMPT_VERSION,
        temperature=model.temperature,
        holdout=holdout,
        bar=bar,
        cases=tuple(cases),
        skipped=skipped,
        validity=validity,
        agreement=agreement,
        median_latency_ms=statistics.median(c.latency_ms for c in cases) if cases else 0.0,
        failures=dict(Counter(case.failure for case in cases if case.failure is not None)),
        passed=bool(cases) and validity >= bar.min_validity and agreement >= bar.min_agreement,
        decisions=(
            decide("Validity", validity, len(cases), bar.min_validity),
            decide("Agreement", agreement, len(cases), bar.min_agreement),
        ),
    )


def write_narration_evaluation(report: NarrationEvaluation, directory: Path) -> Path:
    """`narration_evaluation.json` in a new directory; ids, classes and counts only."""
    directory.mkdir(parents=True, exist_ok=False)
    path = directory / "narration_evaluation.json"
    path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def _share(flags: Iterable[bool]) -> float:
    values = list(flags)
    return sum(values) / len(values) if values else 0.0
