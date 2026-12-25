"""PostgreSQL and in-memory repositories. None offers update or delete (rule 10)."""

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, func, select

from pipeline_autopsy.anomaly_detection.detectors import FailureClass
from pipeline_autopsy.application.ports import (
    Investigation,
    ModelInvocation,
    Narration,
    RecoveryPlan,
    StoredWorkflowRun,
    SuspectVerdict,
)
from pipeline_autopsy.infrastructure.tables import (
    execution_event,
    investigation,
    model_invocation,
    narration,
    recovery_plan,
    suspect_verdict,
    workflow_run,
)
from pipeline_autopsy.ingestion.openlineage import RunEvent

# Each run with its Workflow's job name, read from its first event as `RunEvent.workflow_job`
# does. Not a column, so runs stored before it mattered need no migration.
_FIRST_EVENT = execution_event.c.event
_JOB_NAME = func.coalesce(
    _FIRST_EVENT["run"]["facets"]["parent"]["job"]["name"].astext,
    _FIRST_EVENT["job"]["name"].astext,
)
_RUNS = select(workflow_run, _JOB_NAME.label("job_name")).join(
    execution_event,
    (execution_event.c.workflow_run_id == workflow_run.c.id) & (execution_event.c.position == 0),
)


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
            connection.execute(workflow_run.insert().values(**run.model_dump(exclude={"job_name"})))
            connection.execute(execution_event.insert(), rows)

    def get(self, run_id: UUID) -> StoredWorkflowRun | None:
        return self._one(workflow_run.c.id == run_id)

    def find(self, namespace: str, openlineage_run_id: UUID) -> StoredWorkflowRun | None:
        return self._one(
            (workflow_run.c.namespace == namespace)
            & (workflow_run.c.openlineage_run_id == openlineage_run_id)
        )

    def history(
        self, namespace: str, job_name: str, before: datetime
    ) -> tuple[StoredWorkflowRun, ...]:
        query = _RUNS.where(
            (workflow_run.c.namespace == namespace)
            & (job_name == _JOB_NAME)
            & (workflow_run.c.state == "COMPLETE")
            & (workflow_run.c.started_at < before)
        ).order_by(workflow_run.c.started_at)
        with self._engine.connect() as connection:
            rows = connection.execute(query).mappings().all()
        return tuple(StoredWorkflowRun.model_validate(dict(row)) for row in rows)

    def events(self, run_id: UUID) -> tuple[RunEvent, ...]:
        query = (
            select(execution_event.c.event)
            .where(execution_event.c.workflow_run_id == run_id)
            .order_by(execution_event.c.position)
        )
        with self._engine.connect() as connection:
            return tuple(RunEvent.model_validate(row) for row in connection.scalars(query))

    def runs(self, namespace: str) -> tuple[StoredWorkflowRun, ...]:
        query = _RUNS.where(workflow_run.c.namespace == namespace).order_by(
            workflow_run.c.started_at, workflow_run.c.id
        )
        with self._engine.connect() as connection:
            rows = connection.execute(query).mappings().all()
        return tuple(StoredWorkflowRun.model_validate(dict(row)) for row in rows)

    def _one(self, condition: Any) -> StoredWorkflowRun | None:
        with self._engine.connect() as connection:
            row = connection.execute(_RUNS.where(condition)).mappings().first()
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

    def history(
        self, namespace: str, job_name: str, before: datetime
    ) -> tuple[StoredWorkflowRun, ...]:
        earlier = [
            run
            for run in self._runs.values()
            if (run.namespace, run.job_name) == (namespace, job_name)
            and run.state == "COMPLETE"
            and run.started_at < before
        ]
        return tuple(sorted(earlier, key=lambda run: run.started_at))

    def events(self, run_id: UUID) -> tuple[RunEvent, ...]:
        return self._events.get(run_id, ())

    def runs(self, namespace: str) -> tuple[StoredWorkflowRun, ...]:
        found = [run for run in self._runs.values() if run.namespace == namespace]
        return tuple(sorted(found, key=lambda run: (run.started_at, run.id)))


RESULTS_SCHEMA_VERSION = 1
_IDS_PER_QUERY = 10_000


def _investigation_row(found: Investigation) -> dict[str, Any]:
    return {
        "id": found.id,
        "workflow_run_id": found.workflow_run_id,
        "healthy_run_ids": [str(run_id) for run_id in found.healthy_run_ids],
        "created_at": found.created_at,
        "trace_id": found.trace_id,
        "algorithm_version": found.algorithm_version,
        "config": found.config.model_dump(mode="json"),
        "results": {
            "schema_version": RESULTS_SCHEMA_VERSION,
            "suspects": [suspect.model_dump(mode="json") for suspect in found.suspects],
            "blind": None if found.blind is None else list(found.blind),
            "code_commit": found.code_commit,
            "baseline": None if found.baseline is None else found.baseline.model_dump(mode="json"),
        },
    }


