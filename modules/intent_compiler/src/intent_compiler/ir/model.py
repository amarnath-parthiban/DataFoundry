"""The IR of ticket 404: an Intent is one DataSource and an ordered list of Steps.

Frozen Pydantic models, unknown fields forbidden, Steps a discriminated union on `op` and
expressions a discriminated union on `kind`. Expressions are trees, never text: the written form
may spell one as a string, which the parser turns into a tree before these models see it.
Which Step names which, and every type, is checked by the validation passes (ticket 406).
"""

import datetime
import hashlib
import json
import re
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
    model_validator,
)

SCHEMA_VERSION: Literal[1] = 1
MAX_STEPS = 50

StepName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_]*$", max_length=63)]
# A source's own name, so any text; it reaches SQL only as a quoted identifier (ticket 407).
ColumnName = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- Expressions -------------------------------------------------------------------------------

LiteralType = Literal["integer", "decimal", "text", "boolean", "date", "null"]
ArithmeticOp = Literal["+", "-", "*", "/"]
ComparisonOp = Literal["=", "!=", "<", "<=", ">", ">="]
LogicalOp = Literal["and", "or"]
_DECIMAL = re.compile(r"^-?\d+\.\d+$")


class ColumnRef(_Frozen):
    kind: Literal["column"] = "column"
    name: ColumnName


class LiteralValue(_Frozen):
    """A typed literal. A decimal is kept as its digits and a date as `YYYY-MM-DD`, so both
    survive JSON exactly."""

    kind: Literal["literal"] = "literal"
    type: LiteralType
    value: StrictBool | StrictInt | StrictStr | None = None

    @model_validator(mode="after")
    def _value_fits_type(self) -> "LiteralValue":
        value = self.value
        fits = {
            "integer": isinstance(value, int) and not isinstance(value, bool),
            "decimal": isinstance(value, str) and bool(_DECIMAL.match(value)),
            "text": isinstance(value, str),
            "boolean": isinstance(value, bool),
            "date": isinstance(value, str) and _is_date(value),
            "null": value is None,
        }[self.type]
        if not fits:
            raise ValueError(f"the value does not fit the literal type {self.type}")
        return self

    def as_python(self) -> int | Decimal | str | bool | datetime.date | None:
        if self.type == "decimal":
            return Decimal(str(self.value))
        if self.type == "date":
            return datetime.date.fromisoformat(str(self.value))
        return self.value


def _is_date(value: str) -> bool:
    try:
        return datetime.date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


class Binary(_Frozen):
    kind: Literal["binary"] = "binary"
    op: ArithmeticOp | ComparisonOp | LogicalOp
    left: "Expression"
    right: "Expression"


class Not(_Frozen):
    kind: Literal["not"] = "not"
    operand: "Expression"


class IsNull(_Frozen):
    kind: Literal["is_null"] = "is_null"
    operand: "Expression"


class DaysBetween(_Frozen):
    """Whole days from `start` to `end`: `end` minus `start`."""

    kind: Literal["days_between"] = "days_between"
    start: "Expression"
    end: "Expression"


Expression = Annotated[
    ColumnRef | LiteralValue | Binary | Not | IsNull | DaysBetween, Field(discriminator="kind")
]

for _model in (Binary, Not, IsNull, DaysBetween):
    _model.model_rebuild()


# --- Steps -------------------------------------------------------------------------------------


class _Step(_Frozen):
    name: StepName


class Read(_Step):
    """A table or view of the source by its qualified name, `<schema>.<name>`."""

    op: Literal["read"]
    table: Annotated[str, StringConstraints(min_length=1, max_length=255)]


class Select(_Step):
    op: Literal["select"]
    input: StepName
    columns: tuple[ColumnName, ...] = Field(min_length=1)


class Rename(_Step):
    """Renames columns by a mapping of old name to new name."""

    op: Literal["rename"]
    input: StepName
    columns: dict[ColumnName, ColumnName] = Field(min_length=1)


class Filter(_Step):
    """Keeps the rows where `where` is true; a null result drops the row."""

    op: Literal["filter"]
    input: StepName
    where: Expression


class JoinPair(_Frozen):
    left: ColumnName
    right: ColumnName


class Join(_Step):
    """The left columns, then the right ones. A right key named as its left key is dropped."""

    op: Literal["join"]
    left: StepName
    right: StepName
    how: Literal["inner", "left"] = "inner"
    on: tuple[JoinPair, ...] = Field(min_length=1)


class Derive(_Step):
    op: Literal["derive"]
    input: StepName
    column: ColumnName
    expression: Expression


