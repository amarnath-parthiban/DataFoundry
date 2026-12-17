"""Ticket 409's text-to-SQL baseline: the same model, the same Request and the same tables,
asked for one SQL query or a refusal. Its SQL is scored by parsing, and on a compile case it is
also run, inside the evaluation only, under ADR 0019's guards and matched to the reference's rows
(ticket 411). Nothing outside the evaluation runs SQL a model wrote."""

import json
import threading
from typing import Any, Literal

import duckdb
import sqlglot
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from intent_compiler.application.request import MAX_REQUEST, RequestModel, RequestPrompt
from intent_compiler.compiler.sql import SOURCE_ALIAS, source_table
from intent_compiler.evaluation.cases import ReasonClass
from intent_compiler.evaluation.reference import Rows, matched_value
from intent_compiler.runtime.outcome import Limits, Source
from intent_compiler.validation.catalog import SourceInfo
from source_access import attach_read_only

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

# How the baseline's SQL did when run on a compile case (ticket 411): its rows matched the
# reference's or not, a guard refused it (scored as wrong), or the run failed.
Execution = Literal[
    "matched",
    "wrong_result",
    "refused_by_guard",
    "engine_error",
    "timeout",
    "memory_limit",
    "row_limit",
]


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
    # Set on compile cases from evaluation version 2 (ticket 411); None where nothing ran.
    execution: Execution | None = None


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


_READS = (exp.Table, exp.Subquery, exp.Values, exp.Unnest, exp.Lateral)


def guarded_query(sql: str, source: SourceInfo) -> str | None:
    """The SQL as DuckDB SQL over the attached source, or None where a guard refuses it (ADR
    0019): it must parse as exactly one SELECT that writes nothing and reads only the source's
    own tables, named as plain tables. Each is rewritten to the attached source's table.

    A FROM or JOIN reads only a table, a subquery, VALUES or UNNEST, and LATERAL or APPLY only
    a subquery: a table function is refused wherever it is written. `SELECT ... INTO` is a
    write. Each CTE gets a fresh name, used only where its own scope reads it, so a reference
    outside that scope fails to bind instead of reaching DuckDB's catalog. A type name sqlglot
    does not know is refused, since it is written back verbatim. The DuckDB SQL written must
    parse back as one such SELECT that reads only the attached source's tables and its own
    CTEs."""
    statements = _parsed(sql)
    if statements is None or len(statements) != 1 or not _select_only(statements[0]):
        return None
    query = statements[0]
    if not _shaped(query):
        return None
    tables = {t.qualified_name for t in source.tables}
    by_name = {name.rsplit(".", 1)[-1]: name for name in tables}
    ctes = list(query.find_all(exp.CTE))
    fresh = {id(cte): f"_cte_{i}" for i, cte in enumerate(ctes)}
    try:
        scopes = traverse_scope(query)
    except sqlglot.errors.SqlglotError:
        return None
    reads: dict[int, str] = {}  # each table read from a CTE in its own scope: its fresh name
    for scope in scopes:
        for table in scope.tables:
            body = None if table.db else scope.cte_sources.get(table.name)
            if body is None:
                continue
            cte = body.expression.find_ancestor(exp.CTE)
            if cte is None or id(cte) not in fresh:
                return None
            reads[id(table)] = fresh[id(cte)]
    for cte in ctes:
        cte.args["alias"].set("this", exp.to_identifier(fresh[id(cte)]))
    for table in list(query.find_all(exp.Table)):
        if not isinstance(table.this, exp.Identifier) or table.catalog:
            return None  # a table function, or another database
        if id(table) in reads:
            if not table.alias:  # columns qualified by the CTE's name still bind
                table.set("alias", exp.TableAlias(this=exp.to_identifier(table.name)))
            table.set("this", exp.to_identifier(reads[id(table)]))
            continue
        name = f"{table.db}.{table.name}" if table.db else by_name.get(table.name)
        if name not in tables:
            return None
        attached = source_table(name)
        for part in ("this", "db", "catalog"):  # keeps its alias, PIVOT and TABLESAMPLE
            table.set(part, attached.args[part])
    written = query.sql(dialect="duckdb")
    again = _parsed(written, "duckdb")
    if again is None or len(again) != 1 or not _select_only(again[0]) or not _shaped(again[0]):
        return None
    return written if _reads_only(again[0], tables, set(fresh.values())) else None


def _shaped(query: exp.Expr) -> bool:
    """A FROM or JOIN reads a table, a subquery, VALUES or UNNEST, LATERAL only a subquery,
    and no type is one sqlglot does not know."""
    for node in query.find_all(exp.From, exp.Join, exp.Lateral):
        allowed = (exp.Subquery,) if isinstance(node, exp.Lateral) else _READS
        if not isinstance(node.this, allowed):
            return False  # a table function, written after FROM, JOIN, LATERAL or APPLY
    return all(t.this != exp.DataType.Type.USERDEFINED for t in query.find_all(exp.DataType))


