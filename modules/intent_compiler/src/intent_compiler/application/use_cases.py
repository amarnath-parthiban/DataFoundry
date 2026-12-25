"""Compile, approve and run (tickets 406, 407 and 410).

Every attempt is stored, refused or not. A run of a Plan that needs approval refuses to start
unless an Approval matches the Plan's exact hash; the origin that decides it is recorded by the
path the Intent came in by, never read from the IR.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from intent_compiler.application import events
from intent_compiler.application.ports import IntentStore, Sources
from intent_compiler.application.records import (
    Approval,
    IntentRecord,
    PlanAttempt,
    PlanRun,
    PlanRunEvent,
)
from intent_compiler.compiler.plan import Plan, compile_plan
from intent_compiler.ir.issues import IntentRefusedError
from intent_compiler.ir.model import Export, Intent, Read, intent_hash
from intent_compiler.runtime.outcome import Limits, Outcome, ReportRenderer, Runner
from intent_compiler.validation.passes import Origin, check

logger = logging.getLogger(__name__)
Clock = Callable[[], datetime]


def _now() -> datetime:
    return datetime.now(UTC)


def compile_intent(
    store: IntentStore,
    sources: Sources,
    intent: Intent,
    *,
    origin: Origin,
    trace_id: str,
    request: str | None = None,
    clock: Clock = _now,
) -> PlanAttempt:
    """Check, optimize and compile `intent`, and store the attempt either way. A refusal is
    returned as an attempt with outcome `refused` and its issues; nothing is raised."""
    record = IntentRecord(
        id=uuid4(),
        intent_hash=intent_hash(intent),
        intent=intent,
        origin=origin,
        source=intent.source,
        request=request,
        created_at=clock(),
    )
    store.add_intent(record)
    source = sources.source(intent.source)
    snapshot = source.snapshot_id if source else None
    try:
        plan = compile_plan(check(intent, sources, origin))
    except IntentRefusedError as refused:
        attempt = PlanAttempt(
            id=uuid4(),
            intent_id=record.id,
            trace_id=trace_id,
            snapshot_id=snapshot,
            outcome="refused",
            issues=refused.issues,
            compiled_at=clock(),
        )
        store.add_attempt(attempt)
        codes = sorted({issue.code for issue in refused.issues})
        _emit(events.INTENT_REFUSED, trace_id, plan_id=str(attempt.id), codes=codes)
        return attempt
    attempt = PlanAttempt(
        id=uuid4(),
        intent_id=record.id,
        trace_id=trace_id,
        snapshot_id=snapshot,
        outcome="planned",
        plan=plan,
        plan_hash=plan.plan_hash(),
        compiled_at=clock(),
    )
    store.add_attempt(attempt)
    _emit(
        events.INTENT_COMPILED,
        trace_id,
        plan_id=str(attempt.id),
        plan_hash=attempt.plan_hash,
        steps=len(plan.steps),
        dropped=len(plan.dropped),
        warnings=len(plan.warnings),
        approval_needed=plan.approval_needed,
    )
    return attempt


def planned(store: IntentStore, plan_id: UUID) -> tuple[PlanAttempt, Plan]:
    attempt = store.attempt(plan_id)
    if attempt is None:
        raise LookupError(f"No Plan {plan_id}.")
    if attempt.plan is None:
        raise IntentRefusedError.one(
            "not_planned", "That compile was refused, so there is no Plan to approve or run."
        )
    return attempt, attempt.plan


def approve_plan(
    store: IntentStore, plan_id: UUID, *, approved_by: str, trace_id: str, clock: Clock = _now
) -> Approval:
    attempt, plan = planned(store, plan_id)
    approval = Approval(
        id=uuid4(),
        plan_id=attempt.id,
        plan_hash=plan.plan_hash(),
        approved_by=approved_by,
        approved_at=clock(),
    )
    store.add_approval(approval)
    _emit(
        events.PLAN_APPROVED,
        trace_id,
        plan_id=str(plan_id),
        plan_hash=approval.plan_hash,
        approval_id=str(approval.id),
    )
    return approval


def run_plan(
    store: IntentStore,
    sources: Sources,
    runner: Runner,
    plan_id: UUID,
    *,
    password: str | None,
    out: Path | None,
    runs_root: Path,
    limits: Limits,
    render_report: ReportRenderer,
    trace_id: str,
    code_commit: str | None = None,
    clock: Clock = _now,
) -> tuple[PlanRun, Outcome]:
    """Run a stored Plan. Refuses to start, storing nothing, when its source is marked production
    (issue #185), without a matching Approval when one is needed, or when an export has no `out`
    or its folder exists (ticket 406). A source whose read tables changed since the Plan is a
    failed run, `source_changed` (ticket 407)."""
    attempt, plan = planned(store, plan_id)
    source = sources.source(plan.source)
    if source is not None and source.refusal is not None:
        raise IntentRefusedError.one("production_source", source.refusal)
    approval = _approval(store, attempt, plan)
    _exports_allowed(plan, out)
    run_id = uuid4()
    started = clock()
    log: list[PlanRunEvent] = []

    def record(name: str, **payload: object) -> None:
        log.append(
            PlanRunEvent(
                plan_run_id=run_id, position=len(log), name=name, at=clock(), payload=payload
            )
        )
        _emit(name, trace_id, plan_run_id=str(run_id), **payload)

    record(
        events.PLAN_RUN_STARTED,
        plan_id=str(plan_id),
        plan_hash=attempt.plan_hash,
        approval_id=str(approval.id) if approval else None,
    )
    run_folder = runs_root / str(run_id)
    changed = _changed_table(plan, sources.current_structure(plan.source, password))
    if changed is not None:
        outcome = Outcome(
            succeeded=False,
            failed_step=changed,
            failure_class="source_changed",
            message="A table the Plan reads has changed since it was compiled; compile again.",
        )
    else:
        outcome = runner(
            plan,
            sources.connection(plan.source, password),
            run_folder,
            out=out,
            limits=limits,
            render_report=render_report,
        )
    for timing in outcome.steps:
        record(
            events.PLAN_RUN_STEP_FINISHED,
            step=timing.step,
            duration_ms=timing.duration_ms,
            rows=timing.rows,
        )
    if outcome.succeeded:
        record(
            events.PLAN_RUN_COMPLETED,
            result_rows=outcome.result_rows,
            result_sha256=outcome.result_sha256,
            exports=len(outcome.exports),
        )
    else:
        record(
            events.PLAN_RUN_FAILED,
            failed_step=outcome.failed_step,
            failure_class=outcome.failure_class,
            check_rule=outcome.check_rule,
            check_count=outcome.check_count,
        )
    run = PlanRun(
        id=run_id,
        plan_id=attempt.id,
        approval_id=approval.id if approval else None,
        trace_id=trace_id,
        code_commit=code_commit,
        started_at=started,
        finished_at=clock(),
        outcome="completed" if outcome.succeeded else "failed",
        failed_step=outcome.failed_step,
        failure_class=outcome.failure_class,
        check_rule=outcome.check_rule,
        check_count=outcome.check_count,
        limits={
            "memory_limit": limits.memory_limit,
            "timeout_s": limits.timeout_s,
            "max_rows": limits.max_rows,
        },
        result_columns=outcome.result_columns,
        result_rows=outcome.result_rows,
        result_sha256=outcome.result_sha256,
        run_folder=str(run_folder),
        exports=tuple(str(path) for path in outcome.exports),
    )
    store.add_run(run, log)
    return run, outcome


def _approval(store: IntentStore, attempt: PlanAttempt, plan: Plan) -> Approval | None:
    approvals = store.approvals(attempt.id)
    matching = [a for a in approvals if a.plan_hash == plan.plan_hash()]
    if matching:
        return matching[-1]
    if not plan.approval_needed:
        return None
    if approvals:
        raise IntentRefusedError.one(
            "approval_for_other_plan",
            "The Approvals of this Plan are for another hash; approve this Plan again.",
        )
    raise IntentRefusedError.one(
        "approval_missing",
        f"This Plan needs an Approval first: `datafoundry intent approve {attempt.id}`.",
    )


def _exports_allowed(plan: Plan, out: Path | None) -> None:
    for step in plan.intent.steps:
        if not isinstance(step, Export):
            continue
        if out is None:
            raise IntentRefusedError.one(
                "export_needs_out",
                "This Plan exports; give --out, the folder its exports are written under.",
                step=step.name,
                field="folder",
            )
        if (out / step.folder).exists() or (out / f".{step.folder}.partial").exists():
            raise IntentRefusedError.one(
                "export_folder_exists",
                f"{step.folder!r} exists under --out already; nothing is overwritten.",
                step=step.name,
                field="folder",
            )


def _changed_table(plan: Plan, current: dict[str, str]) -> str | None:
    """The first read Step whose table's structure differs from the Plan's."""
    for step in plan.intent.steps:
        if isinstance(step, Read) and current.get(step.table) != plan.read_tables.get(step.table):
            return step.name
    return None


def _emit(name: str, trace_id: str, **fields: object) -> None:
    logger.info(name, extra={"event": name, "trace_id": trace_id, **fields})