def _investigation(row: dict[str, Any]) -> Investigation:
    results = row["results"]
    if results.get("schema_version") != RESULTS_SCHEMA_VERSION:
        raise ValueError(
            f"Investigation {row['id']} has results schema version "
            f"{results.get('schema_version')}; this version reads {RESULTS_SCHEMA_VERSION}."
        )
    fields = {key: value for key, value in row.items() if key != "results"}
    return Investigation.model_validate(
        {
            **fields,
            "suspects": results["suspects"],
            "blind": results.get("blind"),
            "code_commit": results.get("code_commit"),
            "baseline": results.get("baseline"),
        }
    )


class PostgresInvestigationRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, found: Investigation) -> None:
        with self._engine.begin() as connection:
            connection.execute(investigation.insert().values(**_investigation_row(found)))

    def get(self, investigation_id: UUID) -> Investigation | None:
        query = select(investigation).where(investigation.c.id == investigation_id)
        with self._engine.connect() as connection:
            row = connection.execute(query).mappings().first()
        return None if row is None else _investigation(dict(row))

    def for_workflow_runs(self, run_ids: Sequence[UUID]) -> tuple[Investigation, ...]:
        if not run_ids:
            return ()
        found: list[Investigation] = []
        with self._engine.connect() as connection:
            # One bound parameter per id; PostgreSQL takes at most 65,535 in a statement.
            for start in range(0, len(run_ids), _IDS_PER_QUERY):
                chunk = run_ids[start : start + _IDS_PER_QUERY]
                query = select(investigation).where(investigation.c.workflow_run_id.in_(chunk))
                rows = connection.execute(query).mappings().all()
                found.extend(_investigation(dict(row)) for row in rows)
        return tuple(found)

    def list(self) -> tuple[Investigation, ...]:
        query = select(investigation).order_by(
            investigation.c.created_at.desc(), investigation.c.id
        )
        with self._engine.connect() as connection:
            rows = connection.execute(query).mappings().all()
        return tuple(_investigation(dict(row)) for row in rows)


class InMemoryInvestigationRepository:
    def __init__(self) -> None:
        # Stored as rows, so a round trip through JSON is tested as the PostgreSQL one is.
        self._rows: dict[UUID, dict[str, Any]] = {}

    def add(self, found: Investigation) -> None:
        if found.id in self._rows:
            raise ValueError(f"Investigation {found.id} already exists.")
        self._rows[found.id] = _investigation_row(found)

    def get(self, investigation_id: UUID) -> Investigation | None:
        row = self._rows.get(investigation_id)
        return None if row is None else _investigation(row)

    def for_workflow_runs(self, run_ids: Sequence[UUID]) -> tuple[Investigation, ...]:
        wanted = set(run_ids)
        return tuple(
            _investigation(row) for row in self._rows.values() if row["workflow_run_id"] in wanted
        )

    def list(self) -> tuple[Investigation, ...]:
        found = sorted(self._rows.values(), key=lambda row: str(row["id"]))
        found.sort(key=lambda row: row["created_at"], reverse=True)  # stable: ties by id
        return tuple(_investigation(row) for row in found)


def _narration_row(found: Narration) -> dict[str, Any]:
    statements = found.model_dump(mode="json", include={"statements"})  # JSONB
    return {**found.model_dump(exclude={"statements"}), **statements}


class PostgresNarrationRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, invocation: ModelInvocation, found: Narration) -> None:
        with self._engine.begin() as connection:
            connection.execute(model_invocation.insert().values(**invocation.model_dump()))
            connection.execute(narration.insert().values(**_narration_row(found)))

    def get(self, narration_id: UUID) -> Narration | None:
        query = select(narration).where(narration.c.id == narration_id)
        with self._engine.connect() as connection:
            row = connection.execute(query).mappings().first()
        return None if row is None else Narration.model_validate(dict(row))

    def invocation(self, invocation_id: UUID) -> ModelInvocation | None:
        query = select(model_invocation).where(model_invocation.c.id == invocation_id)
        with self._engine.connect() as connection:
            row = connection.execute(query).mappings().first()
        return None if row is None else ModelInvocation.model_validate(dict(row))


