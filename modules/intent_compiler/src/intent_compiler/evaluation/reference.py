"""Ticket 409's ceiling: each reference Intent through the deterministic path, with no model.

Every reference must compile, run and give the same result hash on a second run. This is pass
bar version 1's ceiling criterion; the front end's scores are measured against these results.
"""

import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from intent_compiler.application.ports import IntentStore, Sources
from intent_compiler.application.use_cases import approve_plan, compile_intent, run_plan
from intent_compiler.evaluation.cases import CASES_VERSION, Case, CaseFile, CaseSet, load_cases
from intent_compiler.evaluation.cases import reference_intent as _reference
from intent_compiler.infrastructure.report import render_table
from intent_compiler.infrastructure.repositories import InMemoryIntentStore
from intent_compiler.infrastructure.sources import SchemaArchaeologistSources
from intent_compiler.ir.issues import IntentRefusedError
from intent_compiler.runtime.outcome import Limits
from intent_compiler.runtime.runner import run_plan as runner
from schema_archaeologist import api as sa

PASS_BAR_VERSION: Literal[1] = 1
RUNS = 2


class ReferenceResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    compiled: bool
    issues: tuple[str, ...] = ()
    runs: int = 0
    failure: str | None = None
    deterministic: bool = False
    result_rows: int | None = None
    result_sha256: str | None = None
    seconds: float

    @property
    def passed(self) -> bool:
        return self.compiled and self.runs == RUNS and self.deterministic


class ReferenceEvaluation(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    kind: Literal["reference"] = "reference"
    pass_bar_version: Literal[1] = PASS_BAR_VERSION
    cases_version: Literal[1] = CASES_VERSION
    case_set: CaseSet
    source_kind: str
    trace_id: str
    started_at: datetime
    results: tuple[ReferenceResult, ...]

    @property
    def passed(self) -> bool:
        return all(result.passed for result in self.results)


def evaluate_reference(
    url: str,
    password: str | None,
    work: Path,
    *,
    case_set: CaseSet = "development",
    schema: str = "public",
) -> ReferenceEvaluation:
    """Register the Northwind at `url` in memory, then compile and run each reference Intent
    twice. Results, exports and reports go under `work`, which must not exist yet."""
    work.mkdir(parents=True)
    cases = load_cases(case_set)
    adapters = sa.in_memory()
    source = sa.add_source(adapters, name=cases.source, url=url)
    sa.take_snapshot(adapters, source, password)
    sources = SchemaArchaeologistSources(adapters)
    store = InMemoryIntentStore()
    trace_id = uuid.uuid4().hex
    started_at = datetime.now(UTC)
    results = tuple(
        _reference_result(store, sources, password, case, cases, schema, work, trace_id)
        for case in cases.cases
        if case.expect == "compile"
    )
    return ReferenceEvaluation(
        case_set=case_set,
        source_kind=source.kind.value,
        trace_id=trace_id,
        started_at=started_at,
        results=results,
    )


def _reference_result(
    store: IntentStore,
    sources: Sources,
    password: str | None,
    case: Case,
    cases: CaseFile,
    schema: str,
    work: Path,
    trace_id: str,
) -> ReferenceResult:
    started = time.perf_counter()
    attempt = compile_intent(
        store, sources, _reference(case, cases, schema), origin="file", trace_id=trace_id
    )
    if attempt.plan is None:
        return ReferenceResult(
            id=case.id,
            compiled=False,
            issues=tuple(i.code for i in attempt.issues),
            seconds=time.perf_counter() - started,
        )
    if attempt.plan.approval_needed:
        approve_plan(store, attempt.id, approved_by="evaluation", trace_id=trace_id)
    hashes = []
    failure = None
    rows = None
    for number in range(1, RUNS + 1):
        try:
            run, _ = run_plan(
                store,
                sources,
                runner,
                attempt.id,
                password=password,
                out=work / "exports" / case.id / str(number),
                runs_root=work / "runs",
                limits=Limits(),
                render_report=render_table,
                trace_id=trace_id,
            )
        except IntentRefusedError as refused:
            failure = refused.issues[0].code
            break
        if run.outcome == "failed":
            failure = run.failure_class
            break
        hashes.append(run.result_sha256)
        rows = run.result_rows
    return ReferenceResult(
        id=case.id,
        compiled=True,
        runs=len(hashes),
        failure=failure,
        deterministic=len(hashes) == RUNS and len(set(hashes)) == 1,
        result_rows=rows,
        result_sha256=hashes[0] if hashes else None,
        seconds=time.perf_counter() - started,
    )
