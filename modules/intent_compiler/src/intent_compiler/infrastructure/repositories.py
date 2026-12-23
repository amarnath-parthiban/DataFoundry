"""The IntentStore in PostgreSQL (migration 0010) and in memory, for tests and evaluation."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, select

from intent_compiler.application.records import (
    RECORD_SCHEMA_VERSION,
    Approval,
    IntentRecord,
    ModelInvocation,
    PlanAttempt,
    PlanRun,
    PlanRunEvent,
)
from intent_compiler.compiler.plan import Plan
from intent_compiler.infrastructure.tables import (
    intent,
    intent_approval,
    intent_model_invocation,
    intent_plan,
    plan_run,
    plan_run_event,
)
from intent_compiler.ir.issues import Issue
from intent_compiler.ir.model import Intent


class PostgresIntentStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add_intent(self, record: IntentRecord) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                intent.insert().values(
                    id=record.id,
                    intent_hash=record.intent_hash,
                    document=record.intent.model_dump(mode="json"),
                    origin=record.origin,
                    data_source=record.source,
                    request=record.request,
                    created_at=record.created_at,
                )
            )

    def intent(self, intent_id: UUID) -> IntentRecord | None:
        with self._engine.connect() as connection:
            row = connection.execute(select(intent).where(intent.c.id == intent_id)).first()
        if row is None:
            return None
        return IntentRecord(
            id=row.id,
            intent_hash=row.intent_hash,
            intent=Intent.model_validate(row.document),
            origin=row.origin,
            source=row.data_source,
            request=row.request,
            created_at=row.created_at,
        )

    def add_attempt(self, attempt: PlanAttempt) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                intent_plan.insert().values(
                    id=attempt.id,
                    intent_id=attempt.intent_id,
                    trace_id=attempt.trace_id,
                    snapshot_id=attempt.snapshot_id,
                    outcome=attempt.outcome,
                    validation={
                        "schema_version": RECORD_SCHEMA_VERSION,
                        "issues": [i.model_dump(mode="json") for i in attempt.issues],
                    },
                    plan=attempt.plan.model_dump(mode="json") if attempt.plan else None,
                    plan_hash=attempt.plan_hash,
                    approval_needed=attempt.plan.approval_needed if attempt.plan else None,
                    compiler_version=attempt.plan.compiler_version if attempt.plan else None,
                    compiled_at=attempt.compiled_at,
                )
            )

    def attempt(self, plan_id: UUID) -> PlanAttempt | None:
        with self._engine.connect() as connection:
            row = connection.execute(select(intent_plan).where(intent_plan.c.id == plan_id)).first()
        return None if row is None else _attempt(row._asdict())

    def attempts(self) -> tuple[PlanAttempt, ...]:
        query = select(intent_plan).order_by(intent_plan.c.compiled_at.desc(), intent_plan.c.id)
        with self._engine.connect() as connection:
            return tuple(_attempt(row._asdict()) for row in connection.execute(query))

    def add_approval(self, approval: Approval) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                intent_approval.insert().values(
                    id=approval.id,
                    intent_plan_id=approval.plan_id,
                    plan_hash=approval.plan_hash,
                    approved_by=approval.approved_by,
                    approved_at=approval.approved_at,
                )
            )

    def approvals(self, plan_id: UUID) -> tuple[Approval, ...]:
        query = (
            select(intent_approval)
            .where(intent_approval.c.intent_plan_id == plan_id)
            .order_by(intent_approval.c.approved_at, intent_approval.c.id)
        )
        with self._engine.connect() as connection:
            rows = connection.execute(query).all()
        return tuple(
            Approval(
                id=r.id,
                plan_id=r.intent_plan_id,
                plan_hash=r.plan_hash,
                approved_by=r.approved_by,
                approved_at=r.approved_at,
            )
            for r in rows
        )

    def add_invocation(self, invocation: ModelInvocation) -> None:
        with self._engine.begin() as connection:
            connection.execute(intent_model_invocation.insert().values(**invocation.model_dump()))

    def add_run(self, run: PlanRun, events: Sequence[PlanRunEvent]) -> None:
        with self._engine.begin() as connection:
            connection.execute(plan_run.insert().values(**_run_row(run)))
            if events:
                connection.execute(
                    plan_run_event.insert(),
                    [{**e.model_dump(mode="python"), "payload": _payload(e)} for e in events],
                )

    def run(self, run_id: UUID) -> PlanRun | None:
        with self._engine.connect() as connection:
            row = connection.execute(select(plan_run).where(plan_run.c.id == run_id)).first()
        return None if row is None else _run(row._asdict())

    def runs(self) -> tuple[PlanRun, ...]:
        query = select(plan_run).order_by(plan_run.c.started_at.desc(), plan_run.c.id)
        with self._engine.connect() as connection:
            return tuple(_run(row._asdict()) for row in connection.execute(query))

    def events(self, run_id: UUID) -> tuple[PlanRunEvent, ...]:
        query = (
            select(plan_run_event)
            .where(plan_run_event.c.plan_run_id == run_id)
            .order_by(plan_run_event.c.position)
        )
        with self._engine.connect() as connection:
            rows = connection.execute(query).all()
        return tuple(
            PlanRunEvent(
                plan_run_id=r.plan_run_id,
                position=r.position,
                name=r.name,
                at=r.at,
                payload={k: v for k, v in r.payload.items() if k != "schema_version"},
            )
            for r in rows
        )


def _payload(event: PlanRunEvent) -> dict[str, Any]:
    return {"schema_version": RECORD_SCHEMA_VERSION, **event.payload}


def _run_row(run: PlanRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "intent_plan_id": run.plan_id,
        "intent_approval_id": run.approval_id,
        "trace_id": run.trace_id,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "outcome": run.outcome,
        "failed_step": run.failed_step,
        "failure_class": run.failure_class,
        "check_rule": run.check_rule,
        "check_count": run.check_count,
        "limits": {"schema_version": RECORD_SCHEMA_VERSION, **run.limits},
        "result": {
            "schema_version": RECORD_SCHEMA_VERSION,
            "columns": list(run.result_columns),
            "rows": run.result_rows,
            "sha256": run.result_sha256,
            # No column of its own; it is part of what made this result.
            "code_commit": run.code_commit,
        },
        "run_folder": run.run_folder,
        "exports": {"schema_version": RECORD_SCHEMA_VERSION, "folders": list(run.exports)},
    }


def _attempt(row: dict[str, Any]) -> PlanAttempt:
    return PlanAttempt(
        id=row["id"],
        intent_id=row["intent_id"],
        trace_id=row["trace_id"],
        snapshot_id=row["snapshot_id"],
        outcome=row["outcome"],
        issues=tuple(Issue.model_validate(i) for i in row["validation"]["issues"]),
        plan=Plan.model_validate(row["plan"]) if row["plan"] is not None else None,
        plan_hash=row["plan_hash"],
        compiled_at=row["compiled_at"],
    )


def _run(row: dict[str, Any]) -> PlanRun:
    return PlanRun(
        id=row["id"],
        plan_id=row["intent_plan_id"],
        approval_id=row["intent_approval_id"],
        trace_id=row["trace_id"],
        code_commit=row["result"].get("code_commit"),
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        outcome=row["outcome"],
        failed_step=row["failed_step"],
        failure_class=row["failure_class"],
        check_rule=row["check_rule"],
        check_count=row["check_count"],
        limits={k: v for k, v in row["limits"].items() if k != "schema_version"},
        result_columns=tuple(row["result"]["columns"]),
        result_rows=row["result"]["rows"],
        result_sha256=row["result"]["sha256"],
        run_folder=row["run_folder"],
        exports=tuple(row["exports"]["folders"]),
    )


class InMemoryIntentStore:
    def __init__(self) -> None:
        self._intents: dict[UUID, IntentRecord] = {}
        self._attempts: dict[UUID, PlanAttempt] = {}
        self._approvals: list[Approval] = []
        self.invocations: list[ModelInvocation] = []
        self._runs: dict[UUID, PlanRun] = {}
        self._events: dict[UUID, tuple[PlanRunEvent, ...]] = {}

    def add_intent(self, record: IntentRecord) -> None:
        self._intents[record.id] = record

    def intent(self, intent_id: UUID) -> IntentRecord | None:
        return self._intents.get(intent_id)

    def add_attempt(self, attempt: PlanAttempt) -> None:
        self._attempts[attempt.id] = attempt

    def attempt(self, plan_id: UUID) -> PlanAttempt | None:
        return self._attempts.get(plan_id)

    def attempts(self) -> tuple[PlanAttempt, ...]:
        found = sorted(self._attempts.values(), key=lambda a: a.id)
        return tuple(sorted(found, key=lambda a: a.compiled_at, reverse=True))

    def add_approval(self, approval: Approval) -> None:
        self._approvals.append(approval)

    def approvals(self, plan_id: UUID) -> tuple[Approval, ...]:
        return tuple(a for a in self._approvals if a.plan_id == plan_id)

    def add_invocation(self, invocation: ModelInvocation) -> None:
        self.invocations.append(invocation)

    def add_run(self, run: PlanRun, events: Sequence[PlanRunEvent]) -> None:
        self._runs[run.id] = run
        self._events[run.id] = tuple(events)

    def run(self, run_id: UUID) -> PlanRun | None:
        return self._runs.get(run_id)

    def runs(self) -> tuple[PlanRun, ...]:
        found = sorted(self._runs.values(), key=lambda r: r.id)
        return tuple(sorted(found, key=lambda r: r.started_at, reverse=True))

    def events(self, run_id: UUID) -> tuple[PlanRunEvent, ...]:
        return self._events.get(run_id, ())
