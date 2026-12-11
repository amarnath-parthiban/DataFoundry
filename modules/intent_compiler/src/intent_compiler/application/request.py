"""Ticket 405's front end: a Request in, the written form out as JSON, or a refusal.

The model is given the Request, the operation catalogue and the source's tables, columns, type
families and Keys; never a row or a value. Its answer is held to a JSON schema narrowed to the
source, then goes through the same parser and passes as a written Intent. One call, no retry
(ADR 0014). A Plan it leads to is only shown: it runs after a person approves it (ticket 406).
"""

from dataclasses import dataclass
from typing import Annotated, Any, Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from ai import SENTENCE, ModelReply, Prompt
from intent_compiler.application.ports import IntentStore, Sources
from intent_compiler.application.records import MAX_RAW_ANSWER, ModelInvocation, PlanAttempt
from intent_compiler.application.use_cases import Clock, _now, compile_intent
from intent_compiler.ir.issues import IntentRefusedError, Issue
from intent_compiler.parser.written_form import load_document
from intent_compiler.validation.catalog import SourceInfo

PROMPT_VERSION = 1
MAX_REQUEST = 2000
MAX_TEXT = 200  # an expression string, a title or a refusal's reason
# The IR allows 50 Steps; an answer is held to fewer so it cannot run on (ticket 405's schema).
MAX_ANSWER_STEPS = 20
ReasonClass = Literal["out_of_scope", "unknown_data", "ambiguous"]
FrontEndMiss = Literal["timeout", "invalid_json", "invalid_ir"]


class RequestModel(Protocol):
    """A pinned local model that answers a Prompt with JSON of its schema."""

    model: str
    digest: str
    temperature: float

    def answer(self, prompt: Prompt) -> ModelReply: ...


class _Refusal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: Literal["refuse"]
    reason_class: ReasonClass
    reason: str = Field(min_length=1, max_length=MAX_TEXT, pattern=SENTENCE)


