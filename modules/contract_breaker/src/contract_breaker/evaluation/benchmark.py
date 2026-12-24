"""Ticket 308's benchmark: each defect of the manifest switched on alone in a fresh sample
service, with each seed, run by ContractBreaker and by plain Schemathesis (the baseline), with
the clean service as the false-positive control.

Cases run in parallel, one process each, each with its own sample service on a free port. A
defect counts as found in a case only if a result names its operation and its check and
reproduced on all three replays: those made right after the run, or else those on a fresh
service after the run's earlier requests (ADR 0017; the maintainer's decision MD-05 of
2026-12-24). Both tools get both, and the rate without the second kind is kept beside it.
"""

import time
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict

from contract_breaker.application.run import run_contract, sample_settings
from contract_breaker.domain.violation import REPLAYS
from contract_breaker.evaluation.manifest import Defect, load_manifest
from contract_breaker.evaluation.sample_service import SPEC_PATH, create_app, serve
from contract_breaker.infrastructure.network import resolve
from contract_breaker.infrastructure.repositories import InMemoryContractRunRepository
from contract_breaker.infrastructure.schemathesis_cli import EngineError, SchemathesisCli
from contract_breaker.infrastructure.spec import read_spec
from report_kit import environment
from report_kit.decisions import RateDecision, decide

PASS_BAR_VERSION = 1
SEEDS = (0, 1, 2)
OWN_CLASSES = (
    "server_error",
    "response_schema",
    "undocumented_response",
    "input_validation",
    "stateful",
    "own_check",
)
DETECTION_BAR = {"development": 0.90, "holdout": 0.80}
TIME_BAR_S = 120.0  # "the development run takes under about 2 minutes"

