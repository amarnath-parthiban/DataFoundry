"""Ticket 407's one optimizer pass, on the checked IR, before compilation.

Three rules, applied until none fires. Each drops a Step and points the Steps that read it at
what it read, so the result is the same; the Plan lists every Step dropped and why.

- `repeated_filter`: a filter whose input is an identical filter.
- `select_of_select`: a select of a subset of the columns of the select it reads: it reads that
  select's input instead, and the first select goes if nothing else reads it.
- `discarded_sort`: a sort every reader of which discards its order (aggregate, distinct, join or
  another sort). A sort a limit reads is never dropped, and nor is one nothing reads.
"""

from pydantic import BaseModel, ConfigDict

from intent_compiler.ir.model import (
    Aggregate,
    Distinct,
    Filter,
    Intent,
    Join,
    Select,
    Sort,
    Step,
    inputs,
)


class Dropped(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    step: str
    rule: str


def optimize(intent: Intent) -> tuple[Intent, tuple[Dropped, ...]]:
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
    return intent.model_copy(update={"steps": tuple(steps)}), tuple(dropped)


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
