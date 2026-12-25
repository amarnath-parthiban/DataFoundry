"""Ticket 406's passes, in order. Each runs before anything touches data and none calls a model.

The first pass that fails stops compilation with every issue it found: no Plan is made.

1. Well-formed: unique Step names, inputs that name earlier Steps, no Step reading a sink.
2. Source and permission: a registered DataSource with a snapshot, tables in that snapshot,
   export folders that are one safe path component.
3. Types: ticket 404's rules against the snapshot.
4. Semantic: checks that can never pass are errors; the rest are warnings, which never block.
5. Approval: needed when the Intent came from a Request or writes an export.

Rule codes: `duplicate_step`, `unknown_step`, `later_step`, `sink_input`, `unregistered_source`,
`production_source`, `no_snapshot`, `unknown_table`, `invalid_export_folder`,
`duplicate_export_folder`, `unknown_column`, `duplicate_column`, `name_collision`, `type_mismatch`,
`limit_without_sort`, `check_never_passes`; warnings `join_may_multiply`, `join_not_in_graph`,
`filter_never_true`, `aggregate_one_row`, `finding`.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from intent_compiler.ir.issues import IntentRefusedError, Issue
from intent_compiler.ir.model import (
    SINKS,
    Aggregate,
    Binary,
    Check,
    ColumnRef,
    DaysBetween,
    Derive,
    Distinct,
    Export,
    Expression,
    Filter,
    Intent,
    IsNull,
    Join,
    Limit,
    LiteralValue,
    Not,
    Read,
    Rename,
    Report,
    Select,
    Sort,
    SortKey,
    Step,
    inputs,
)
from intent_compiler.validation.catalog import Catalog, Family, SourceInfo

Origin = Literal["file", "request"]
# A literal NULL fits any family; it is never a column's family.
ExprFamily = Family | Literal["null"]
_NUMERIC = frozenset({"integer", "decimal", "float"})
_ORDERABLE = frozenset({"numeric", "text", "temporal", "boolean"})
_LITERAL_FAMILY: dict[str, ExprFamily] = {
    "integer": "integer",
    "decimal": "decimal",
    "text": "text",
    "boolean": "boolean",
    "date": "temporal",
    "null": "null",
}
_WINDOWS_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM\d|LPT\d)(\..*)?$", re.IGNORECASE)
_SAFE_FOLDER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]*$")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class OutputColumn(_Frozen):
    """A column of a Step's output. `origin` is the source table and column it is a copy of,
    when it is one, so a join can tell whether its right side is a Key (ticket 408)."""

    name: str
    family: Family
    nullable: bool
    origin: tuple[str, str] | None = None


class StepType(_Frozen):
    """A Step's output: its columns, or none for a sink, and its row order if it has one. An
    order lists every column, so it is total (ticket 407)."""

    columns: tuple[OutputColumn, ...] | None
    order: tuple[SortKey, ...] | None = None

    def column(self, name: str) -> OutputColumn | None:
        return next((c for c in self.columns or () if c.name == name), None)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(c.name for c in self.columns or ())


class CheckedIntent(_Frozen):
    intent: Intent
    origin: Origin
    source: SourceInfo
    types: dict[str, StepType]
    warnings: tuple[Issue, ...]
    approval_needed: bool
    # Qualified name of each table read, to the hash of its structure (ticket 407).
    read_tables: dict[str, str]


def check(intent: Intent, catalog: Catalog, origin: Origin) -> CheckedIntent:
    """Every pass in order; IntentRefusedError with the first failing pass's issues."""
    _raise(well_formed(intent))
    source = catalog.source(intent.source)
    _raise(permitted(intent, source))
    assert source is not None  # `permitted` refuses an unregistered source
    types, issues = type_check(intent, source)
    _raise(issues)
    errors, warnings = semantic(intent, source, types)
    _raise(errors)
    read = {s.table for s in intent.steps if isinstance(s, Read)}
    return CheckedIntent(
        intent=intent,
        origin=origin,
        source=source,
        types=types,
        warnings=tuple(warnings),
        approval_needed=approval_needed(intent, origin),
        read_tables={
            name: table.structure_hash()
            for name in sorted(read)
            if (table := source.table(name)) is not None
        },
    )


