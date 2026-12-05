"""PostgreSQL and in-memory repositories. None offers update or delete (rule 10)."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, select

from pipeline_autopsy.application.ports import StoredWorkflowRun
from pipeline_autopsy.infrastructure.tables import execution_event, workflow_run
from pipeline_autopsy.ingestion.openlineage import RunEvent


class PostgresWorkflowRunRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(
        self, run: StoredWorkflowRun, events: Sequence[RunEvent], raw: Sequence[dict[str, Any]]
    ) -> None:
        rows = [
            {
                "id": event.event_id,
                "workflow_run_id": run.id,
                "position": position,
                "event_time": event.eventTime,
                "event": as_received,
            }
            for position, (event, as_received) in enumerate(zip(events, raw, strict=True))
        ]
        with self._engine.begin() as connection:
            connection.execute(workflow_run.insert().values(**run.model_dump()))
            connection.execute(execution_event.insert(), rows)

    def get(self, run_id: UUID) -> StoredWorkflowRun | None:
        return self._one(workflow_run.c.id == run_id)

    def find(self, namespace: str, openlineage_run_id: UUID) -> StoredWorkflowRun | None:
        return self._one(
            (workflow_run.c.namespace == namespace)
            & (workflow_run.c.openlineage_run_id == openlineage_run_id)
        )

    def events(self, run_id: UUID) -> tuple[RunEvent, ...]:
        query = (
            select(execution_event.c.event)
            .where(execution_event.c.workflow_run_id == run_id)
            .order_by(execution_event.c.position)
        )
        with self._engine.connect() as connection:
            return tuple(RunEvent.model_validate(row) for row in connection.scalars(query))

    def _one(self, condition: Any) -> StoredWorkflowRun | None:
        with self._engine.connect() as connection:
            row = connection.execute(select(workflow_run).where(condition)).mappings().first()
        return None if row is None else StoredWorkflowRun.model_validate(dict(row))


class InMemoryWorkflowRunRepository:
    def __init__(self) -> None:
        self._runs: dict[UUID, StoredWorkflowRun] = {}
        self._events: dict[UUID, tuple[RunEvent, ...]] = {}

    def add(
        self, run: StoredWorkflowRun, events: Sequence[RunEvent], raw: Sequence[dict[str, Any]]
    ) -> None:
        if run.id in self._runs or self.find(run.namespace, run.openlineage_run_id):
            raise ValueError(f"WorkflowRun {run.id} already exists.")
        if len(raw) != len(events):
            raise ValueError("Every event needs its raw form.")
        # Rebuilt from what was received, as the PostgreSQL repository does.
        self._events[run.id] = tuple(RunEvent.model_validate(event) for event in raw)
        self._runs[run.id] = run

    def get(self, run_id: UUID) -> StoredWorkflowRun | None:
        return self._runs.get(run_id)

    def find(self, namespace: str, openlineage_run_id: UUID) -> StoredWorkflowRun | None:
        for run in self._runs.values():
            if (run.namespace, run.openlineage_run_id) == (namespace, openlineage_run_id):
                return run
        return None

    def events(self, run_id: UUID) -> tuple[RunEvent, ...]:
        return self._events.get(run_id, ())
