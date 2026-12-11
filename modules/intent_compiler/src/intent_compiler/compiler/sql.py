"""Each Step of a checked Intent as one DuckDB statement, built from the IR (ticket 407).

SQL is assembled as sqlglot expression objects, never from text: names reach it only as quoted
identifiers and values only as typed literals, and only ticket 404's expression nodes exist, so
no file-reading or other function can appear. Golden tests fix what each operation compiles to.
"""

from collections.abc import Sequence

from sqlglot import exp

from intent_compiler.ir.model import (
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
    IsNull,
    Join,
    Limit,
    LiteralValue,
    Measure,
    Not,
    Read,
    Rename,
    Report,
    Select,
    Sort,
    SortKey,
    Step,
)
from intent_compiler.validation.passes import StepType

DIALECT = "duckdb"
# The attached source's alias (`source_access.ALIAS`); runtime imports that, the compiler not.
SOURCE_ALIAS = "src"
_BINARY: dict[str, type[exp.Binary]] = {
    "+": exp.Add,
    "-": exp.Sub,
    "*": exp.Mul,
    "/": exp.Div,
    "=": exp.EQ,
    "!=": exp.NEQ,
    "<": exp.LT,
    "<=": exp.LTE,
    ">": exp.GT,
    ">=": exp.GTE,
    "and": exp.And,
    "or": exp.Or,
}
_MEASURES: dict[str, type[exp.Func]] = {
    "sum": exp.Sum,
    "avg": exp.Avg,
    "min": exp.Min,
    "max": exp.Max,
}


def identifier(name: str) -> exp.Identifier:
    return exp.to_identifier(name, quoted=True)


def column(name: str) -> exp.Column:
    return exp.column(identifier(name))


def step_table(name: str) -> exp.Table:
    """A Step's own temporary table, named by the Step."""
    return exp.Table(this=identifier(name))


def source_table(qualified_name: str) -> exp.Table:
    # shortcut: splits `<schema>.<name>` at the first '.'; a schema name holding '.' fails at
    # run time as an engine error. Look the split up in the snapshot if such a source appears.
    schema, _, name = qualified_name.partition(".")
    return exp.Table(
        this=identifier(name), db=identifier(schema), catalog=exp.to_identifier(SOURCE_ALIAS)
    )


def compile_step(step: Step, types: dict[str, StepType]) -> exp.Query | None:
    """The SELECT whose rows are `step`'s output; for a sink, the rows it writes, in order.
    None for a check, whose output is its input (see `check_query`)."""
    if isinstance(step, Read):
        output = types[step.name]
        return exp.select(*(column(name) for name in output.names)).from_(source_table(step.table))
    if isinstance(step, Join):
        left = types[step.left]
        kept = types[step.name].names[len(left.names) :]
        condition = exp.and_(
            *(
                exp.EQ(
                    this=exp.column(identifier(pair.left), table=identifier("l")),
                    expression=exp.column(identifier(pair.right), table=identifier("r")),
                )
                for pair in step.on
            )
        )
        return (
            exp.select(
                *(exp.column(identifier(n), table=identifier("l")) for n in left.names),
                *(exp.column(identifier(n), table=identifier("r")) for n in kept),
            )
            .from_(exp.alias_(step_table(step.left), "l", quoted=True))
            .join(
                exp.alias_(step_table(step.right), "r", quoted=True),
                on=condition,
                join_type="left" if step.how == "left" else "inner",
            )
        )
    if isinstance(step, Check):
        return None
    source = step_table(step.input)
    if isinstance(step, Select):
        return exp.select(*(column(name) for name in step.columns)).from_(source)
    if isinstance(step, Rename):
        return exp.select(
            *(
                exp.alias_(column(name), identifier(step.columns[name]))
                if name in step.columns
                else column(name)
                for name in types[step.input].names
            )
        ).from_(source)
    if isinstance(step, Filter):
        return exp.select(exp.Star()).from_(source).where(expression(step.where))
    if isinstance(step, Derive):
        return exp.select(
            exp.Star(), exp.alias_(expression(step.expression), identifier(step.column))
        ).from_(source)
    if isinstance(step, Aggregate):
        query = exp.select(
            *(column(name) for name in step.group_by),
            *(exp.alias_(_measure(m), identifier(m.name)) for m in step.measures),
        ).from_(source)
        return query.group_by(*(column(name) for name in step.group_by)) if step.group_by else query
    if isinstance(step, Sort):
        return exp.select(exp.Star()).from_(source).order_by(*_order(types[step.name].order or ()))
    if isinstance(step, Limit):
        query = (
            exp.select(exp.Star()).from_(source).order_by(*_order(types[step.input].order or ()))
        )
        return query.limit(step.count)
    if isinstance(step, Distinct):
        return exp.select(exp.Star()).from_(source).distinct()
    assert isinstance(step, Export | Report)
    return ordered_output(step.input, types[step.input])