def _raise(issues: Sequence[Issue]) -> None:
    if issues:
        raise IntentRefusedError(list(issues))


# --- Pass 1 ------------------------------------------------------------------------------------


def well_formed(intent: Intent) -> list[Issue]:
    issues = []
    seen: dict[str, Step] = {}
    names = [step.name for step in intent.steps]
    for step in intent.steps:
        if step.name in seen:
            issues.append(_issue("duplicate_step", "Step names are unique.", step, "name"))
        for field, name in zip(_input_fields(step), inputs(step), strict=True):
            if name in seen:
                if seen[name].op in SINKS:
                    message = f"{name!r} is a sink and returns no table."
                    issues.append(_issue("sink_input", message, step, field))
            elif name in names:
                message = f"{name!r} comes later; a Step reads earlier Steps only."
                issues.append(_issue("later_step", message, step, field))
            else:
                issues.append(_issue("unknown_step", f"There is no Step {name!r}.", step, field))
        seen.setdefault(step.name, step)
    return issues


def _input_fields(step: Step) -> tuple[str, ...]:
    if isinstance(step, Read):
        return ()
    if isinstance(step, Join):
        return ("left", "right")
    return ("input",)


# --- Pass 2 ------------------------------------------------------------------------------------


def permitted(intent: Intent, source: SourceInfo | None) -> list[Issue]:
    if source is None:
        message = f"No DataSource named {intent.source!r} is registered."
        return [Issue(code="unregistered_source", message=message, field="source")]
    if source.refusal is not None:
        return [Issue(code="production_source", message=source.refusal, field="source")]
    if source.snapshot_id is None:
        message = f"{intent.source!r} has no snapshot; take one with `datafoundry snapshot`."
        return [Issue(code="no_snapshot", message=message, field="source")]
    issues = []
    folders: set[str] = set()
    for step in intent.steps:
        if isinstance(step, Read) and source.table(step.table) is None:
            message = f"The snapshot has no table or view {step.table!r}."
            issues.append(_issue("unknown_table", message, step, "table"))
        if isinstance(step, Export):
            if not _safe_folder(step.folder):
                message = (
                    "An export folder is one plain name: letters, digits, space, '_', '-' or"
                    " '.', no separator or '..', not hidden and not a name Windows reserves."
                )
                issues.append(_issue("invalid_export_folder", message, step, "folder"))
            elif step.folder.lower() in folders:
                message = f"Another export writes to {step.folder!r}."
                issues.append(_issue("duplicate_export_folder", message, step, "folder"))
            folders.add(step.folder.lower())
    return issues


def _safe_folder(folder: str) -> bool:
    return (
        bool(_SAFE_FOLDER.match(folder))
        and ".." not in folder
        and not folder.endswith((".", " "))
        and not _WINDOWS_RESERVED.match(folder)
    )


# --- Pass 3 ------------------------------------------------------------------------------------


def type_check(intent: Intent, source: SourceInfo) -> tuple[dict[str, StepType], list[Issue]]:
    """Each Step's output type. A Step whose input failed is skipped, so one mistake is
    reported once rather than in every Step after it."""
    types: dict[str, StepType] = {}
    issues: list[Issue] = []
    for step in intent.steps:
        if any(name not in types for name in inputs(step)):
            continue
        found: list[Issue] = []
        output = _type_step(step, source, types, found)
        issues.extend(found)
        if not found and output is not None:
            types[step.name] = output
    return types, issues


