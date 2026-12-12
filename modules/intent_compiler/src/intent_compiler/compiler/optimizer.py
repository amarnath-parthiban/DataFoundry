"""Ticket 407's one optimizer pass, on the checked IR, before compilation.

Three rules drop Steps, applied until none fires. Each drops a Step and points the Steps that
read it at what it read, so the result is the same; the Plan lists every Step dropped and why.

- `repeated_filter`: a filter whose input is an identical filter.
- `select_of_select`: a select of a subset of the columns of the select it reads: it reads that
  select's input instead, and the first select goes if nothing else reads it.
- `discarded_sort`: a sort every reader of which discards its order (aggregate, distinct, join or
  another sort). A sort a limit reads is never dropped, and nor is one nothing reads.

Then one rule moves Steps (issue #186), also until it no longer fires; the Plan lists every Step
moved and why:

- `filter_before_join`: a filter that is the only reader of a join, and reads columns of one of
  its sides only, filters that side before the join instead. Each Step runs as a table of its
  own, so the join then holds only the rows the filter keeps. Before a left join only a filter
  on the left side moves: one on the right side would keep the left rows it drops, with nulls.
  The filter keeps its name and the join's readers are the filter's, so the rows are the same.
"""

from collections.abc import Iterator

from pydantic import BaseModel, ConfigDict

from intent_compiler.ir.model import (
    Aggregate,
    Binary,
    ColumnRef,
    DaysBetween,
    Distinct,
    Expression,
    Filter,
    Intent,
    IsNull,
    Join,
    Not,
    Select,
    Sort,
    Step,
    inputs,
)
from intent_compiler.validation.catalog import SourceInfo
from intent_compiler.validation.passes import type_check


class Dropped(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    step: str
    rule: str


class Moved(BaseModel):
    """`step` now runs before `before`, which read it after; `rule` says why."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    step: str
    before: str
    rule: str


def optimize(
    intent: Intent, source: SourceInfo
) -> tuple[Intent, tuple[Dropped, ...], tuple[Moved, ...]]:
    dropped: list[Dropped] = []
    steps = list(intent.steps)
    while (found := _next_rule(steps)) is not None:
        index, rule, replacement = found
        step = steps[index]
        if replacement is None:
            # Point every reader of the dropped Step at its input.
            steps = [_repoint(s, step.name, inputs(step)[0]) for s in steps if s is not step]
        else:
            steps[index] = replacement
            steps = _without_unread(steps, inputs(step)[0])
        dropped.append(
            Dropped(step=step.name if replacement is None else inputs(step)[0], rule=rule)
        )
    moved: list[Moved] = []
    while (pushed := _filter_before_join(intent, steps, source)) is not None:
        steps, move = pushed
        moved.append(move)
    optimized = intent.model_copy(update={"steps": tuple(steps)})
    return optimized, tuple(dropped), tuple(moved)


def _next_rule(steps: list[Step]) -> tuple[int, str, Step | None] | None:
    by_name = {s.name: s for s in steps}
    for index, step in enumerate(steps):
        readers = [s for s in steps if step.name in inputs(s)]
        if isinstance(step, Filter):
            source = by_name[step.input]
            if isinstance(source, Filter) and source.where == step.where:
                return index, "repeated_filter", None
        if isinstance(step, Select):
            source = by_name[step.input]
            if (
                isinstance(source, Select)
                and set(step.columns) <= set(source.columns)
                and _readers(steps, source.name) == 1
            ):
                return index, "select_of_select", step.model_copy(update={"input": source.input})
        if (
            isinstance(step, Sort)
            and readers
            and all(isinstance(r, Aggregate | Distinct | Join | Sort) for r in readers)
        ):
            return index, "discarded_sort", None
    return None


def _filter_before_join(
    intent: Intent, steps: list[Step], source: SourceInfo
) -> tuple[list[Step], Moved] | None:
    by_name = {s.name: s for s in steps}
    types, issues = type_check(intent.model_copy(update={"steps": tuple(steps)}), source)
    assert not issues, issues  # every rule keeps the output types
    for step in steps:
        join = by_name.get(step.input) if isinstance(step, Filter) else None
        if not isinstance(step, Filter) or not isinstance(join, Join):
            continue
        if _readers(steps, join.name) != 1:
            continue
        read = set(_columns(step.where))
        if read <= set(types[join.left].names):
            side = "left"
        elif join.how == "inner" and read <= set(types[join.right].names) - {
            p.right for p in join.on if p.left == p.right
        }:
            side = "right"
        else:
            continue
        filtered = step.model_copy(update={"input": getattr(join, side)})
        joined = join.model_copy(update={side: step.name})
        reordered: list[Step] = []
        for s in steps:
            if s is join:
                reordered += [filtered, joined]
            elif s is not step:
                reordered.append(_repoint(s, step.name, join.name))
        return reordered, Moved(step=step.name, before=join.name, rule="filter_before_join")
    return None


def _columns(expression: Expression) -> Iterator[str]:
    if isinstance(expression, ColumnRef):
        yield expression.name
    elif isinstance(expression, Binary):
        yield from _columns(expression.left)
        yield from _columns(expression.right)
    elif isinstance(expression, Not | IsNull):
        yield from _columns(expression.operand)
    elif isinstance(expression, DaysBetween):
        yield from _columns(expression.start)
        yield from _columns(expression.end)


def _readers(steps: list[Step], name: str) -> int:
    return sum(name in inputs(s) for s in steps)


def _without_unread(steps: list[Step], name: str) -> list[Step]:
    return [s for s in steps if s.name != name or _readers(steps, name) > 0]


def _repoint(step: Step, old: str, new: str) -> Step:
    if isinstance(step, Join):
        return step.model_copy(
            update={
                "left": new if step.left == old else step.left,
                "right": new if step.right == old else step.right,
            }
        )
    if hasattr(step, "input") and step.input == old:
        return step.model_copy(update={"input": new})
    return step
