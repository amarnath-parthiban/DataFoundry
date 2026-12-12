"""A Plan: an Intent checked against one snapshot, optimized and compiled (ticket 404).

It is what a person sees, approves and runs. Its hash covers everything in it, so a Plan
compiled again on a newer snapshot has a new hash and needs a new Approval (ticket 406).
"""

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict

from intent_compiler.compiler.optimizer import Dropped, Moved, optimize
from intent_compiler.compiler.sql import check_query, compile_step, ordered_output, render
from intent_compiler.ir.issues import Issue
from intent_compiler.ir.model import SINKS, Check, Intent, intent_hash
from intent_compiler.validation.passes import CheckedIntent, Origin, OutputColumn, type_check

PLAN_SCHEMA_VERSION: Literal[1] = 1
# Bumped whenever a change alters the SQL any Intent compiles to; recorded with every Plan.
COMPILER_VERSION = "2"  # 2: filter_before_join (issue #186)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CompiledStep(_Frozen):
    """One Step and its SQL. A table Step's `sql` makes its temporary table; a check's
    `sql` counts what broke it; a sink's `sql` is the rows it writes, in order."""

    name: str
    op: str
    sql: str
    columns: tuple[OutputColumn, ...] | None


class Plan(_Frozen):
    schema_version: Literal[1] = PLAN_SCHEMA_VERSION
    compiler_version: str = COMPILER_VERSION
    intent_hash: str
    origin: Origin
    source: str
    source_kind: str
    snapshot_id: str
    # Qualified name of each table read, to the hash of its structure (ticket 407).
    read_tables: dict[str, str]
    intent: Intent  # as optimized
    steps: tuple[CompiledStep, ...]
    dropped: tuple[Dropped, ...]
    # Issue #186; empty in Plans compiled before it, and then left out of the hash, so their
    # Approvals still match.
    moved: tuple[Moved, ...] = ()
    warnings: tuple[Issue, ...]
    approval_needed: bool
    # The output of the last Step that returns a table, in its total order; None if none does.
    result_step: str | None
    result_sql: str | None

    def plan_hash(self) -> str:
        # An empty `moved` is left out, so a Plan from before issue #186 keeps its hash.
        exclude = {"moved"} if not self.moved else None
        canonical = json.dumps(
            self.model_dump(mode="json", exclude=exclude),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode()).hexdigest()


def compile_plan(checked: CheckedIntent) -> Plan:
    optimized, dropped, moved = optimize(checked.intent, checked.source)
    types, issues = type_check(optimized, checked.source)
    # Each rule keeps the output types, so a checked Intent always checks again.
    assert not issues, issues
    steps = []
    for step in optimized.steps:
        query = check_query(step) if isinstance(step, Check) else compile_step(step, types)
        assert query is not None
        steps.append(
            CompiledStep(
                name=step.name, op=step.op, sql=render(query), columns=types[step.name].columns
            )
        )
    tables = [s for s in optimized.steps if s.op not in SINKS]
    result = tables[-1].name if tables else None
    assert checked.source.snapshot_id is not None  # validation refuses a source without one
    return Plan(
        intent_hash=intent_hash(checked.intent),
        origin=checked.origin,
        source=checked.source.name,
        source_kind=checked.source.kind,
        snapshot_id=checked.source.snapshot_id,
        read_tables=checked.read_tables,
        intent=optimized,
        steps=tuple(steps),
        dropped=dropped,
        moved=moved,
        warnings=checked.warnings,
        approval_needed=checked.approval_needed,
        result_step=result,
        result_sql=render(ordered_output(result, types[result])) if result else None,
    )
