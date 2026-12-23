"""What Intent Compiler stores (ticket 410). Every record is written once and never changed.

Never stored: rows read from a source or computed from them, credentials, DuckDB's messages,
and a model's raw answer when it was valid.
"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from intent_compiler.compiler.plan import Plan
from intent_compiler.ir.issues import Issue
from intent_compiler.ir.model import Intent
from intent_compiler.runtime.outcome import FailureClass
from intent_compiler.validation.passes import Origin

RECORD_SCHEMA_VERSION: Literal[1] = 1
# A model's answer is kept only when it failed validation, and only this much of it (ticket 410).
MAX_RAW_ANSWER = 16 * 1024


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class IntentRecord(_Frozen):
    id: UUID
    intent_hash: str
    intent: Intent
    origin: Origin
    source: str
    # The person's words, when the Intent came from a Request; never logged.
    request: str | None = None
    created_at: datetime


class PlanAttempt(_Frozen):
    """One compile: a Plan, or the refusal with the issues of the pass that failed."""

    id: UUID
    intent_id: UUID
    trace_id: str
    snapshot_id: str | None
    outcome: Literal["planned", "refused"]
    issues: tuple[Issue, ...] = ()
    plan: Plan | None = None
    plan_hash: str | None = None
    compiled_at: datetime


class Approval(_Frozen):
    id: UUID
    plan_id: UUID
    plan_hash: str
    approved_by: str
    approved_at: datetime


class ModelInvocation(_Frozen):
    """One call to the front end's model (ticket 405)."""

    id: UUID
    trace_id: str
    model: str
    digest: str
    prompt_version: int
    temperature: float
    latency_ms: int
    prompt_tokens: int | None = None
    answer_tokens: int | None = None
    outcome: Literal["intent", "refuse", "failed"]
    failure_class: str | None = None
    reason_class: str | None = None
    # The Intent it produced, if it produced one that parsed.
    intent_id: UUID | None = None
    raw_answer: str | None = Field(default=None, max_length=MAX_RAW_ANSWER)
    invoked_at: datetime


class PlanRun(_Frozen):
    """One execution of a Plan, written once when it ends."""

    id: UUID
    plan_id: UUID
    approval_id: UUID | None
    trace_id: str
    # The Git commit of the code that made this, with "-dirty" after it when that code had
    # uncommitted changes. None outside a checkout, and in records from before it was kept.
    code_commit: str | None = None
    started_at: datetime
    finished_at: datetime
    outcome: Literal["completed", "failed"]
    failed_step: str | None = None
    failure_class: FailureClass | None = None
    check_rule: str | None = None
    check_count: int | None = None
    limits: dict[str, Any]
    result_columns: tuple[str, ...] = ()
    result_rows: int | None = None
    result_sha256: str | None = None
    run_folder: str
    exports: tuple[str, ...] = ()


class PlanRunEvent(_Frozen):
    """An event of a PlanRun, kept apart from Pipeline Autopsy's received ExecutionEvents.
    Ids, hashes, codes, classes, counts and durations only (ticket 410)."""

    plan_run_id: UUID
    position: int
    name: str
    at: datetime
    payload: dict[str, Any] = Field(default_factory=dict)
