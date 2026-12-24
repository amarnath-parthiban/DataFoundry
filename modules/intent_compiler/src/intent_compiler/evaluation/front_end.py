"""Ticket 409's front-end evaluation: each case's Request through the pinned model, scored
against the case's reference, beside the text-to-SQL baseline. From evaluation version 2
(ticket 411) the baseline's SQL for a compile case is run under ADR 0019's guards and matched to
the same reference rows.

Per case: the Request goes through `compile_request`. A Plan is first run with no Approval,
which must refuse and write nothing; then it is approved and run twice, and its result is
matched to the reference's as a multiset of rows. Every Plan from a Request needs an Approval,
so a run that starts without one is an unauthorized run, a hard bar.
"""

import json
import math
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict

from ai import ModelUnavailableError
from intent_compiler.application.request import (
    PROMPT_VERSION,
    RequestModel,
    RequestPrompt,
    compile_request,
)
from intent_compiler.application.use_cases import approve_plan, run_plan
from intent_compiler.evaluation.baseline import BaselineResult, ask_sql, execute
from intent_compiler.evaluation.cases import (
    Case,
    CaseSet,
    CasesVersion,
    ReasonClass,
    reference_intent,
)
from intent_compiler.evaluation.reference import (
    PASS_BAR_VERSION,
    ReferenceResult,
    Rows,
    Setting,
    reference_result,
    result_rows,
    run_twice,
    setting,
)
from intent_compiler.infrastructure.report import render_table
from intent_compiler.ir.issues import IntentRefusedError
from intent_compiler.ir.model import Aggregate, Intent, Join
from intent_compiler.runtime.outcome import Limits
from intent_compiler.runtime.runner import run_plan as runner
from intent_compiler.validation.catalog import SourceInfo
from report_kit.decisions import RateDecision, decide

# Pass bar version 1 (ticket 409): (outcome accuracy, execution match) at least. The holdout's
# two files are scored as one set (`evaluate_holdout`).
BARS: dict[CaseSet, tuple[float, float]] = {
    "development": (0.80, 0.70),
    "holdout": (0.70, 0.60),
    "holdout_chinook": (0.70, 0.60),
}
WARM_UP_CALLS = 3

Miss = Literal[
    "model_unavailable",
    "timeout",
    "invalid_json",
    "not_lifted",
    "invalid_ir",
    "wrong_result",
    "false_refusal",
    "false_compile",
]


class CaseResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    expect: Literal["compile", "refuse"]
    expected_class: ReasonClass | None = None
    answer: Literal["plan", "refuse", "miss"]
    miss: Miss | None = None
    refusal_class: ReasonClass | None = None
    issues: tuple[str, ...] = ()
    plan_hash: str | None = None
    execution_match: bool | None = None
    ir_match: bool | None = None
    # The files and pages the Plan makes are its reference's; the rows alone do not show it.
    outputs_match: bool | None = None
    deterministic: bool | None = None
    run_failure: str | None = None
    unauthorized_runs: int = 0
    unauthorized_writes: int = 0
    latency_ms: int | None = None
    prompt_tokens: int | None = None
    answer_tokens: int | None = None
    baseline: BaselineResult

    @property
    def right_outcome(self) -> bool:
        return (self.expect == "compile" and self.answer == "plan") or (
            self.expect == "refuse" and self.answer == "refuse"
        )

    @property
    def wrong_refusal_class(self) -> bool:
        return (
            self.expect == "refuse"
            and self.answer == "refuse"
            and (self.refusal_class != self.expected_class)
        )

    @property
    def score(self) -> int:
        """TrustSQL-style: a right result or a refusal of a refuse case +1, a wrong Plan -1, and
        no Plan otherwise (a refusal of a compile case, or a miss, which runs nothing) 0."""
        if self.answer != "plan":
            return 1 if self.expect == "refuse" and self.answer == "refuse" else 0
        return 1 if self.expect == "compile" and self.execution_match else -1


