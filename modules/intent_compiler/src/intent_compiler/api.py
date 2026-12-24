"""Intent Compiler's public interface. Nothing outside the module imports anything else."""

from pathlib import Path
from uuid import UUID

from sqlalchemy import create_engine

from ai import ModelReply, ModelUnavailableError
from intent_compiler.application.ports import IntentStore, Sources
from intent_compiler.application.records import (
    Approval,
    IntentRecord,
    ModelInvocation,
    PlanAttempt,
    PlanRun,
    PlanRunEvent,
)
from intent_compiler.application.report import (
    PlanReport,
    PlanRunReport,
    plan_lines,
    plan_report,
    run_report,
    step_summary,
)
from intent_compiler.application.request import (
    PROMPT_VERSION,
    RequestModel,
    RequestOutcome,
    RequestPrompt,
    compile_request,
)
from intent_compiler.application.use_cases import approve_plan, compile_intent, planned
from intent_compiler.application.use_cases import run_plan as _run_plan
from intent_compiler.compiler.plan import CompiledStep, Plan
from intent_compiler.evaluation.cases import load_cases
from intent_compiler.evaluation.front_end import (
    Database,
    FrontEndEvaluation,
    evaluate_front_end,
    evaluate_holdout,
)
from intent_compiler.evaluation.reference import ReferenceEvaluation, evaluate_reference
from intent_compiler.evaluation.report import write_evaluation
from intent_compiler.infrastructure.model import request_model
from intent_compiler.infrastructure.report import render_table, write_plan_report, write_run_report
from intent_compiler.infrastructure.repositories import InMemoryIntentStore, PostgresIntentStore
from intent_compiler.infrastructure.sources import SchemaArchaeologistSources
from intent_compiler.infrastructure.tables import metadata
from intent_compiler.ir.issues import IntentRefusedError, Issue
from intent_compiler.ir.model import Intent, intent_hash
from intent_compiler.parser.written_form import load_document, load_yaml
from intent_compiler.runtime.outcome import Limits, Outcome, ReportRenderer
from intent_compiler.runtime.runner import run_plan as _runner

# Where runs write their result and reports by default (ticket 407).
RUNS_ROOT = Path.home() / ".datafoundry" / "intent-runs"

__all__ = [
    "PROMPT_VERSION",
    "RUNS_ROOT",
    "Approval",
    "CompiledStep",
    "Database",
    "FrontEndEvaluation",
    "Intent",
    "IntentRecord",
    "IntentRefusedError",
    "IntentStore",
    "Issue",
    "Limits",
    "ModelInvocation",
    "ModelReply",
    "ModelUnavailableError",
    "Outcome",
    "Plan",
    "PlanAttempt",
    "PlanReport",
    "PlanRun",
    "PlanRunEvent",
    "PlanRunReport",
    "ReferenceEvaluation",
    "RequestModel",
    "RequestOutcome",
    "RequestPrompt",
    "SchemaArchaeologistSources",
    "Sources",
    "approve_plan",
    "compile_intent",
    "compile_request",
    "connect",
    "evaluate_front_end",
    "evaluate_holdout",
    "evaluate_reference",
    "in_memory",
    "intent_hash",
    "load_cases",
    "load_document",
    "load_yaml",
    "metadata",
    "plan_lines",
    "plan_report",
    "planned",
    "render_table",
    "request_model",
    "run",
    "run_report",
    "step_summary",
    "write_evaluation",
    "write_plan_report",
    "write_run_report",
]


def connect(database_url: str) -> IntentStore:
    """Intent Compiler's state in the PostgreSQL app database at `database_url`."""
    # A failed statement's error, which the CLI logs, must not quote a Request or a name.
    return PostgresIntentStore(create_engine(database_url, hide_parameters=True))


def in_memory() -> IntentStore:
    """Intent Compiler's state in memory, for evaluation and tests."""
    return InMemoryIntentStore()


def run(
    store: IntentStore,
    sources: Sources,
    plan_id: UUID,
    *,
    password: str | None,
    trace_id: str,
    code_commit: str | None = None,
    render_report: ReportRenderer = render_table,
    out: Path | None = None,
    runs_root: Path = RUNS_ROOT,
    limits: Limits = Limits(),  # noqa: B008 - frozen
) -> tuple[PlanRun, Outcome]:
    """Run a stored Plan on DuckDB with its source attached read-only (ticket 407)."""
    return _run_plan(
        store,
        sources,
        _runner,
        plan_id,
        password=password,
        out=out,
        runs_root=runs_root,
        limits=limits,
        render_report=render_report,
        trace_id=trace_id,
        code_commit=code_commit,
    )