def _type_step(
    step: Step, source: SourceInfo, types: Mapping[str, StepType], issues: list[Issue]
) -> StepType | None:
    def unknown(name: str, field: str, of: StepType) -> bool:
        if of.column(name) is None:
            issues.append(_issue("unknown_column", f"There is no column {name!r}.", step, field))
            return True
        return False

    if isinstance(step, Read):
        table = source.table(step.table)
        assert table is not None  # pass 2
        return StepType(
            columns=tuple(
                OutputColumn(
                    name=c.name,
                    family=c.family,
                    nullable=c.nullable,
                    origin=(table.qualified_name, c.name),
                )
                for c in table.columns
            )
        )
    if isinstance(step, Join):
        return _type_join(step, types[step.left], types[step.right], issues)
    of = types[inputs(step)[0]]
    if isinstance(step, Select):
        if any(unknown(name, "columns", of) for name in step.columns):
            return None
        if len(set(step.columns)) != len(step.columns):
            issues.append(_issue("duplicate_column", "A column is listed twice.", step, "columns"))
            return None
        columns = tuple(c for name in step.columns if (c := of.column(name)) is not None)
        kept = [key for key in of.order or () if key.column in step.columns]
        return StepType(columns=columns, order=_total(kept, columns) if of.order else None)
    if isinstance(step, Rename):
        if any(unknown(old, "columns", of) for old in step.columns):
            return None
        renamed = [step.columns.get(name, name) for name in of.names]
        if len(set(renamed)) != len(renamed):
            message = "A new name is already a column's name."
            issues.append(_issue("duplicate_column", message, step, "columns"))
            return None
        columns = tuple(
            c.model_copy(update={"name": step.columns.get(c.name, c.name)})
            for c in of.columns or ()
        )
        order = (
            tuple(
                k.model_copy(update={"column": step.columns.get(k.column, k.column)})
                for k in of.order
            )
            if of.order
            else None
        )
        return StepType(columns=columns, order=order)
    if isinstance(step, Filter):
        family, _ = _type_expression(step.where, of, step, "where", issues)
        if family is not None and family not in ("boolean", "null"):
            message = f"A filter needs a true-or-false expression, not {family}."
            issues.append(_issue("type_mismatch", message, step, "where"))
        return None if issues else of
    if isinstance(step, Derive):
        if of.column(step.column) is not None:
            message = f"There is a column {step.column!r} already."
            issues.append(_issue("duplicate_column", message, step, "column"))
        family, nullable = _type_expression(step.expression, of, step, "expression", issues)
        if family == "null":
            message = "A derived column needs a type; it cannot be only NULL."
            issues.append(_issue("type_mismatch", message, step, "expression"))
        if issues or family is None or family == "null":
            return None
        column = OutputColumn(name=step.column, family=family, nullable=nullable)
        columns = (*(of.columns or ()), column)
        return StepType(
            columns=columns, order=_total(list(of.order), columns) if of.order else None
        )
    if isinstance(step, Aggregate):
        return _type_aggregate(step, of, issues)
    if isinstance(step, Sort):
        if any(unknown(key.column, "by", of) for key in step.by):
            return None
        if len({key.column for key in step.by}) != len(step.by):
            issues.append(_issue("duplicate_column", "A column is sorted twice.", step, "by"))
            return None
        return StepType(columns=of.columns, order=_total(list(step.by), of.columns or ()))
    if isinstance(step, Limit):
        # A sort sets an order; filter, select, rename, derive, check and limit keep it.
        if of.order is None:
            message = "A limit's input must be sorted, so which rows it keeps is fixed."
            issues.append(_issue("limit_without_sort", message, step, "input"))
            return None
        return of
    if isinstance(step, Distinct):
        return StepType(columns=of.columns)
    if isinstance(step, Check):
        return _type_check_step(step, of, issues)
    assert isinstance(step, Export | Report)
    return StepType(columns=None)


def _total(keys: list[SortKey], columns: Sequence[OutputColumn]) -> tuple[SortKey, ...]:
    """`keys`, then every other column ascending as a tie-breaker (ticket 404)."""
    named = {key.column for key in keys}
    return (*keys, *(SortKey(column=c.name) for c in columns if c.name not in named))