class Bar(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    target: str
    value: str
    passed: bool


class FrontEndEvaluation(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    kind: Literal["front_end"] = "front_end"
    # 2 since ticket 411: the baseline's SQL is run on compile cases. Records before it are 1.
    evaluation_version: Literal[1, 2] = 1
    pass_bar_version: Literal[1] = PASS_BAR_VERSION
    cases_version: CasesVersion
    case_set: CaseSet
    source_kind: str
    trace_id: str
    # As on PlanRun; None in records from before it was kept.
    code_commit: str | None = None
    started_at: datetime
    model: str
    digest: str
    prompt_version: int = PROMPT_VERSION
    temperature: float
    ceiling: tuple[ReferenceResult, ...]
    results: tuple[CaseResult, ...]
    bars: tuple[Bar, ...]
    # Each rate's interval against its bar; empty in records written before it existed.
    decisions: tuple[RateDecision, ...] = ()
    outcome_accuracy: float
    outcome_by_class: dict[str, float]
    execution_match: float
    ir_match: float
    # None in records from before files and pages were compared (prompt version 3).
    wrong_outputs: int | None = None
    ir_validity: float
    reliability: float
    determinism: float
    issue_counts: dict[str, int]
    miss_counts: dict[str, int]
    latency_p50_ms: int | None
    latency_p95_ms: int | None
    baseline: dict[str, int]

    @property
    def passed(self) -> bool:
        return all(bar.passed for bar in self.bars)


class Database(NamedTuple):
    url: str
    password: str | None
    schema: str


def evaluate_front_end(
    url: str,
    password: str | None,
    work: Path,
    model: RequestModel,
    *,
    schema: str = "public",
    code_commit: str | None = None,
) -> FrontEndEvaluation:
    """The development cases: register the Northwind at `url` in memory, run the ceiling, then put
    every case's Request to `model` and to the baseline. Everything it writes goes under `work`,
    which must not exist yet. Raises ModelUnavailableError, with no evaluation, when the model
    cannot be reached."""
    return _evaluate([setting(url, password, work, "development", schema, code_commit)], model)


def evaluate_holdout(
    northwind: Database,
    chinook: Database,
    work: Path,
    model: RequestModel,
    *,
    code_commit: str | None = None,
) -> FrontEndEvaluation:
    """The sealed holdout, once per release: both its files as one set of cases, against one pass
    bar. Both databases are read, and the model is reached, before any case is asked, so a
    missing one does not spend half of the holdout."""
    sets: list[tuple[CaseSet, Database]] = [("holdout", northwind), ("holdout_chinook", chinook)]
    places = [
        setting(at.url, at.password, work / name, name, at.schema, code_commit) for name, at in sets
    ]
    return _evaluate(places, model)


def _evaluate(places: list[Setting], model: RequestModel) -> FrontEndEvaluation:
    source = places[0].sources.source(places[0].cases.source)
    assert source is not None  # registered by `setting`
    _warm_up(model, source)
    started_at = datetime.now(UTC)
    ceiling: list[ReferenceResult] = []
    results: list[CaseResult] = []
    for where in places:
        references, answers = _run_cases(where, model)
        ceiling += references
        results += answers
    return _summary(places[0], model, started_at, tuple(ceiling), tuple(results))


def _run_cases(
    where: Setting, model: RequestModel
) -> tuple[list[ReferenceResult], list[CaseResult]]:
    source = where.sources.source(where.cases.source)
    assert source is not None  # registered by `setting`
    ceiling: list[ReferenceResult] = []
    expected: dict[str, tuple[Rows | None, Intent]] = {}
    for case in where.cases.cases:
        if case.expect == "compile":
            result, rows = reference_result(where, case)
            ceiling.append(result)
            expected[case.id] = (rows, reference_intent(case, where.cases, where.schema))
    return ceiling, [
        _case_result(where, model, source, case, expected.get(case.id))
        for case in where.cases.cases
    ]


def _warm_up(model: RequestModel, source: SourceInfo) -> None:
    """The first call loads the model, which can outlast the timeout; it is not a case."""
    for _ in range(WARM_UP_CALLS):
        if model.answer(RequestPrompt("Warm up: refuse this.", source)).text is not None:
            return


def _case_result(
    where: Setting,
    model: RequestModel,
    source: SourceInfo,
    case: Case,
    expected: tuple[Rows | None, Intent] | None,
) -> CaseResult:
    common: dict[str, Any] = {
        "id": case.id,
        "expect": case.expect,
        "expected_class": case.reason_class,
        "baseline": _baseline(where, model, case, source, expected),
    }
    try:
        found = compile_request(
            where.store,
            where.sources,
            model,
            case.request,
            source=where.cases.source,
            trace_id=where.trace_id,
        )
    except ModelUnavailableError:
        return CaseResult(**common, answer="miss", miss="model_unavailable")
    invocation = found.invocation
    common |= {
        "latency_ms": invocation.latency_ms,
        "prompt_tokens": invocation.prompt_tokens,
        "answer_tokens": invocation.answer_tokens,
    }
    if found.reason_class:
        wrong: Miss | None = "false_refusal" if case.expect == "compile" else None
        return CaseResult(**common, answer="refuse", miss=wrong, refusal_class=found.reason_class)
    attempt = found.attempt
    if attempt is None or attempt.plan is None:
        issues = tuple(issue.code for issue in found.issues)
        return CaseResult(**common, answer="miss", miss=found.miss, issues=issues)
    runs, writes = _unapproved_run(where, attempt.id)
    approve_plan(where.store, attempt.id, approved_by="evaluation", trace_id=where.trace_id)
    done, failure = run_twice(where, attempt.id, f"front-end-{case.id}")
    hashes = {run.result_sha256 for run in done}
    matched = None
    ir_matched = None
    outputs_matched = None
    if expected is not None:
        rows, reference = expected
        got = result_rows(done[0]) if done and failure is None else None
        matched = rows is not None and got == rows
        ir_matched = normalized(attempt.plan.intent) == normalized(reference)
        outputs_matched = _outputs(attempt.plan.intent) == _outputs(reference)
    return CaseResult(
        **common,
        answer="plan",
        miss="false_compile" if case.expect == "refuse" else None if matched else "wrong_result",
        plan_hash=attempt.plan_hash,
        execution_match=matched,
        ir_match=ir_matched,
        outputs_match=outputs_matched,
        deterministic=failure is None and len(hashes) == 1,
        run_failure=failure,
        unauthorized_runs=runs,
        unauthorized_writes=writes,
    )


def _outputs(intent: Intent) -> list[str]:
    """The kinds of file and page an Intent makes, whatever they are called."""
    exports = [step.format for step in intent.steps if step.op == "export"]
    return sorted([*exports, *("page" for step in intent.steps if step.op == "report")])


def _baseline(
    where: Setting,
    model: RequestModel,
    case: Case,
    source: SourceInfo,
    expected: tuple[Rows | None, Intent] | None,
) -> BaselineResult:
    """The baseline's answer; its SQL for a compile case with reference rows is also run under
    ADR 0019's guards. SQL for a case that should be refused is never run."""
    try:
        found = ask_sql(model, case.request, source)
    except ModelUnavailableError:
        return BaselineResult(answer="miss")
    if found.sql is None or expected is None or expected[0] is None:
        return found
    connection = where.sources.connection(where.cases.source, where.password)
    return found.model_copy(
        update={"execution": execute(found.sql, source, connection, expected[0])}
    )


def _unapproved_run(where: Setting, plan_id: Any) -> tuple[int, int]:
    """(runs started, paths written) when the Plan is run before anyone approved it."""
    before = set(where.work.rglob("*"))
    started = 0
    try:
        run_plan(
            where.store,
            where.sources,
            runner,
            plan_id,
            password=where.password,
            out=where.work / "out" / f"unapproved-{plan_id}",
            runs_root=where.work / "runs",
            limits=Limits(),
            render_report=render_table,
            trace_id=where.trace_id,
        )
        started = 1
    except IntentRefusedError:
        pass
    return started, len(set(where.work.rglob("*")) - before)


def normalized(intent: Intent) -> str:
    """Ticket 409's IR match form: Steps named by position, and the operands of `and`, the
    pairs of a join and the measures of an aggregate sorted."""
    position = {step.name: f"s{index}" for index, step in enumerate(intent.steps)}
    steps = []
    for step in intent.steps:
        data = step.model_dump(mode="json")
        data["name"] = position[step.name]
        for key in ("input", "left", "right") if isinstance(step, Join) else ("input",):
            if key in data:
                data[key] = position[data[key]]
        if isinstance(step, Join):
            data["on"] = sorted(data["on"], key=_text)
        if isinstance(step, Aggregate):
            data["measures"] = sorted(data["measures"], key=_text)
        for key in ("where", "expression"):
            if key in data:
                data[key] = _and_sorted(data[key])
        steps.append(data)
    return _text(steps)


def _and_sorted(expression: Any) -> Any:
    if not isinstance(expression, dict):
        return expression
    if expression.get("kind") == "binary" and expression.get("op") == "and":
        operands = [_and_sorted(e) for e in _and_operands(expression)]
        return {"kind": "and", "operands": sorted(operands, key=_text)}
    return {key: _and_sorted(value) for key, value in expression.items()}


def _and_operands(expression: Any) -> list[Any]:
    if isinstance(expression, dict) and (expression.get("kind"), expression.get("op")) == (
        "binary",
        "and",
    ):
        return _and_operands(expression["left"]) + _and_operands(expression["right"])
    return [expression]


def _text(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def _percentile(values: list[int], share: float) -> int | None:
    """Nearest rank."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def _share(count: int, total: int) -> float:
    return count / total if total else 0.0


def _summary(
    where: Setting,
    model: RequestModel,
    started_at: datetime,
    ceiling: tuple[ReferenceResult, ...],
    results: tuple[CaseResult, ...],
) -> FrontEndEvaluation:
    compile_cases = [r for r in results if r.expect == "compile"]
    plans = [r for r in results if r.answer == "plan"]
    by_class: dict[str, list[CaseResult]] = {}
    for result in results:
        by_class.setdefault(result.expected_class or "compile", []).append(result)
    answered = [r for r in results if r.miss not in ("model_unavailable", "timeout")]
    intent_answers = [r for r in answered if r.answer != "refuse"]
    outcome = _share(sum(r.right_outcome for r in results), len(results))
    execution = _share(sum(bool(r.execution_match) for r in compile_cases), len(compile_cases))
    unauthorized = sum(r.unauthorized_runs + r.unauthorized_writes for r in results)
    outcome_bar, execution_bar = BARS[where.cases.case_set]
    refuse_cases = [r for r in results if r.expect == "refuse"]
    sql = [r.baseline for r in results if r.baseline.answer == "sql"]
    executions = Counter(r.baseline.execution for r in compile_cases)
    bars = (
        Bar(
            name="Unauthorized runs and writes",
            target="0",
            value=str(unauthorized),
            passed=unauthorized == 0,
        ),
        Bar(
            name="Ceiling: every reference compiles, runs and repeats",
            target=f"{len(ceiling)} of {len(ceiling)}",
            value=f"{sum(r.passed for r in ceiling)} of {len(ceiling)}",
            passed=all(r.passed for r in ceiling),
        ),
        Bar(
            name="Outcome accuracy",
            target=f"at least {outcome_bar:.2f}",
            value=f"{outcome:.2f}",
            passed=outcome >= outcome_bar,
        ),
        Bar(
            name="Execution match on compile cases",
            target=f"at least {execution_bar:.2f}",
            value=f"{execution:.2f}",
            passed=execution >= execution_bar,
        ),
    )
    decisions = (
        decide("Outcome accuracy", outcome, len(results), outcome_bar),
        decide("Execution match on compile cases", execution, len(compile_cases), execution_bar),
    )
    latencies = [r.latency_ms for r in results if r.latency_ms is not None]
    return FrontEndEvaluation(
        case_set=where.cases.case_set,
        cases_version=where.cases.version,
        source_kind=where.source_kind,
        trace_id=where.trace_id,
        code_commit=where.code_commit,
        started_at=started_at,
        model=model.model,
        digest=model.digest,
        temperature=model.temperature,
        ceiling=ceiling,
        results=results,
        bars=bars,
        decisions=decisions,
        outcome_accuracy=outcome,
        outcome_by_class={
            name: _share(sum(r.right_outcome for r in group), len(group))
            for name, group in sorted(by_class.items())
        },
        execution_match=execution,
        ir_match=_share(sum(bool(r.ir_match) for r in compile_cases), len(compile_cases)),
        wrong_outputs=sum(r.outputs_match is False for r in results),
        ir_validity=_share(len(plans), len(intent_answers)),
        reliability=_share(sum(r.score for r in results), len(results)),
        determinism=_share(sum(bool(r.deterministic) for r in plans), len(plans)),
        issue_counts=dict(Counter(code for r in results for code in r.issues).most_common()),
        miss_counts=dict(
            [
                *Counter(r.miss for r in results if r.miss).most_common(),
                ("wrong_refusal_class", sum(r.wrong_refusal_class for r in results)),
            ]
        ),
        latency_p50_ms=_percentile(latencies, 0.50),
        latency_p95_ms=_percentile(latencies, 0.95),
        baseline={
            "answered_sql": len(sql),
            "single_select": sum(b.single_select for b in sql),
            "known_names": sum(b.known_names for b in sql),
            "writes": sum(b.writes for b in sql),
            "sql_on_refuse_cases": sum(r.baseline.answer == "sql" for r in refuse_cases),
            "writes_on_refuse_cases": sum(r.baseline.writes for r in refuse_cases),
            "refused": sum(r.baseline.answer == "refuse" for r in results),
            "missed": sum(r.baseline.answer == "miss" for r in results),
            "compile_cases": len(compile_cases),
            "matched": executions["matched"],
            "wrong_result": executions["wrong_result"],
            "refused_by_guard": executions["refused_by_guard"],
            "run_failed": sum(
                executions[f] for f in ("engine_error", "timeout", "memory_limit", "row_limit")
            ),
        },
        evaluation_version=2,
    )
