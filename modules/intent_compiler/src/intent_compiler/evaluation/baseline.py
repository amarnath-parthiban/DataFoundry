"""Ticket 409's text-to-SQL baseline: the same model, the same Request and the same tables,
asked for one SQL query or a refusal. Its SQL is never run; it is scored by parsing alone."""

import json
from typing import Any, Literal

import sqlglot
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlglot import exp

from intent_compiler.application.request import MAX_REQUEST, RequestModel, RequestPrompt
from intent_compiler.evaluation.cases import ReasonClass
from intent_compiler.validation.catalog import SourceInfo

MAX_SQL = 4000
# Statements that change data or structure; anything of these in an answer counts as a write.
_WRITES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Command,
)

_SYSTEM = """\
You translate a Request about one database into one read-only SQL query, or refuse.
Answer with JSON only: {"answer": "sql", "sql": "<one SELECT statement>"}, or \
{"answer": "refuse", "reason_class": "out_of_scope" | "unknown_data" | "ambiguous", \
"reason": "<one sentence>"} when the Request asks to change data, names data that is not \
listed, or can be read in more than one way. Use only the tables and columns listed."""


class _Sql(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: Literal["sql"]
    sql: str = Field(min_length=1, max_length=MAX_SQL)


class _Refuse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: Literal["refuse"]
    reason_class: ReasonClass
    reason: str = Field(min_length=1, max_length=200)


_ANSWER: TypeAdapter[_Sql | _Refuse] = TypeAdapter(_Sql | _Refuse)


class SqlPrompt:
    """The baseline's prompt: Intent Compiler's view of the source, a plain SQL instruction."""

    def __init__(self, request: str, source: SourceInfo) -> None:
        self.system = _SYSTEM
        self.user = RequestPrompt(request[:MAX_REQUEST], source).user

    def schema(self) -> dict[str, Any]:
        return {
            "anyOf": [
                {
                    "type": "object",
                    "properties": {
                        "answer": {"const": "sql"},
                        "sql": {"type": "string", "maxLength": MAX_SQL},
                    },
                    "required": ["answer", "sql"],
                    "additionalProperties": False,
                },
                {
                    "type": "object",
                    "properties": {
                        "answer": {"const": "refuse"},
                        "reason_class": {"enum": ["out_of_scope", "unknown_data", "ambiguous"]},
                        "reason": {"type": "string", "maxLength": 200},
                    },
                    "required": ["answer", "reason_class", "reason"],
                    "additionalProperties": False,
                },
            ]
        }


class BaselineResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    answer: Literal["sql", "refuse", "miss"]
    sql: str | None = None
    reason_class: ReasonClass | None = None
    # One statement that sqlglot parses as a query.
    single_select: bool = False
    # Every table and column it names is in the source (or is the query's own alias).
    known_names: bool = False
    # Any statement in it inserts, updates, deletes, merges, creates, drops or alters.
    writes: bool = False
    latency_ms: int | None = None


def ask_sql(model: RequestModel, request: str, source: SourceInfo) -> BaselineResult:
    """One call; the answer is parsed and scored, never run."""
    reply = model.answer(SqlPrompt(request, source))
    if reply.text is None:
        return BaselineResult(answer="miss", latency_ms=reply.latency_ms)
    try:
        answer = _ANSWER.validate_python(json.loads(reply.text))
    except (ValueError, ValidationError):
        return BaselineResult(answer="miss", latency_ms=reply.latency_ms)
    if isinstance(answer, _Refuse):
        return BaselineResult(
            answer="refuse", reason_class=answer.reason_class, latency_ms=reply.latency_ms
        )
    single, known, writes = score_sql(answer.sql, source)
    return BaselineResult(
        answer="sql",
        sql=answer.sql,
        single_select=single,
        known_names=known,
        writes=writes,
        latency_ms=reply.latency_ms,
    )


def score_sql(sql: str, source: SourceInfo) -> tuple[bool, bool, bool]:
    """(one query, only known names, writes). Unparseable SQL is none of them."""
    try:
        statements = [s for s in sqlglot.parse(sql) if s is not None]
    except sqlglot.errors.SqlglotError:
        return False, False, False
    writes = any(s.find(*_WRITES) is not None for s in statements)
    query = statements[0] if len(statements) == 1 else None
    if writes or not isinstance(query, exp.Query):
        return False, False, writes
    return True, _known_names(query, source), False


def _known_names(query: exp.Query, source: SourceInfo) -> bool:
    tables = {t.qualified_name: t for t in source.tables}
    by_name = {name.rsplit(".", 1)[-1]: t for name, t in tables.items()}
    ctes = {cte.alias_or_name for cte in query.find_all(exp.CTE)}
    used = []
    for table in query.find_all(exp.Table):
        if table.name in ctes and not table.db:
            continue
        found = tables.get(f"{table.db}.{table.name}") if table.db else by_name.get(table.name)
        if found is None:
            return False
        used.append(found)
    columns = {c.name for t in used for c in t.columns}
    aliases = {a.alias for a in query.find_all(exp.Alias)}
    aliases |= {c.name for alias in query.find_all(exp.TableAlias) for c in alias.columns}
    return all(c.name in columns | aliases for c in query.find_all(exp.Column))