class InMemoryNarrationRepository:
    def __init__(self) -> None:
        self._narrations: dict[UUID, dict[str, Any]] = {}
        self._invocations: dict[UUID, ModelInvocation] = {}

    def add(self, invocation: ModelInvocation, found: Narration) -> None:
        if found.id in self._narrations or invocation.id in self._invocations:
            raise ValueError(f"Narration {found.id} or its invocation already exists.")
        self._invocations[invocation.id] = invocation
        self._narrations[found.id] = found.model_dump(mode="json")  # a JSON round trip, as in SQL

    def get(self, narration_id: UUID) -> Narration | None:
        row = self._narrations.get(narration_id)
        return None if row is None else Narration.model_validate(row)

    def invocation(self, invocation_id: UUID) -> ModelInvocation | None:
        return self._invocations.get(invocation_id)


class PostgresSuspectVerdictRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, verdict: SuspectVerdict) -> None:
        with self._engine.begin() as connection:
            connection.execute(suspect_verdict.insert().values(**verdict.model_dump()))

    def for_investigation(self, investigation_id: UUID) -> tuple[SuspectVerdict, ...]:
        return self._select(suspect_verdict.c.investigation_id == investigation_id)

    def for_subject(
        self, namespace: str, node: str, failure_class: FailureClass | None
    ) -> tuple[SuspectVerdict, ...]:
        return self._select(
            (suspect_verdict.c.namespace == namespace)
            & (suspect_verdict.c.node == node)
            & suspect_verdict.c.failure_class.is_not_distinct_from(failure_class)
        )

    def _select(self, condition: Any) -> tuple[SuspectVerdict, ...]:
        query = (
            select(suspect_verdict)
            .where(condition)
            .order_by(suspect_verdict.c.decided_at, suspect_verdict.c.id)
        )
        with self._engine.connect() as connection:
            rows = connection.execute(query).mappings().all()
        return tuple(SuspectVerdict.model_validate(dict(row)) for row in rows)


class InMemorySuspectVerdictRepository:
    def __init__(self) -> None:
        self._verdicts: list[SuspectVerdict] = []

    def add(self, verdict: SuspectVerdict) -> None:
        if any(stored.id == verdict.id for stored in self._verdicts):
            raise ValueError(f"SuspectVerdict {verdict.id} already exists.")
        self._verdicts.append(verdict)

    def for_investigation(self, investigation_id: UUID) -> tuple[SuspectVerdict, ...]:
        return self._sorted(v for v in self._verdicts if v.investigation_id == investigation_id)

    def for_subject(
        self, namespace: str, node: str, failure_class: FailureClass | None
    ) -> tuple[SuspectVerdict, ...]:
        subject = (namespace, node, failure_class)
        return self._sorted(
            v for v in self._verdicts if (v.namespace, v.node, v.failure_class) == subject
        )

    @staticmethod
    def _sorted(verdicts: Iterable[SuspectVerdict]) -> tuple[SuspectVerdict, ...]:
        return tuple(sorted(verdicts, key=lambda v: (v.decided_at, str(v.id))))


def _recovery_plan_row(plan: RecoveryPlan) -> dict[str, Any]:
    steps = plan.model_dump(mode="json", include={"steps"})  # JSONB
    return {**plan.model_dump(exclude={"steps", "checked"}), **steps}


class PostgresRecoveryPlanRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, plan: RecoveryPlan) -> None:
        with self._engine.begin() as connection:
            connection.execute(recovery_plan.insert().values(**_recovery_plan_row(plan)))

    def for_investigation(self, investigation_id: UUID) -> tuple[RecoveryPlan, ...]:
        query = (
            select(recovery_plan)
            .where(recovery_plan.c.investigation_id == investigation_id)
            .order_by(recovery_plan.c.created_at, recovery_plan.c.id)
        )
        with self._engine.connect() as connection:
            rows = connection.execute(query).mappings().all()
        return tuple(RecoveryPlan.model_validate(dict(row)) for row in rows)


class InMemoryRecoveryPlanRepository:
    def __init__(self) -> None:
        # Stored as rows, so a round trip through JSON is tested as the PostgreSQL one is.
        self._rows: dict[UUID, dict[str, Any]] = {}

    def add(self, plan: RecoveryPlan) -> None:
        if plan.id in self._rows:
            raise ValueError(f"RecoveryPlan {plan.id} already exists.")
        self._rows[plan.id] = _recovery_plan_row(plan)

    def for_investigation(self, investigation_id: UUID) -> tuple[RecoveryPlan, ...]:
        found = [row for row in self._rows.values() if row["investigation_id"] == investigation_id]
        found.sort(key=lambda row: (row["created_at"], str(row["id"])))
        return tuple(RecoveryPlan.model_validate(row) for row in found)