def _type_join(step: Join, left: StepType, right: StepType, issues: list[Issue]) -> StepType | None:
    for pair in step.on:
        a, b = left.column(pair.left), right.column(pair.right)
        if a is None:
            message = f"The left side has no column {pair.left!r}."
            issues.append(_issue("unknown_column", message, step, "on"))
        if b is None:
            message = f"The right side has no column {pair.right!r}."
            issues.append(_issue("unknown_column", message, step, "on"))
        if a is not None and b is not None and not _comparable(a.family, b.family):
            message = (
                f"{pair.left!r} ({a.family}) cannot be compared with {pair.right!r} ({b.family})."
            )
            issues.append(_issue("type_mismatch", message, step, "on"))
    if issues:
        return None
    dropped = {pair.right for pair in step.on if pair.left == pair.right}
    kept = [c for c in right.columns or () if c.name not in dropped]
    for column in kept:
        if left.column(column.name) is not None:
            message = f"Both sides have a column {column.name!r}; rename or select it first."
            issues.append(_issue("name_collision", message, step, "right"))
    if issues:
        return None
    if step.how == "left":
        kept = [c.model_copy(update={"nullable": True}) for c in kept]
    return StepType(columns=(*(left.columns or ()), *kept))


def _type_aggregate(step: Aggregate, of: StepType, issues: list[Issue]) -> StepType | None:
    columns: list[OutputColumn] = []
    for name in step.group_by:
        found = of.column(name)
        if found is None:
            issues.append(
                _issue("unknown_column", f"There is no column {name!r}.", step, "group_by")
            )
        else:
            columns.append(found)
    for measure in step.measures:
        if measure.column is None:
            columns.append(OutputColumn(name=measure.name, family="integer", nullable=False))
            continue
        found = of.column(measure.column)
        if found is None:
            message = f"There is no column {measure.column!r}."
            issues.append(_issue("unknown_column", message, step, "measures"))
            continue
        nullable = found.nullable or not step.group_by
        if measure.function == "count":
            columns.append(OutputColumn(name=measure.name, family="integer", nullable=False))
        elif measure.function in ("sum", "avg"):
            if found.family not in _NUMERIC:
                message = (
                    f"{measure.function} needs a number; {measure.column!r} is {found.family}."
                )
                issues.append(_issue("type_mismatch", message, step, "measures"))
                continue
            family: Family = "float" if measure.function == "avg" else found.family
            columns.append(OutputColumn(name=measure.name, family=family, nullable=nullable))
        else:
            if _class(found.family) not in _ORDERABLE:
                message = (
                    f"{measure.function} needs ordered values;"
                    f" {measure.column!r} is {found.family}."
                )
                issues.append(_issue("type_mismatch", message, step, "measures"))
                continue
            columns.append(OutputColumn(name=measure.name, family=found.family, nullable=nullable))
    names = [c.name for c in columns]
    if not issues and len(set(names)) != len(names):
        message = "A measure has the name of a grouping column or another measure."
        issues.append(_issue("duplicate_column", message, step, "measures"))
    return None if issues else StepType(columns=tuple(columns))


def _type_check_step(step: Check, of: StepType, issues: list[Issue]) -> StepType | None:
    for name in step.columns:
        if of.column(name) is None:
            issues.append(
                _issue("unknown_column", f"There is no column {name!r}.", step, "columns")
            )
    if step.rule == "range" and step.column is not None:
        found = of.column(step.column)
        if found is None:
            message = f"There is no column {step.column!r}."
            issues.append(_issue("unknown_column", message, step, "column"))
        else:
            for field, bound in (("min", step.min), ("max", step.max)):
                if bound is None:
                    continue
                fits = (
                    found.family in _NUMERIC and not isinstance(bound, str)
                    if found.family != "temporal"
                    else isinstance(bound, str)
                )
                if not fits:
                    message = f"A {found.family} column's range needs {_bound_kind(found.family)}."
                    issues.append(_issue("type_mismatch", message, step, field))
    return None if issues else of


