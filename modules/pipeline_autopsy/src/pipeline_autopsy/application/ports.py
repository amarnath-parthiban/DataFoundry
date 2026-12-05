"""The ports the use cases store through. Repositories offer no update or delete (rule 10)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from pipeline_autopsy.ingestion.openlineage import RunEvent


class StoredWorkflowRun(BaseModel):
    """A WorkflowRun as ingested (ticket 209). Its job runs and LineageEdges are not stored:
    they are recomputed from its ExecutionEvents."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    namespace: str  # the Workflow
    openlineage_run_id: UUID
    state: str  # the WorkflowRun's own terminal event type, or "unfinished"
    started_at: datetime  # its earliest eventTime
    sha256: str  # of the ingested file
    duplicates: int
    event_count: int
    ingested_at: datetime
    trace_id: str


class WorkflowRunRepository(Protocol):
    def add(
        self, run: StoredWorkflowRun, events: Sequence[RunEvent], raw: Sequence[dict[str, Any]]
    ) -> None:
        """The run and its events, in `eventTime` order, `raw` as received; all or nothing."""
        ...

    def get(self, run_id: UUID) -> StoredWorkflowRun | None: ...

    def find(self, namespace: str, openlineage_run_id: UUID) -> StoredWorkflowRun | None: ...

    def events(self, run_id: UUID) -> tuple[RunEvent, ...]:
        """The stored ExecutionEvents, in `eventTime` order."""
        ...


@dataclass(frozen=True)
class Store:
    """Pipeline Autopsy's app state."""

    workflow_runs: WorkflowRunRepository
