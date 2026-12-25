"""The ports the use cases store through. Repositories offer no update or delete (rule 10)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ai import ModelReply
from pipeline_autopsy.anomaly_detection.detectors import FailureClass, InvestigationConfig
from pipeline_autopsy.ingestion.openlineage import RunEvent
from pipeline_autopsy.reconstruction.workflow import NodeId
from pipeline_autopsy.root_cause.narration import NarrationPrompt, NarrationStatement
from pipeline_autopsy.root_cause.ranking import Suspect, above
from pipeline_autopsy.root_cause.recovery import RecoveryStep


class StoredWorkflowRun(BaseModel):
    """A WorkflowRun as ingested (ticket 209). Its job runs and LineageEdges are not stored:
    they are recomputed from its ExecutionEvents."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    # The Workflow: one namespace can hold many, as every DAG of an Airflow shares its own.
    namespace: str
    job_name: str  # not a column: read back from the run's first ExecutionEvent
    openlineage_run_id: UUID
    state: str  # the WorkflowRun's own terminal event type, or "unfinished"
    started_at: datetime  # its earliest eventTime
    sha256: str  # of the ingested file
    duplicates: int
    event_count: int
    ingested_at: datetime
    trace_id: str


class ExcludedRun(BaseModel):
    """An earlier COMPLETE run left out of the healthy runs, and why."""

    model_config = ConfigDict(frozen=True)

    workflow_run_id: UUID
    reason: Literal["accepted_suspect"]  # a person accepted a Suspect of its Investigation
    investigation_id: UUID


class BaselinePolicy(BaseModel):
    """How an Investigation's healthy runs were chosen (roadmap item S4.2)."""

    model_config = ConfigDict(frozen=True)

    window: int = Field(ge=1)  # at most this many runs, the latest ones
    minimum: int = Field(ge=1)
    excluded: tuple[ExcludedRun, ...]  # earliest first; only runs the window would have held
    older: int = Field(ge=0)  # COMPLETE runs from before the window, not looked at


class Investigation(BaseModel):
    """One ranking of a WorkflowRun's lineage nodes against its healthy runs (tickets 205, 210)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    workflow_run_id: UUID
    healthy_run_ids: tuple[UUID, ...]
    created_at: datetime
    trace_id: str
    algorithm_version: str
    # The Git commit of the code that made this, with "-dirty" after it when that code had
    # uncommitted changes. None outside a checkout, and in records from before it was kept.
    code_commit: str | None = None
    config: InvestigationConfig
    suspects: tuple[Suspect, ...]  # every node, ranked, those under the threshold included
    # Failure classes whose detector had nothing to compare (ticket 212); None when stored
    # before this was recorded.
    blind: tuple[FailureClass, ...] | None = None
    # None when stored before this was recorded: every earlier COMPLETE run was compared.
    baseline: BaselinePolicy | None = None

    def counted(self) -> tuple[Suspect, ...]:
        """The Suspects at or above the threshold; none means "no anomaly found"."""
        return tuple(above(self.suspects, self.config))


class ModelInvocation(BaseModel):
    """One call to a language model, kept whether its answer was valid or not (ticket 208)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    created_at: datetime
    trace_id: str
    model: str
    model_digest: str
    prompt_version: str
    temperature: float
    latency_ms: int
    prompt_tokens: int | None
    response_tokens: int | None
    response: str | None  # raw, valid or not; None on a timeout
    valid: bool
    rejection_reason: str | None


class Narration(BaseModel):
    """A plain-language account of an Investigation's top Suspects. Only a valid one is shown
    as an explanation; a rejected one keeps no statements and says why (ticket 208)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    investigation_id: UUID
    model_invocation_id: UUID
    created_at: datetime
    trace_id: str
    valid: bool
    statements: tuple[NarrationStatement, ...]
    rejection_reason: str | None


Decision = Literal["accept", "reject"]


class SuspectVerdict(BaseModel):
    """A person's decision on one Suspect of one Investigation: accept says the node was a
    cause of that failure, reject says it was not (ticket 217). It never changes the
    Investigation or its ranking (rule 10, ADR 0009); the latest on a Suspect counts. It does
    not carry forward: a later Investigation shows it as history, and leaves the judged run out
    of its healthy runs after an accept."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)  # a note stays out of logs

    id: UUID
    investigation_id: UUID
    namespace: str  # the Workflow's, for the history of the same node and class
    node: str
    failure_class: FailureClass | None  # the Suspect's, when the Verdict was recorded
    decision: Decision
    note: str | None = Field(default=None, max_length=2000)
    decided_by: str = Field(min_length=1, max_length=200)
    decided_at: datetime