def _reads_only(query: exp.Expr, tables: set[str], ctes: set[str]) -> bool:
    """Every table the written SQL reads, parsed back: one of the attached source's own, or
    one of the query's CTEs by its fresh name."""
    for table in query.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            return False
        if table.catalog:
            if table.catalog != SOURCE_ALIAS or f"{table.db}.{table.name}" not in tables:
                return False
        elif table.db or table.name not in ctes:
            return False
    return True


def _parsed(sql: str, dialect: str | None = None) -> list[exp.Expr] | None:
    try:
        return [s for s in sqlglot.parse(sql, dialect=dialect) if s is not None]
    except sqlglot.errors.SqlglotError:
        return None


def _select_only(statement: exp.Expr) -> bool:
    """One SELECT that writes nothing; sqlglot's fallback for syntax it does not know, a
    Command, counts as a write."""
    return isinstance(statement, exp.Select) and statement.find(*_WRITES, exp.Into) is None


def run_query(
    query: str, source: Source, limits: Limits, max_rows: int | None = None
) -> tuple[Execution | None, Rows | None]:
    """Run a guarded query on an in-memory DuckDB with the source attached read-only and
    external access off, under the runner's limits: one thread, a memory limit, no spilling, a
    timeout from before the attach and a row limit, at most `max_rows` when given (ADR 0019).
    A call of any function DuckDB knows only as a table function, the attached source's
    extension's included, is refused. The failure, or the rows as `result_rows` gives them."""
    max_rows = limits.max_rows if max_rows is None else min(max_rows, limits.max_rows)
    connection = duckdb.connect(
        ":memory:",
        config={
            "threads": 1,
            "memory_limit": limits.memory_limit,
            "temp_directory": "",
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
        },
    )
    fired, done = threading.Event(), threading.Event()

    def watch() -> None:
        if done.wait(limits.timeout_s):
            return
        fired.set()
        while not done.is_set():  # DuckDB drops an interrupt made between statements: repeat
            connection.interrupt()
            done.wait(0.05)

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        attach_read_only(connection, source.kind, source.url, source.password)
        # After the attach, which loads its extension; it cannot be turned back on.
        connection.execute("SET enable_external_access = false")
        calls = _calls(query)
        if calls is None or calls & _table_functions(connection):
            return "refused_by_guard", None
        if fired.is_set():
            return "timeout", None
        result = connection.execute(query)
        try:
            rows = result.fetchmany(max_rows + 1)
        except (OverflowError, ValueError):  # a value Python cannot hold, a huge INTERVAL say
            return "wrong_result", None
    except duckdb.InterruptException:
        return "timeout", None
    except duckdb.OutOfMemoryException:
        return "memory_limit", None
    except duckdb.Error:
        return "engine_error", None
    finally:
        done.set()
        watcher.join()
        connection.close()
    if len(rows) > max_rows:
        return "row_limit", None
    try:
        return None, Rows(tuple(matched_value(value) for value in row) for row in rows)
    except TypeError:  # a list or struct value, which no reference row holds
        return "wrong_result", None


def execute(
    sql: str, info: SourceInfo, source: Source, expected: Rows, limits: Limits | None = None
) -> Execution:
    """The baseline's SQL for a compile case, guarded, run and matched to the reference's rows
    as a multiset, column names ignored and numbers to 6 places, as Intent Compiler's are."""
    query = guarded_query(sql, info)
    if query is None:
        return "refused_by_guard"
    # One row more than the reference already makes it wrong: fetch no further.
    failure, rows = run_query(query, source, limits or Limits(), expected.total())
    if failure == "row_limit" and (limits or Limits()).max_rows > expected.total():
        return "wrong_result"
    return failure or ("matched" if rows == expected else "wrong_result")


def _calls(query: str) -> set[str] | None:
    """The names of the functions the query calls; None unless it parses as one SELECT."""
    statements = _parsed(query, "duckdb")
    if statements is None or len(statements) != 1 or not _select_only(statements[0]):
        return None
    return {
        (f.name if isinstance(f, exp.Anonymous) else f.sql_name()).lower()
        for f in statements[0].find_all(exp.Func)
    }


def _table_functions(connection: duckdb.DuckDBPyConnection) -> set[str]:
    """Names DuckDB knows only as table functions, such as `query` or `postgres_execute`;
    a name that is also a scalar or aggregate function, such as `range`, is left out, and so
    is `unnest`, which reads only the list it is given."""
    found = connection.execute(
        "SELECT function_name FROM duckdb_functions() GROUP BY function_name"
        " HAVING bool_and(function_type IN ('table', 'table_macro'))"
    ).fetchall()
    return {str(name).lower() for (name,) in found} - {"unnest"}