Tool = Literal["contractbreaker", "baseline"]
Split = Literal["development", "holdout"]
MissClass = Literal["not_detected", "wrong_operation_or_check", "not_reproducible", "error"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Case(_Frozen):
    tool: Tool
    defect: str | None  # None: the clean service
    seed: int


class Result(_Frozen):
    """One Violation of a case's run, as the benchmark scores it."""

    check: str
    operation: str  # method and path template
    replays_failed: int | None
    # On a fresh service after its history; None when not tried, and in records from before.
    replays_failed_with_history: int | None = None
    steps: int  # requests in its reproduction
    # Its reproduction's requests, as method and path, for a check that fails on the request after
    # the defect's own, such as use_after_free on the GET after the DELETE.
    chain: tuple[str, ...] = ()

    @property
    def reproduced(self) -> bool:
        return REPLAYS in (self.replays_failed, self.replays_failed_with_history)


class CaseRun(_Frozen):
    case: Case
    results: tuple[Result, ...]
    requests: int
    wall_s: float
    error: str | None = None  # the engine failed; the case found nothing


class CaseScore(_Frozen):
    case: Case
    detected: bool
    needed_history: bool = False  # detected, but by no result that reproduced alone
    miss: MissClass | None
    steps: int | None  # the detecting result's reproduction length
    results: tuple[Result, ...]  # every Violation of the run
    extra: tuple[Result, ...]  # those that are not the injected defect
    requests: int
    wall_s: float
    error: str | None = None


class Criterion(_Frozen):
    name: str
    passed: bool
    detail: str


class Evaluation(_Frozen):
    schema_version: Literal[1] = 1
    pass_bar_version: int
    manifest_version: int
    engine_version: str
    # As on ContractRun; None in records from before it was kept.
    code_commit: str | None = None
    split: Split
    seeds: tuple[int, ...]
    workers: int
    started_at: datetime
    wall_s: float
    defects: tuple[Defect, ...]
    cases: tuple[CaseScore, ...]
    detection: dict[str, dict[str, float]]  # tool, then class or "overall", to the rate
    # The same without the cases that needed history: the count of records from before
    # 2026-12-24, which do not hold this.
    detection_alone: dict[str, dict[str, float]] = {}
    criteria: tuple[Criterion, ...]
    # Each rate's interval against its bar; empty in records written before it existed.
    decisions: tuple[RateDecision, ...] = ()

    @property
    def passed(self) -> bool:
        return all(criterion.passed for criterion in self.criteria)


def cases(split: Split, seeds: Sequence[int] = SEEDS) -> tuple[Case, ...]:
    """The split's defects, the development run's known misses too, and the clean control."""
    splits = {split, "known_miss"} if split == "development" else {split}
    defects = [d.id for d in load_manifest().defects if d.split in splits]
    return tuple(
        Case(tool=tool, defect=defect, seed=seed)
        for tool in ("contractbreaker", "baseline")
        for defect in [None, *defects]
        for seed in seeds
    )


def run_case(case: Case) -> CaseRun:
    """Run one case against a fresh sample service. A process of its own calls it."""
    settings = sample_settings(seed=case.seed)
    if case.tool == "baseline":
        settings = settings.model_copy(update={"own_checks": False, "invariant": None})
    defects = () if case.defect is None else (case.defect,)

    def fresh() -> AbstractContextManager[str]:
        return serve(create_app(frozenset(defects)))

    start = time.perf_counter()
    try:
        with fresh() as base_url:
            run = run_contract(
                SchemathesisCli(),
                str(SPEC_PATH),
                base_url,
                settings,
                resolve=resolve,
                read_spec=read_spec,
                runs=InMemoryContractRunRepository(),
                trace_id=f"eval-{case.tool}-{case.defect or 'clean'}-{case.seed}",
                defects=defects,
                sample=True,
                fresh=fresh,
                shorten=False,  # the search takes longer than the run and changes no score
            )
    except (EngineError, RuntimeError) as error:  # RuntimeError: the service did not start
        # One case's failure is reported with it, not the end of the benchmark.
        return CaseRun(
            case=case, results=(), requests=0, wall_s=time.perf_counter() - start, error=str(error)
        )
    return CaseRun(
        case=case,
        results=tuple(
            Result(
                check=v.check,
                operation=f"{v.method} {v.path}",
                replays_failed=v.replays_failed,
                replays_failed_with_history=v.replays_failed_with_history,
                steps=len(v.reproduction),
                chain=tuple(f"{r.method} {urlsplit(r.url).path}" for r in v.reproduction),
            )
            for v in run.violations
        ),
        requests=run.requests,
        wall_s=time.perf_counter() - start,
    )


def evaluate(
    split: Split,
    *,
    seeds: Sequence[int] = SEEDS,
    workers: int = 8,
    runner: Callable[[Case], CaseRun] = run_case,
    engine_version: str = "4.35.0",
    code_commit: str | None = None,
) -> Evaluation:
    """Run every case of the split, `workers` at a time, and score them against the pass bar."""
    started_at = datetime.now(UTC)
    start = time.perf_counter()
    todo = cases(split, seeds)
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            done = list(pool.map(runner, todo))
    else:
        done = [runner(case) for case in todo]
    return score(
        split,
        done,
        seeds=seeds,
        workers=workers,
        started_at=started_at,
        wall_s=time.perf_counter() - start,
        engine_version=engine_version,
        code_commit=code_commit,
    )


def score(
    split: Split,
    done: Iterable[CaseRun],
    *,
    seeds: Sequence[int],
    workers: int,
    started_at: datetime,
    wall_s: float,
    engine_version: str,
    code_commit: str | None = None,
) -> Evaluation:
    manifest = load_manifest()
    by_id = {d.id: d for d in manifest.defects}
    scores = tuple(_score_case(run, by_id.get(run.case.defect or "")) for run in done)
    judged = [s for s in scores if s.case.defect and by_id[s.case.defect].class_ in OWN_CLASSES]
    detection, alone = (_detection(judged, by_id, alone=alone) for alone in (False, True))
    ours = [s for s in scores if s.case.tool == "contractbreaker"]
    judged_ours = [s for s in judged if s.case.tool == "contractbreaker"]
    criteria = _criteria(split, ours, scores, by_id, detection, alone, wall_s)
    defects = tuple(d for d in manifest.defects if d.id in {s.case.defect for s in scores})
    return Evaluation(
        pass_bar_version=PASS_BAR_VERSION,
        manifest_version=manifest.version,
        engine_version=engine_version,
        code_commit=code_commit,
        split=split,
        seeds=tuple(seeds),
        workers=workers,
        started_at=started_at,
        wall_s=wall_s,
        defects=defects,
        cases=scores,
        detection=detection,
        detection_alone=alone,
        criteria=criteria,
        decisions=(
            decide(
                "Detection",
                detection["contractbreaker"]["overall"],
                len(judged_ours),
                DETECTION_BAR[split],
                units=len({s.case.defect for s in judged_ours}),  # a defect's seeds repeat it
            ),
        ),
    )


def _score_case(run: CaseRun, defect: Defect | None) -> CaseScore:
    def injected(result: Result) -> bool:
        """The result names the defect's check, and its operation is the defect's or, for a
        stateful check, one of the requests that led to it."""
        if defect is None or result.check != defect.check:
            return False
        if result.operation == defect.operation:
            return True
        if result.check == "use_after_free":
            # Fails on a GET of a resource whose DELETE succeeded before it; Schemathesis keeps
            # that DELETE out of the reproduction, so the path is what names the defect's.
            return result.operation.split(" ", 1)[1] == defect.operation.split(" ", 1)[1]
        return any(_same_operation(defect.operation, step) for step in result.chain)

    matching = [r for r in run.results if injected(r)]
    reproduced = [r for r in matching if r.reproduced]
    if run.error is not None:
        miss: MissClass | None = "error"
    elif defect is None or reproduced:
        miss = None
    elif matching:
        miss = "not_reproducible"
    elif run.results:
        miss = "wrong_operation_or_check"
    else:
        miss = "not_detected"
    return CaseScore(
        case=run.case,
        detected=bool(reproduced),
        needed_history=bool(reproduced) and all(r.replays_failed != REPLAYS for r in reproduced),
        miss=miss,
        steps=min((r.steps for r in reproduced), default=None),
        results=run.results,
        extra=tuple(r for r in run.results if not injected(r)),
        requests=run.requests,
        wall_s=run.wall_s,
        error=run.error,
    )


def _same_operation(operation: str, request: str) -> bool:
    """Whether `request`, a method and a concrete path, is a call of `operation`, a method and a
    path template."""
    method, template = operation.split(" ", 1)
    sent, path = request.split(" ", 1)
    parts, concrete = template.split("/"), path.split("/")
    return (
        sent == method
        and len(parts) == len(concrete)
        and all(a == b or a.startswith("{") for a, b in zip(parts, concrete, strict=True))
    )


def _class(score: CaseScore, by_id: dict[str, Defect]) -> str:
    return by_id[score.case.defect].class_ if score.case.defect else ""


def _detection(
    judged: Sequence[CaseScore], by_id: dict[str, Defect], *, alone: bool
) -> dict[str, dict[str, float]]:
    """Each tool's share of cases found, by class and overall; `alone` leaves out those found
    only with their history."""

    def rate(tool: str, names: set[str]) -> float:
        among = [s for s in judged if s.case.tool == tool and _class(s, by_id) in names]
        found = sum(s.detected and not (alone and s.needed_history) for s in among)
        return found / len(among) if among else 0.0

    return {
        tool: {
            **{name: rate(tool, {name}) for name in OWN_CLASSES},
            "overall": rate(tool, set(OWN_CLASSES)),
        }
        for tool in ("contractbreaker", "baseline")
    }


def _criteria(
    split: Split,
    ours: Sequence[CaseScore],
    scores: Sequence[CaseScore],
    by_id: dict[str, Defect],
    detection: dict[str, dict[str, float]],
    alone: dict[str, dict[str, float]],
    wall_s: float,
) -> tuple[Criterion, ...]:
    bar = DETECTION_BAR[split]
    rate = detection["contractbreaker"]["overall"]
    clean = [s for s in ours if s.case.defect is None]
    false_positives = sum(len(s.extra) for s in clean)
    # Every result of a defect case, the injected defect's own included.
    results = [r for s in ours if s.case.defect for r in s.results]
    flaky = [r for r in results if not r.reproduced]
    needed_history = sum(r.reproduced and r.replays_failed != REPLAYS for r in results)
    long = [
        s
        for s in ours
        if s.steps is not None
        and s.case.defect
        and s.steps > by_id[s.case.defect].shortest_steps + 1
    ]
    baseline = {
        (s.case.defect, s.case.seed) for s in scores if s.case.tool == "baseline" and s.detected
    }
    found = {(s.case.defect, s.case.seed) for s in ours if s.detected}
    own = [s for s in ours if s.case.defect and by_id[s.case.defect].class_ == "own_check"]
    criteria = [
        Criterion(
            name=f"detection at least {bar:.2f}",
            passed=rate >= bar,
            detail=f"{rate:.2f} of the {split} cases;"
            f" {alone['contractbreaker']['overall']:.2f} without those that need their history",
        ),
        Criterion(
            name="no false positive on the clean service",
            passed=false_positives == 0,
            detail=f"{false_positives} results on {len(clean)} clean runs",
        ),
        Criterion(
            name="every reported result reproduces on replay",
            passed=not flaky,
            detail=f"{len(flaky)} results reproduced on fewer than {REPLAYS} replays;"
            f" {needed_history} more only with their history",
        ),
        Criterion(
            name="every reproduction at most one step longer than the shortest",
            passed=not long,
            detail=", ".join(f"{s.case.defect} seed {s.case.seed}" for s in long) or "none",
        ),
        Criterion(
            name="finds every defect the baseline finds, and the own-check defects",
            passed=baseline <= found and all(s.detected for s in own),
            detail=f"{len(baseline - found)} baseline finds missed;"
            f" {sum(s.detected for s in own)} of {len(own)} own-check cases found",
        ),
    ]
    failed = [s for s in scores if s.error is not None]
    criteria.append(
        Criterion(
            name="every case ran",
            passed=not failed,
            detail="; ".join(
                f"{s.case.tool} {s.case.defect or 'clean'} seed {s.case.seed}: {s.error}"
                for s in failed
            )
            or "none failed",
        )
    )
    if split == "development":
        criteria.append(
            Criterion(
                name=f"the run takes under {TIME_BAR_S:.0f} s",
                passed=wall_s < TIME_BAR_S,
                detail=f"{wall_s:.0f} s",
            )
        )
    return tuple(criteria)


_environment = environment("contract_breaker", "infrastructure/templates")


def write_evaluation(evaluation: Evaluation, directory: Path) -> tuple[Path, Path]:
    """`contract_evaluation.json` and `contract_evaluation.html`, drawn without script, in a
    new directory: an evaluation is never overwritten."""
    directory.mkdir(parents=True, exist_ok=False)
    json_path = directory / "contract_evaluation.json"
    html_path = directory / "contract_evaluation.html"
    json_path.write_text(
        evaluation.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    html = _environment.get_template("contract_evaluation.html.j2").render(
        evaluation=evaluation, classes=OWN_CLASSES
    )
    html_path.write_text(html, encoding="utf-8", newline="\n")
    return json_path, html_path