def ordered_output(name: str, output: StepType) -> exp.Query:
    """A table Step's rows in a total order: its own, or every column ascending (ticket 407)."""
    keys = output.order or tuple(SortKey(column=n) for n in output.names)
    return exp.select(exp.Star()).from_(step_table(name)).order_by(*_order(keys))


def check_query(step: Check) -> exp.Query:
    """One row: whether the check broke, and the count behind it, the rows that broke it or,
    for `row_count`, the rows there are."""
    source = step_table(step.input)
    rows = exp.Count(this=exp.Star())
    if step.rule == "row_count":
        bounds: list[exp.Expr] = []
        if step.min is not None:
            bounds.append(exp.GTE(this=rows.copy(), expression=_number(step.min)))
        if step.max is not None:
            bounds.append(exp.LTE(this=rows.copy(), expression=_number(step.max)))
        broke = exp.Not(this=exp.Paren(this=exp.and_(*bounds)))
        return exp.select(broke, rows).from_(source)
    if step.rule == "unique":
        groups = (
            exp.select(exp.alias_(rows, "n", quoted=True))
            .from_(source)
            .group_by(*(column(name) for name in step.columns))
            .having(exp.GT(this=rows.copy(), expression=exp.Literal.number(1)))
        )
        total = exp.Coalesce(this=exp.Sum(this=column("n")), expressions=[exp.Literal.number(0)])
        return exp.select(exp.GT(this=total, expression=exp.Literal.number(0)), total.copy()).from_(
            exp.alias_(groups.subquery(), "g", quoted=True)
        )
    if step.rule == "not_null":
        broken = exp.or_(
            *(exp.Is(this=column(name), expression=exp.Null()) for name in step.columns)
        )
    else:
        assert step.column is not None
        outside: list[exp.Expr] = []
        if step.min is not None:
            outside.append(exp.LT(this=column(step.column), expression=_bound(step.min)))
        if step.max is not None:
            outside.append(exp.GT(this=column(step.column), expression=_bound(step.max)))
        broken = exp.or_(*outside)
    return (
        exp.select(exp.GT(this=rows, expression=exp.Literal.number(0)), rows.copy())
        .from_(source)
        .where(broken)
    )


def _bound(value: int | float | str) -> exp.Expr:
    if isinstance(value, str):
        return exp.Cast(this=exp.Literal.string(value), to=exp.DataType.build("date"))
    return _number(value)


def _number(value: int | float | str) -> exp.Expr:
    return exp.Literal.number(repr(value) if isinstance(value, float) else str(value))


def _order(keys: Sequence[SortKey]) -> list[exp.Ordered]:
    # Nulls last both ways (ticket 404); the runner also sets DuckDB's default null order.
    return [exp.Ordered(this=column(k.column), desc=k.descending, nulls_first=False) for k in keys]


def _measure(measure: Measure) -> exp.Expr:
    if measure.function == "count":
        return exp.Count(this=exp.Star() if measure.column is None else column(measure.column))
    assert measure.column is not None
    return _MEASURES[measure.function](this=column(measure.column))


def expression(node: Expression) -> exp.Expr:
    """Ticket 404's tree as SQL. Every compound operand is parenthesized, so the tree's shape is
    the evaluation order whatever the precedence rules."""
    if isinstance(node, ColumnRef):
        return column(node.name)
    if isinstance(node, LiteralValue):
        return _literal(node)
    if isinstance(node, Not):
        return exp.Not(this=_operand(node.operand))
    if isinstance(node, IsNull):
        return exp.Is(this=_operand(node.operand), expression=exp.Null())
    if isinstance(node, DaysBetween):
        return exp.Anonymous(
            this="date_diff",
            expressions=[exp.Literal.string("day"), expression(node.start), expression(node.end)],
        )
    assert isinstance(node, Binary)
    return _BINARY[node.op](this=_operand(node.left), expression=_operand(node.right))


def _operand(node: Expression) -> exp.Expr:
    compiled = expression(node)
    return exp.Paren(this=compiled) if isinstance(node, Binary | Not | IsNull) else compiled


def _literal(node: LiteralValue) -> exp.Expr:
    if node.type == "null":
        return exp.Null()
    if node.type == "boolean":
        return exp.Boolean(this=bool(node.value))
    if node.type == "text":
        return exp.Literal.string(str(node.value))
    if node.type == "date":
        return exp.Cast(this=exp.Literal.string(str(node.value)), to=exp.DataType.build("date"))
    return exp.Literal.number(str(node.value))


def render(query: exp.Expr) -> str:
    return query.sql(dialect=DIALECT)
