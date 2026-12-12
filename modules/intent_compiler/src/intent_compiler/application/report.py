"""What `plan.json` and `plan_run.json` hold, rebuilt from the store (ticket 410), and the Plan as
numbered lines for the terminal.

A report holds no rows read from a source: those are in the run folder and in what the Intent
exported or reported.
"""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from intent_compiler.application.ports import IntentStore
from intent_compiler.application.records import (
    Approval,
    IntentRecord,
    PlanAttempt,
    PlanRun,
    PlanRunEvent,
)
from intent_compiler.compiler.sql import expression, render
from intent_compiler.ir.issues import IntentRefusedError
from intent_compiler.ir.model import (
    Aggregate,
    Check,
    Derive,
    Distinct,
    Export,
    Filter,
    Join,
    Limit,
    Read,
    Rename,
    Report,
    Select,
    Sort,
    Step,
)

REPORT_SCHEMA_VERSION: Literal[1] = 1


class PlanReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = REPORT_SCHEMA_VERSION
    intent: IntentRecord
    attempt: PlanAttempt
    approvals: tuple[Approval, ...]


class PlanRunReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = REPORT_SCHEMA_VERSION
    plan: PlanReport
    run: PlanRun
    events: tuple[PlanRunEvent, ...]


def plan_report(store: IntentStore, plan_id: UUID) -> PlanReport:
    attempt = store.attempt(plan_id)
    if attempt is None:
        raise IntentRefusedError.one("unknown_plan", f"No Plan with ID {plan_id}.")
    intent = store.intent(attempt.intent_id)
    if intent is None:  # the foreign key makes this impossible in PostgreSQL
        raise IntentRefusedError.one("unknown_plan", f"No Intent for Plan {plan_id}.")
    return PlanReport(intent=intent, attempt=attempt, approvals=store.approvals(plan_id))


def run_report(store: IntentStore, run_id: UUID) -> PlanRunReport:
    run = store.run(run_id)
    if run is None:
        raise IntentRefusedError.one("unknown_run", f"No PlanRun with ID {run_id}.")
    return PlanRunReport(plan=plan_report(store, run.plan_id), run=run, events=store.events(run_id))


def plan_lines(attempt: PlanAttempt, approvals: tuple[Approval, ...] = ()) -> list[str]:
    """The attempt as a person reads it before approving: numbered Steps, then what the
    optimizer dropped, the warnings and whether approval is needed; or the refusal's issues."""
    if attempt.plan is None:
        return [f"Refused: {issue.describe()}" for issue in attempt.issues]
    plan = attempt.plan
    columns = {step.name: step.columns for step in plan.steps}
    lines = []
    for number, step in enumerate(plan.intent.steps, start=1):
        line = f"{number:>2}. {step.name}: {step_summary(step)}"
        output = columns.get(step.name)
        if output is not None:
            line += f"  -> {', '.join(c.name for c in output)}"
        lines.append(line)
    lines += [f"    dropped {d.step} ({d.rule})" for d in plan.dropped]
    lines += [f"    moved {m.step} before {m.before} ({m.rule})" for m in plan.moved]
    lines += [f"Warning: {w.describe()}" for w in plan.warnings]
    reads = ", ".join(sorted(plan.read_tables))
    lines.append(f"Reads {reads} from {plan.source} (snapshot {plan.snapshot_id}).")
    approved = [a for a in approvals if a.plan_hash == attempt.plan_hash]
    if approved:
        lines.append(f"Approved by {approved[-1].approved_by}.")
    elif plan.approval_needed:
        lines.append(f"Needs approval: datafoundry intent approve {attempt.id}")
    return lines


def step_summary(step: Step) -> str:
    match step:
        case Read():
            return f"read {step.table}"
        case Select():
            return f"keep {', '.join(step.columns)} of {step.input}"
        case Rename():
            pairs = ", ".join(f"{old} as {new}" for old, new in step.columns.items())
            return f"rename {pairs} in {step.input}"
        case Filter():
            return f"filter {step.input} where {render(expression(step.where))}"
        case Join():
            on = " and ".join(f"{p.left} = {p.right}" for p in step.on)
            return f"{step.how} join {step.left} with {step.right} on {on}"
        case Derive():
            return f"derive {step.column} = {render(expression(step.expression))} in {step.input}"
        case Aggregate():
            measures = ", ".join(
                f"{m.name} = {m.function}({m.column or '*'})" for m in step.measures
            )
            by = f" by {', '.join(step.group_by)}" if step.group_by else ""
            return f"aggregate {step.input}{by}: {measures}"
        case Sort():
            keys = ", ".join(f"{k.column}{' desc' if k.descending else ''}" for k in step.by)
            return f"sort {step.input} by {keys}"
        case Limit():
            return f"first {step.count} rows of {step.input}"
        case Distinct():
            return f"distinct rows of {step.input}"
        case Check():
            target = ", ".join(step.columns) or step.column or ""
            bounds = "".join(
                f" {name} {value}"
                for name, value in (("min", step.min), ("max", step.max))
                if value is not None
            )
            return f"check {step.input}: {step.rule} {target}{bounds}".rstrip()
        case Export():
            return f"export {step.input} to {step.folder} as {step.format}"
        case Report():
            return f"report {step.input} titled {step.title!r}"