def _bound_kind(family: Family) -> str:
    return "YYYY-MM-DD dates" if family == "temporal" else "numbers on a numeric column"


def _class(family: ExprFamily) -> str:
    return "numeric" if family in _NUMERIC else family


def _comparable(a: ExprFamily, b: ExprFamily) -> bool:
    return "null" in (a, b) or _class(a) == _class(b)


def _type_expression(
    expression: Expression, of: StepType, step: Step, field: str, issues: list[Issue]
) -> tuple[ExprFamily | None, bool]:
    """The family and nullability of `expression` over `of`; None after an error."""

    def mismatch(message: str) -> tuple[None, bool]:
        issues.append(_issue("type_mismatch", message, step, field))
        return None, True

    if isinstance(expression, ColumnRef):
        found = of.column(expression.name)
        if found is None:
            message = f"There is no column {expression.name!r}."
            issues.append(_issue("unknown_column", message, step, field))
            return None, True
        return found.family, found.nullable
    if isinstance(expression, LiteralValue):
        return _LITERAL_FAMILY[expression.type], expression.type == "null"
    if isinstance(expression, IsNull):
        family, _ = _type_expression(expression.operand, of, step, field, issues)
        return (None, True) if family is None else ("boolean", False)
    if isinstance(expression, Not):
        family, nullable = _type_expression(expression.operand, of, step, field, issues)
        if family is None:
            return None, True
        if family not in ("boolean", "null"):
            return mismatch(f"not needs true or false, not {family}.")
        return "boolean", nullable
    if isinstance(expression, DaysBetween):
        start, start_null = _type_expression(expression.start, of, step, field, issues)
        end, end_null = _type_expression(expression.end, of, step, field, issues)
        if start is None or end is None:
            return None, True
        if start != "temporal" or end != "temporal":
            return mismatch(f"days_between needs two dates, not {start} and {end}.")
        return "integer", start_null or end_null
    assert isinstance(expression, Binary)
    left, left_null = _type_expression(expression.left, of, step, field, issues)
    right, right_null = _type_expression(expression.right, of, step, field, issues)
    if left is None or right is None:
        return None, True
    nullable = left_null or right_null
    op = expression.op
    if op in ("and", "or"):
        if {left, right} - {"boolean", "null"}:
            return mismatch(f"{op} needs true or false on both sides, not {left} and {right}.")
        return "boolean", nullable
    if op in ("+", "-", "*", "/"):
        families = {left, right} - {"null"}
        if families - _NUMERIC:
            return mismatch(f"{op} needs numbers, not {left} and {right}.")
        if op == "/" or "float" in families:
            return "float", nullable
        return ("decimal" if "decimal" in families else "integer"), nullable
    if not _comparable(left, right):
        return mismatch(f"{left} cannot be compared with {right}.")
    if op not in ("=", "!=") and "null" not in (left, right) and _class(left) not in _ORDERABLE:
        return mismatch(f"{left} values have no order for {op}.")
    return "boolean", nullable


# --- Pass 4 ------------------------------------------------------------------------------------