MeasureFunction = Literal["count", "sum", "avg", "min", "max"]


class Measure(_Frozen):
    """`count` with no column counts rows; every other function names a column."""

    name: ColumnName
    function: MeasureFunction
    column: ColumnName | None = None

    @model_validator(mode="after")
    def _column_given(self) -> "Measure":
        if self.column is None and self.function != "count":
            raise ValueError(f"{self.function} needs a column")
        return self


class Aggregate(_Step):
    op: Literal["aggregate"]
    input: StepName
    group_by: tuple[ColumnName, ...] = ()
    measures: tuple[Measure, ...] = Field(min_length=1)


class SortKey(_Frozen):
    column: ColumnName
    descending: bool = False


class Sort(_Step):
    """Nulls last. The compiler adds every other column as a tie-breaker (ticket 407)."""

    op: Literal["sort"]
    input: StepName
    by: tuple[SortKey, ...] = Field(min_length=1)


class Limit(_Step):
    """The first `count` rows of a `sort`."""

    op: Literal["limit"]
    input: StepName
    count: int = Field(ge=0, le=1_000_000)


class Distinct(_Step):
    op: Literal["distinct"]
    input: StepName


CheckRule = Literal["not_null", "unique", "row_count", "range"]
Bound = StrictInt | StrictFloat | StrictStr


class Check(_Step):
    """Passes its input through unchanged; a broken check stops the run (ticket 407).

    `not_null` and `unique` take `columns`; `row_count` takes `min` and or `max` rows; `range`
    takes a `column` and `min` and or `max`, numbers or `YYYY-MM-DD` dates.
    """

    op: Literal["check"]
    input: StepName
    rule: CheckRule
    columns: tuple[ColumnName, ...] = ()
    column: ColumnName | None = None
    min: Bound | None = None
    max: Bound | None = None

    @model_validator(mode="after")
    def _arguments_fit_rule(self) -> "Check":
        if self.rule in ("not_null", "unique"):
            if not self.columns or self.column is not None or (self.min, self.max) != (None, None):
                raise ValueError(f"{self.rule} takes only columns")
        elif self.rule == "row_count":
            if self.columns or self.column is not None:
                raise ValueError("row_count takes only min and max")
            if self.min is None and self.max is None:
                raise ValueError("row_count needs min or max")
            for bound in (self.min, self.max):
                if bound is not None and (not isinstance(bound, int) or bound < 0):
                    raise ValueError("row_count bounds are whole numbers of rows")
        else:
            if self.column is None or self.columns:
                raise ValueError("range takes one column")
            if self.min is None and self.max is None:
                raise ValueError("range needs min or max")
            for bound in (self.min, self.max):
                if isinstance(bound, str) and not _is_date(bound):
                    raise ValueError("a range bound is a number or a YYYY-MM-DD date")
        return self


class Export(_Step):
    """Writes its input into a new folder under the run's `--out` (ticket 406). `duckdb` and
    `sqlite` make an ExportDatabase: a new file with one table, `data` (ticket 414)."""

    op: Literal["export"]
    input: StepName
    folder: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    format: Literal["csv", "parquet", "duckdb", "sqlite"] = "csv"


class Report(_Step):
    """An offline HTML page of its input."""

    op: Literal["report"]
    input: StepName
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)]


Step = Annotated[
    Read
    | Select
    | Rename
    | Filter
    | Join
    | Derive
    | Aggregate
    | Sort
    | Limit
    | Distinct
    | Check
    | Export
    | Report,
    Field(discriminator="op"),
]
OPERATIONS: tuple[str, ...] = (
    "read",
    "select",
    "rename",
    "filter",
    "join",
    "derive",
    "aggregate",
    "sort",
    "limit",
    "distinct",
    "check",
    "export",
    "report",
)
SINKS = frozenset({"export", "report"})


class Intent(_Frozen):
    schema_version: Literal[1] = SCHEMA_VERSION
    source: Annotated[str, StringConstraints(min_length=1, max_length=255)]
    steps: tuple[Step, ...] = Field(min_length=1, max_length=MAX_STEPS)


def inputs(step: Step) -> tuple[str, ...]:
    """The Steps a Step reads, in order; none for a `read`."""
    if isinstance(step, Read):
        return ()
    if isinstance(step, Join):
        return (step.left, step.right)
    return (step.input,)


def canonical_json(intent: Intent) -> str:
    return json.dumps(
        intent.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def intent_hash(intent: Intent) -> str:
    """SHA-256 of the canonical JSON: equal Intents have one hash (ticket 404)."""
    return hashlib.sha256(canonical_json(intent).encode()).hexdigest()