class RecoveryPlan(BaseModel):
    """Advice on how to recover from one Investigation's top Suspect, read from the record by
    fixed rules (ticket 214). It never changes the Investigation (rule 10), and DataFoundry
    never carries it out (rule 9). With no steps, `no_plan_reason` says why."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    investigation_id: UUID
    created_at: datetime
    trace_id: str
    rules_version: str
    node: NodeId | None  # the top Suspect's; None when no Suspect counts
    failure_class: FailureClass | None
    steps: tuple[RecoveryStep, ...]  # every Job after the Jobs it depends on
    no_plan_reason: str | None
    checked: Literal[False] = False  # nobody checks a plan; the JSON report says so


class NarrationModel(Protocol):
    """A language model that answers a NarrationPrompt with JSON, at temperature 0."""

    temperature: float

    def answer(self, prompt: NarrationPrompt) -> ModelReply:
        """Raises ModelUnavailableError when the model cannot be asked at all; a timeout is
        a reply with no text."""
        ...


class WorkflowRunRepository(Protocol):
    def add(
        self, run: StoredWorkflowRun, events: Sequence[RunEvent], raw: Sequence[dict[str, Any]]
    ) -> None:
        """The run and its events, in `eventTime` order, `raw` as received; all or nothing."""
        ...

    def get(self, run_id: UUID) -> StoredWorkflowRun | None: ...

    def find(self, namespace: str, openlineage_run_id: UUID) -> StoredWorkflowRun | None: ...

    def history(
        self, namespace: str, job_name: str, before: datetime
    ) -> tuple[StoredWorkflowRun, ...]:
        """The Workflow's COMPLETE runs that started before `before`, earliest first."""
        ...

    def events(self, run_id: UUID) -> tuple[RunEvent, ...]:
        """The stored ExecutionEvents, in `eventTime` order."""
        ...

    def runs(self, namespace: str) -> tuple[StoredWorkflowRun, ...]:
        """The namespace's runs of every Workflow, in any state, earliest first."""
        ...


class InvestigationRepository(Protocol):
    def add(self, investigation: Investigation) -> None: ...

    def get(self, investigation_id: UUID) -> Investigation | None: ...

    def for_workflow_runs(self, run_ids: Sequence[UUID]) -> tuple[Investigation, ...]:
        """Every Investigation of these WorkflowRuns, in no particular order."""
        ...

    def list(self) -> tuple[Investigation, ...]:
        """Every Investigation, newest first (issue #210)."""
        ...


class NarrationRepository(Protocol):
    def add(self, invocation: ModelInvocation, narration: Narration) -> None:
        """Both, or neither."""
        ...

    def get(self, narration_id: UUID) -> Narration | None: ...

    def invocation(self, invocation_id: UUID) -> ModelInvocation | None: ...


class SuspectVerdictRepository(Protocol):
    def add(self, verdict: SuspectVerdict) -> None: ...

    def for_investigation(self, investigation_id: UUID) -> tuple[SuspectVerdict, ...]:
        """Its Verdicts, oldest first."""
        ...

    def for_subject(
        self, namespace: str, node: str, failure_class: FailureClass | None
    ) -> tuple[SuspectVerdict, ...]:
        """Every Verdict on this node and failure class in the Workflow, oldest first."""
        ...


class RecoveryPlanRepository(Protocol):
    def add(self, plan: RecoveryPlan) -> None: ...

    def for_investigation(self, investigation_id: UUID) -> tuple[RecoveryPlan, ...]:
        """Its RecoveryPlans, oldest first."""
        ...


@dataclass(frozen=True)
class Store:
    """Pipeline Autopsy's app state."""

    workflow_runs: WorkflowRunRepository
    investigations: InvestigationRepository
    narrations: NarrationRepository
    suspect_verdicts: SuspectVerdictRepository
    recovery_plans: RecoveryPlanRepository