def semantic(
    intent: Intent, source: SourceInfo, types: Mapping[str, StepType]
) -> tuple[list[Issue], list[Issue]]:
    errors: list[Issue] = []
    warnings: list[Issue] = []
    for step in intent.steps:
        if isinstance(step, Check) and _reversed(step.min, step.max):
            message = "Its minimum is above its maximum, so it can never pass."
            errors.append(_issue("check_never_passes", message, step, "min"))
        if isinstance(step, Join):
            found = (
                _join_warning(step, types[step.right], source),
                _unknown_join(step, types[step.left], types[step.right], source),
            )
            warnings += [warning for warning in found if warning is not None]
        if isinstance(step, Filter) and _never_true(step.where, types[step.input]):
            message = "It tests IS NULL on a column the source declares NOT NULL, so no row passes."
            warnings.append(_issue("filter_never_true", message, step, "where"))
        if isinstance(step, Aggregate) and not step.group_by:
            message = "It has no grouping column, so it returns one row."
            warnings.append(_issue("aggregate_one_row", message, step, "group_by"))
    for name in sorted({s.table for s in intent.steps if isinstance(s, Read)}):
        table = source.table(name)
        for finding in table.findings if table else ():
            reads = [s for s in intent.steps if isinstance(s, Read) and s.table == name]
            warnings.append(_issue("finding", f"{name}: {finding}", reads[0], "table"))
    return errors, warnings


def _reversed(low: int | float | str | None, high: int | float | str | None) -> bool:
    """Bounds of one kind, the minimum above the maximum. Dates compare as ISO text; the type
    pass has already refused a date bound beside a number."""
    if isinstance(low, str) and isinstance(high, str):
        return low > high
    if isinstance(low, int | float) and isinstance(high, int | float):
        return low > high
    return False


def _join_warning(step: Join, right: StepType, source: SourceInfo) -> Issue | None:
    origins = [right.column(pair.right) for pair in step.on]
    tables = {c.origin[0] for c in origins if c is not None and c.origin is not None}
    if len(tables) == 1 and all(c is not None and c.origin is not None for c in origins):
        table = source.table(next(iter(tables)))
        joined = {c.origin[1] for c in origins if c is not None and c.origin is not None}
        if table is not None and any(set(key) <= joined for key in table.keys):
            return None
    message = "Its right-side columns are not a declared or accepted Key, so it may multiply rows."
    return _issue("join_may_multiply", message, step, "on")


def _unknown_join(step: Join, left: StepType, right: StepType, source: SourceInfo) -> Issue | None:
    """A join that follows no usable Relationship. It may add conditions to one. Two columns
    that reference the same parent column also belong together, and rows joined to their own
    table on the same column, such as a total to its orders, need no Relationship."""
    if source.joins is None:
        return None
    pairs = set()
    for pair in step.on:
        sides = left.column(pair.left), right.column(pair.right)
        pairs.add(frozenset(None if side is None else side.origin for side in sides))
    if all(len(pair) == 1 and None not in pair for pair in pairs):
        return None
    children: dict[tuple[str, str], set[tuple[str, str] | None]] = {}
    for known in source.joins:
        if len(known.child_columns) == 1:
            parent_column = (known.parent_table, known.parent_columns[0])
            children.setdefault(parent_column, set()).add(
                (known.child_table, known.child_columns[0])
            )
        columns = zip(known.child_columns, known.parent_columns, strict=True)
        needed = {
            frozenset({(known.child_table, child), (known.parent_table, parent)})
            for child, parent in columns
        }
        if needed <= pairs:
            return None
    if any(pair <= siblings for pair in pairs for siblings in children.values()):
        return None
    message = (
        "It follows no Relationship that the source declares, a person accepted or the latest"
        " analysis selected. Check that these columns mean the same thing."
    )
    return _issue("join_not_in_graph", message, step, "on")


def _never_true(where: Expression, of: StepType) -> bool:
    if isinstance(where, IsNull) and isinstance(where.operand, ColumnRef):
        found = of.column(where.operand.name)
        return found is not None and not found.nullable
    if isinstance(where, Binary) and where.op == "and":
        return _never_true(where.left, of) or _never_true(where.right, of)
    return False


# --- Pass 5 ------------------------------------------------------------------------------------


def approval_needed(intent: Intent, origin: Origin) -> bool:
    """Computed from the origin and the Steps, never read from the IR (ticket 406)."""
    return origin == "request" or any(isinstance(step, Export) for step in intent.steps)


def _issue(code: str, message: str, step: Step, field: str) -> Issue:
    return Issue(code=code, message=message, step=step.name, field=field)