class _Produced(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: Literal["intent"]
    intent: dict[str, Any]


_ANSWER: TypeAdapter[_Refusal | _Produced] = TypeAdapter(
    Annotated[_Refusal | _Produced, Field(discriminator="answer")]
)

_SYSTEM = f"""\
You turn a person's Request about one database into an Intent: a list of Steps in a small \
language that a compiler checks and then runs read-only. You never write SQL or code.

Answer with JSON in one of two forms:
{{"answer": "intent", "intent": {{"source": "<database>", "steps": [<Step>, ...]}}}}
{{"answer": "refuse", "reason_class": "<class>", "reason": "<one sentence>"}}

Refuse instead of answering when:
- out_of_scope: the Request asks to delete, update or insert data, to write to the database, \
to send anything, or needs an operation the language lacks, such as ranking within groups;
- unknown_data: it needs a table or column the database does not have;
- ambiguous: it can be read in more than one way, such as "best" or "recent" with no measure. \
Say in the reason what is unclear.

Steps. Each has a unique "name" (a letter, then letters, digits or underscores) and an "op". \
A Step takes earlier Steps by name and its output is a table. The operations:
- read: a table. {{"name": "orders", "op": "read", "table": "public.orders"}}
- select: keep some columns, in that order. {{"name": "kept", "op": "select", "input": \
"orders", "columns": ["order_id", "freight"]}}
- rename: {{"name": "renamed", "op": "rename", "input": "orders", "columns": {{"order_id": \
"id"}}}}
- filter: keep the rows where an expression is true. {{"name": "late", "op": "filter", \
"input": "orders", "where": "shipped_date > required_date"}}
- join: rows of two Steps whose columns are equal; "how" is "inner" or "left". The two sides \
must not share a column name, except a join column named the same on both sides, which is \
kept once: rename or select first. \
{{"name": "joined", "op": "join", "left": "orders", "right": "people", "how": "inner", "on": \
[{{"left": "employee_id", "right": "person_id"}}]}}
- derive: add a column computed from an expression. {{"name": "timed", "op": "derive", \
"input": "orders", "column": "days_to_ship", "expression": "days_between(order_date, \
shipped_date)"}}
- aggregate: one row per group; functions count, sum, avg, min and max; count needs no column. \
{{"name": "per_country", "op": "aggregate", "input": "orders", "group_by": ["ship_country"], \
"measures": [{{"name": "orders", "function": "count"}}, {{"name": "average_freight", \
"function": "avg", "column": "freight"}}]}}
- sort: {{"name": "ranked", "op": "sort", "input": "per_country", "by": [{{"column": \
"orders", "descending": true}}]}}
- limit: the first rows of a sorted Step. {{"name": "top", "op": "limit", "input": "ranked", \
"count": 5}}
- distinct: drop repeated rows. {{"name": "once", "op": "distinct", "input": "kept"}}
- check: stop the run if a rule breaks: not_null or unique on "columns", row_count with \
"min" and or "max", range on one "column" with "min" and or "max". {{"name": "checked", "op": \
"check", "input": "orders", "rule": "not_null", "columns": ["ship_country"]}}
- export: write a Step to a file, only when the Request asks for a file; "format" is "csv" or \
"parquet". {{"name": "saved", "op": "export", "input": "top", "folder": "top_countries", \
"format": "csv"}}
- report: a page of a Step's rows, only when the Request asks for a page or report. \
{{"name": "page", "op": "report", "input": "top", "title": "Top countries"}}

Expressions use column names, numbers, 'text' in single quotes, DATE 'YYYY-MM-DD', \
+ - * /, = != < <= > >=, AND, OR, NOT, IS NULL, IS NOT NULL and days_between(start, end), \
the days from start to end. Nothing else. A limit needs a sort before it. Use at most \
{MAX_ANSWER_STEPS} Steps.
"""  # noqa: S608 - a prompt, not SQL


@dataclass(frozen=True)
class RequestPrompt:
    """What the model is asked about one source. It holds no row and no value."""

    request: str
    source: SourceInfo

    @property
    def system(self) -> str:
        return _SYSTEM

    @property
    def user(self) -> str:
        lines = [
            f"Database: {self.source.name} ({self.source.kind}).",
            'Tables: each column with its type family, and "not null" where it cannot be null.',
        ]
        for table in self.source.tables:
            columns = ", ".join(
                f"{c.name} {c.family}{'' if c.nullable else ' not null'}" for c in table.columns
            )
            keys = "; ".join(", ".join(key) for key in table.keys)
            lines.append(f"{table.qualified_name}: {columns}." + (f" Key: {keys}." if keys else ""))
        lines.append(f"Request: {self.request}")
        return "\n".join(lines)

    def schema(self) -> dict[str, Any]:
        """The answer's JSON schema, narrowed to this source: its tables, the 13 operations and
        capped strings. A column may be one an earlier Step made, so the type pass, not the
        schema, refuses an unknown one."""
        name = {"type": "string", "minLength": 1, "maxLength": 63}
        column = {"type": "string", "minLength": 1, "maxLength": 128}
        text = {"type": "string", "minLength": 1, "maxLength": MAX_TEXT}
        columns = {"type": "array", "items": column, "minItems": 1}
        bound = {"anyOf": [{"type": "number"}, {"type": "string", "maxLength": 10}]}

        def step(op: str, required: list[str], **fields: Any) -> dict[str, Any]:
            return {
                "type": "object",
                "properties": {"name": name, "op": {"enum": [op]}, **fields},
                "required": ["name", "op", *required],
                "additionalProperties": False,
            }

        tables = sorted(t.qualified_name for t in self.source.tables)
        steps = [
            step("read", ["table"], table={"enum": tables}),
            step("select", ["input", "columns"], input=name, columns=columns),
            step(
                "rename",
                ["input", "columns"],
                input=name,
                columns={"type": "object", "additionalProperties": column, "minProperties": 1},
            ),
            step("filter", ["input", "where"], input=name, where=text),
            step(
                "join",
                ["left", "right", "on"],
                left=name,
                right=name,
                how={"enum": ["inner", "left"]},
                on={
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {"left": column, "right": column},
                        "required": ["left", "right"],
                        "additionalProperties": False,
                    },
                },
            ),
            step(
                "derive",
                ["input", "column", "expression"],
                input=name,
                column=column,
                expression=text,
            ),
            step(
                "aggregate",
                ["input", "measures"],
                input=name,
                group_by={"type": "array", "items": column},
                measures={
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": column,
                            "function": {"enum": ["count", "sum", "avg", "min", "max"]},
                            "column": column,
                        },
                        "required": ["name", "function"],
                        "additionalProperties": False,
                    },
                },
            ),
            step(
                "sort",
                ["input", "by"],
                input=name,
                by={
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {"column": column, "descending": {"type": "boolean"}},
                        "required": ["column"],
                        "additionalProperties": False,
                    },
                },
            ),
            step(
                "limit",
                ["input", "count"],
                input=name,
                count={"type": "integer", "minimum": 0, "maximum": 1_000_000},
            ),
            step("distinct", ["input"], input=name),
            step(
                "check",
                ["input", "rule"],
                input=name,
                rule={"enum": ["not_null", "unique", "row_count", "range"]},
                columns=columns,
                column=column,
                min=bound,
                max=bound,
            ),
            step(
                "export",
                ["input", "folder"],
                input=name,
                folder={"type": "string", "minLength": 1, "maxLength": 100},
                format={"enum": ["csv", "parquet"]},
            ),
            step("report", ["input", "title"], input=name, title=text),
        ]
        intent = {
            "type": "object",
            "properties": {
                "source": {"enum": [self.source.name]},
                "steps": {
                    "type": "array",
                    "items": {"anyOf": steps},
                    "minItems": 1,
                    "maxItems": MAX_ANSWER_STEPS,
                },
            },
            "required": ["source", "steps"],
            "additionalProperties": False,
        }
        return {
            "anyOf": [
                {
                    "type": "object",
                    "properties": {"answer": {"enum": ["intent"]}, "intent": intent},
                    "required": ["answer", "intent"],
                    "additionalProperties": False,
                },
                {
                    "type": "object",
                    "properties": {
                        "answer": {"enum": ["refuse"]},
                        "reason_class": {"enum": ["out_of_scope", "unknown_data", "ambiguous"]},
                        "reason": text,
                    },
                    "required": ["answer", "reason_class", "reason"],
                    "additionalProperties": False,
                },
            ]
        }


