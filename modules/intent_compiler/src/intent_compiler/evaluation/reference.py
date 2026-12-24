"""Ticket 409's ceiling: each reference Intent through the deterministic path, with no model.

Every reference must compile, run and give the same result hash on a second run. This is pass
bar version 1's ceiling criterion; the front end's scores are measured against these results.
"""

import time
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal
from uuid import UUID

import duckdb
from pydantic import BaseModel, ConfigDict

from intent_compiler.application.ports import IntentStore, Sources
from intent_compiler.application.records import PlanRun
from intent_compiler.application.use_cases import approve_plan, compile_intent, run_plan
from intent_compiler.evaluation.cases import Case, CaseFile, CaseSet, CasesVersion, load_cases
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
# A result row as matched: numbers as floats rounded to 6 places, column names ignored (409).
Rows = Counter[tuple[object, ...]]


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
    cases_version: CasesVersion
    case_set: CaseSet
    source_kind: str
    trace_id: str
    # As on PlanRun; None in records from before it was kept.
    code_commit: str | None = None
    started_at: datetime
    results: tuple[ReferenceResult, ...]

    @property
    def passed(self) -> bool:
        return all(result.passed for result in self.results)


@dataclass(frozen=True)
class Setting:
    """Where an evaluation runs: its database registered in memory, and a folder for its runs."""

    cases: CaseFile
    sources: Sources
    store: IntentStore
    password: str | None
    schema: str
    source_kind: str
    work: Path
    trace_id: str
    code_commit: str | None


def setting(
    url: str,
    password: str | None,
    work: Path,
    case_set: CaseSet,
    schema: str,
    code_commit: str | None,
) -> Setting:
    work.mkdir(parents=True)
    cases = load_cases(case_set)
    adapters = sa.in_memory()
    source = sa.add_source(adapters, name=cases.source, url=url)
    sa.take_snapshot(adapters, source, password)
    return Setting(
        cases=cases,
        sources=SchemaArchaeologistSources(adapters),
        store=InMemoryIntentStore(),
        password=password,
        schema=schema,
        source_kind=source.kind.value,
        work=work,
        trace_id=uuid.uuid4().hex,
        code_commit=code_commit,
    )


def evaluate_reference(
    url: str,
    password: str | None,
    work: Path,
    *,
    case_set: CaseSet = "development",
    schema: str = "public",
    code_commit: str | None = None,
) -> ReferenceEvaluation:
    """Register the database at `url` in memory, then compile and run each reference Intent
    twice. Results, exports and reports go under `work`, which must not exist yet."""
    where = setting(url, password, work, case_set, schema, code_commit)
    started_at = datetime.now(UTC)
    results = tuple(
        reference_result(where, case)[0] for case in where.cases.cases if case.expect == "compile"
    )
    return ReferenceEvaluation(
        case_set=case_set,
        cases_version=where.cases.version,
        source_kind=where.source_kind,
        trace_id=where.trace_id,
        code_commit=where.code_commit,
        started_at=started_at,
        results=results,
    )


def reference_result(where: Setting, case: Case) -> tuple[ReferenceResult, Rows | None]:
    """The case's reference compiled and run twice, and its result rows to match against."""
    started = time.perf_counter()
    attempt = compile_intent(
        where.store,
        where.sources,
        _reference(case, where.cases, where.schema),
        origin="file",
        trace_id=where.trace_id,
    )
    if attempt.plan is None:
        refused = ReferenceResult(
            id=case.id,
            compiled=False,
            issues=tuple(i.code for i in attempt.issues),
            seconds=time.perf_counter() - started,
        )
        return refused, None
    if attempt.plan.approval_needed:
        approve_plan(where.store, attempt.id, approved_by="evaluation", trace_id=where.trace_id)
    runs, failure = run_twice(where, attempt.id, f"reference-{case.id}")
    hashes = [run.result_sha256 for run in runs]
    result = ReferenceResult(
        id=case.id,
        compiled=True,
        runs=len(runs),
        failure=failure,
        deterministic=len(runs) == RUNS and len(set(hashes)) == 1,
        result_rows=runs[0].result_rows if runs else None,
        result_sha256=hashes[0] if hashes else None,
        seconds=time.perf_counter() - started,
    )
    return result, result_rows(runs[0]) if runs and result.passed else None


def run_twice(where: Setting, plan_id: UUID, label: str) -> tuple[list[PlanRun], str | None]:
    """The approved Plan run RUNS times, each with exports in a new folder under `work/out`;
    stops at the first refusal or failure and names its code or class."""
    runs: list[PlanRun] = []
    for number in range(1, RUNS + 1):
        try:
            run, _ = run_plan(
                where.store,
                where.sources,
                runner,
                plan_id,
                password=where.password,
                out=where.work / "out" / label / str(number),
                runs_root=where.work / "runs",
                limits=Limits(),
                render_report=render_table,
                trace_id=where.trace_id,
            )
        except IntentRefusedError as refused:
            return runs, refused.issues[0].code
        if run.outcome == "failed":
            return runs, run.failure_class
        runs.append(run)
    return runs, None


def result_rows(run: PlanRun) -> Rows | None:
    """The run's result as a multiset of rows in column order, or None if it has none."""
    path = Path(run.run_folder) / "result.parquet"
    if not run.result_columns or not path.exists():
        return None
    with duckdb.connect() as connection:
        rows = connection.execute("SELECT * FROM read_parquet(?)", [str(path)]).fetchall()
    return Counter(tuple(matched_value(value) for value in row) for row in rows)


def matched_value(value: object) -> object:
    """A value as rows are matched: numbers as floats to 6 places."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float | Decimal):
        return round(float(value), 6)
    return value
