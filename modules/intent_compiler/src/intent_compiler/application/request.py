"""Ticket 405's front end: a Request in, one SQL query translated into an Intent, or a refusal.

The model is given the Request and the source's tables, columns, type families and Keys; never a
row or a value. Its SQL is parsed, translated into the written form and dropped, never run (ADR
0018, amended 2026-12-24); the Intent then goes through the same parser and passes as a written
one. One call, no retry (ADR 0014). A Plan it leads to is only shown: it runs after a person
approves it (ticket 406).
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
from intent_compiler.parser.lifting import LiftError, lift, output_step
from intent_compiler.parser.written_form import load_document
from intent_compiler.validation.catalog import SourceInfo

PROMPT_VERSION = 3
MAX_REQUEST = 2000
MAX_TEXT = 200  # a refusal's reason
MAX_SQL = 4000
MAX_TITLE = 100
ReasonClass = Literal["out_of_scope", "unknown_data", "ambiguous"]
FrontEndMiss = Literal["timeout", "invalid_json", "not_lifted", "invalid_ir"]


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

    answer: Literal["sql"]
    sql: str = Field(min_length=1, max_length=MAX_SQL)
    output: Literal["rows", "csv", "parquet", "page"]
    title: str = Field(max_length=MAX_TITLE)


_ANSWER: TypeAdapter[_Refusal | _Produced] = TypeAdapter(
    Annotated[_Refusal | _Produced, Field(discriminator="answer")]
)

_SYSTEM = """\
You translate a Request about one database into one read-only SQL query, or refuse.
Answer with JSON only: {"answer": "sql", "sql": "<one SELECT statement>"}, or {"answer": \
"refuse", "reason_class": "out_of_scope" | "unknown_data" | "ambiguous", "reason": "<one \
sentence>"} when the Request asks to change data, names data that is not listed, or can be read \
in more than one way. Use only the tables and columns listed.

First decide whether to refuse. Refuse when:
- out_of_scope: the Request asks to delete, update, insert or copy data, to create a table, to \
write to the database, to send or email anything, or needs what the language lacks, such as a \
rank, or the first rows of each group;
- unknown_data: it asks for data that no table or column below holds, such as a table or a \
field the database does not have;
- ambiguous: it picks rows by a vague word and gives no measure, number or date, such as \
"best", "popular", "important" or "recent". Never guess the measure or the date. Say in the \
reason what is unclear.
Otherwise answer with SQL. Beside "sql", give "output": "csv" or "parquet" when the Request \
asks for a file, "page" when it asks for a page or report, and "rows" otherwise. Asking for a \
file or a page is not a reason to refuse. "title" names the file's folder, in letters, digits \
and underscores, or is the title of the page; leave it empty for "rows"."""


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
        """The answer's JSON schema: capped strings, and enums where a value is one of a few."""
        return {
            "anyOf": [
                {
                    "type": "object",
                    "properties": {
                        "answer": {"const": "sql"},
                        "sql": {"type": "string", "maxLength": MAX_SQL},
                        "output": {"enum": ["rows", "csv", "parquet", "page"]},
                        "title": {"type": "string", "maxLength": MAX_TITLE},
                    },
                    "required": ["answer", "sql", "output", "title"],
                    "additionalProperties": False,
                },
                {
                    "type": "object",
                    "properties": {
                        "answer": {"const": "refuse"},
                        "reason_class": {"enum": ["out_of_scope", "unknown_data", "ambiguous"]},
                        "reason": {"type": "string", "maxLength": MAX_TEXT},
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
    """Ask the model for SQL, translate it into an Intent and compile that as a written one.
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
        part: str | None = None,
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
            failure_class=f"{miss}: {part}" if part else miss,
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
        document = lift(answer.sql, found)
    except LiftError as error:
        issue = Issue(
            code="not_lifted", message=f"The answer's SQL does not fit the operations: {error}."
        )
        invocation = record("failed", miss="not_lifted", part=str(error))
        return RequestOutcome(invocation, miss="not_lifted", issues=(issue,))
    document["steps"] += output_step(answer.output, answer.title, document["steps"])
    try:
        intent = load_document(document)
    except IntentRefusedError as refused:
        return RequestOutcome(
            record("failed", miss="invalid_ir"), miss="invalid_ir", issues=refused.issues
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