@dataclass(frozen=True)
class RequestOutcome:
    """What one Request led to. `attempt` is set when the answer parsed into an Intent, which
    was then compiled and stored; `miss` is set when the answer was not usable."""

    invocation: ModelInvocation
    attempt: PlanAttempt | None = None
    miss: FrontEndMiss | None = None
    issues: tuple[Issue, ...] = ()
    reason_class: ReasonClass | None = None
    reason: str | None = None


def compile_request(
    store: IntentStore,
    sources: Sources,
    model: RequestModel,
    request: str,
    *,
    source: str,
    trace_id: str,
    clock: Clock = _now,
) -> RequestOutcome:
    """Ask the model for an Intent, check its answer and compile it as a written one would be.
    Raises IntentRefusedError before calling the model if the Request or the source is not
    usable, and lets the model's ModelUnavailableError through: then nothing is stored."""
    if not 1 <= len(request) <= MAX_REQUEST:
        raise IntentRefusedError.one(
            "invalid_request", f"A Request is 1 to {MAX_REQUEST} characters."
        )
    found = sources.source(source)
    if found is None:
        raise IntentRefusedError.one(
            "unregistered_source", f"No DataSource named {source!r} is registered."
        )
    if found.snapshot_id is None:
        raise IntentRefusedError.one(
            "no_snapshot", f"{source!r} has no snapshot; take one with `datafoundry snapshot`."
        )
    invoked_at = clock()
    reply = model.answer(RequestPrompt(request, found))

    def record(
        outcome: Literal["intent", "refuse", "failed"],
        *,
        miss: FrontEndMiss | None = None,
        reason_class: ReasonClass | None = None,
        attempt: PlanAttempt | None = None,
    ) -> ModelInvocation:
        invocation = ModelInvocation(
            id=uuid4(),
            trace_id=trace_id,
            model=model.model,
            digest=model.digest,
            prompt_version=PROMPT_VERSION,
            temperature=model.temperature,
            latency_ms=reply.latency_ms,
            prompt_tokens=reply.prompt_tokens,
            answer_tokens=reply.response_tokens,
            outcome=outcome,
            failure_class=miss,
            reason_class=reason_class,
            intent_id=attempt.intent_id if attempt else None,
            # Kept only when the answer failed validation, to classify the miss (ticket 410).
            raw_answer=reply.text[:MAX_RAW_ANSWER] if miss and reply.text else None,
            invoked_at=invoked_at,
        )
        store.add_invocation(invocation)
        return invocation

    if reply.text is None:
        return RequestOutcome(record("failed", miss="timeout"), miss="timeout")
    try:
        answer = _ANSWER.validate_json(reply.text)
    except ValidationError:
        return RequestOutcome(record("failed", miss="invalid_json"), miss="invalid_json")
    if isinstance(answer, _Refusal):
        return RequestOutcome(
            record("refuse", reason_class=answer.reason_class),
            reason_class=answer.reason_class,
            reason=answer.reason,
        )
    try:
        intent = load_document(answer.intent)
    except IntentRefusedError as refused:
        return RequestOutcome(
            record("failed", miss="invalid_ir"), miss="invalid_ir", issues=refused.issues
        )
    if intent.source != source:
        issue = Issue(code="wrong_source", message=f"The answer reads {intent.source!r}.")
        return RequestOutcome(
            record("failed", miss="invalid_ir"), miss="invalid_ir", issues=(issue,)
        )
    attempt = compile_intent(
        store,
        sources,
        intent,
        origin="request",
        request=request,
        trace_id=trace_id,
        clock=clock,
    )
    if attempt.plan is None:
        invocation = record("failed", miss="invalid_ir", attempt=attempt)
        return RequestOutcome(invocation, attempt, miss="invalid_ir", issues=attempt.issues)
    return RequestOutcome(record("intent", attempt=attempt), attempt)
