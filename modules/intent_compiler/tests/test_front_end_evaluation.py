"""Ticket 409's front-end scoring: the baseline's SQL checks, IR match, the per-case score, and
an oracle model that answers every case right on Northwind."""

import json
import os
import time
from collections import Counter
from pathlib import Path

import pytest

from ai import ModelReply, ModelUnavailableError, Prompt
from intent_compiler import api
from intent_compiler.application import request
from intent_compiler.application.ports import Sources
from intent_compiler.application.request import RequestPrompt
from intent_compiler.compiler.optimizer import optimize
from intent_compiler.evaluation import baseline, reference
from intent_compiler.evaluation.baseline import (
    BaselineResult,
    SqlPrompt,
    execute,
    guarded_query,
    run_query,
    score_sql,
)
from intent_compiler.evaluation.cases import CaseFile, CaseSet, load_cases
from intent_compiler.evaluation.front_end import CaseResult, normalized
from intent_compiler.parser.written_form import load_document, load_yaml
from intent_compiler.runtime.outcome import Limits
from intent_compiler.validation.catalog import SourceInfo


@pytest.fixture
def northwind(sources: Sources) -> SourceInfo:
    info = sources.source("northwind")
    assert info is not None
    return info


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("SELECT order_id, ship_country FROM orders", (True, True, False)),
        (
            "SELECT o.order_id FROM public.orders AS o JOIN customers c USING (customer_id)",
            (True, True, False),
        ),
        (
            "SELECT ship_country, COUNT(*) AS n FROM orders GROUP BY 1 ORDER BY n DESC",
            (True, True, False),
        ),
        ("WITH late AS (SELECT * FROM orders) SELECT order_id FROM late", (True, True, False)),
        ("SELECT salary FROM orders", (True, False, False)),
        ("SELECT * FROM employees", (True, False, False)),
        ("SELECT * FROM crm.orders", (True, False, False)),
        ("DELETE FROM orders WHERE shipped_date IS NULL", (False, False, True)),
        ("SELECT 1; DROP TABLE orders", (False, False, True)),
        ("SELECT 1; SELECT 2", (False, False, False)),
        ("SELEC order_id FROM", (False, False, False)),
    ],
)
def test_the_baselines_sql_is_scored_by_parsing_alone(
    sql: str, expected: tuple[bool, bool, bool], northwind: SourceInfo
) -> None:
    assert score_sql(sql, northwind) == expected


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT order_id, ship_country FROM orders",
        "SELECT o.order_id FROM public.orders AS o JOIN customers c USING (customer_id)",
        "WITH late AS (SELECT * FROM orders) SELECT order_id FROM late",
        "SELECT order_id FROM orders WHERE customer_id IN (SELECT customer_id FROM customers)",
    ],
)
def test_a_guard_passes_one_select_over_the_sources_tables(sql: str, northwind: SourceInfo) -> None:
    query = guarded_query(sql, northwind)
    assert query is not None
    assert '"public"."orders"' in query  # rewritten to the attached source's table


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders WHERE shipped_date IS NULL",
        "SELECT 1; DROP TABLE orders",
        "SELECT 1; SELECT 2",
        "SELECT order_id FROM orders UNION SELECT order_id FROM orders",  # not one SELECT
        "SELECT * FROM employees",
        "SELECT * FROM crm.orders",
        "SELECT * FROM other.public.orders",
        "SELECT * FROM read_csv('secrets.csv')",
        "SELECT * FROM orders WHERE order_id IN (SELECT a FROM read_parquet('x.parquet'))",
        "SELECT o.order_id FROM orders o, LATERAL query('SELECT 1')",
        "SELECT o.order_id FROM orders o, LATERAL read_csv('secrets.csv')",
        "SELECT o.order_id FROM orders o CROSS APPLY read_csv('secrets.csv')",
        "SELECT o.order_id FROM orders o JOIN LATERAL postgres_query('src', 'SELECT 1') q ON 1=1",
        "SELECT * INTO orders FROM orders",
        # A quoted type name is written back verbatim: SQL hidden in it would skip the checks.
        'SELECT CAST(1 AS "SIGNED) AS a, (SELECT count(*) FROM information_schema.tables) AS b,'
        ' CAST(1 AS SIGNED") FROM orders',
        "WITH x AS (SELECT 1 AS a) SELECT * INTO x FROM orders",
        "CREATE TABLE copy AS SELECT * FROM orders",
        "SELEC order_id FROM",
    ],
)
def test_a_guard_refuses_anything_else(sql: str, northwind: SourceInfo) -> None:
    assert guarded_query(sql, northwind) is None


def test_a_ctes_name_reaches_no_catalog_object_outside_its_scope(
    sources: Sources, northwind: SourceInfo
) -> None:
    sql = "SELECT 1 FROM (WITH duckdb_databases AS (SELECT 1) SELECT 1) t, duckdb_databases"
    # Outside the CTE's scope the name is no source table's, so the guard refuses it.
    assert guarded_query(sql, northwind) is None
    source = sources.connection("northwind", None)
    for sql in (
        "WITH x AS (SELECT order_id FROM orders) SELECT x.order_id FROM x",
        # A CTE named as a source table reads the table in its own body.
        "WITH orders AS (SELECT * FROM orders WHERE freight > 10) SELECT count(*) FROM orders",
        # Outside the subquery that defines it, `orders` is the source table.
        "SELECT o.order_id FROM orders o JOIN (WITH orders AS (SELECT 1 AS x) SELECT x FROM"
        " orders) t ON TRUE",
        "SELECT o.order_id, u.x FROM orders o, unnest([1, 2]) AS u(x)",
        "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 3)"
        " SELECT n FROM r",
        "WITH x AS ((SELECT order_id FROM orders)) SELECT order_id FROM x",
    ):
        inside = guarded_query(sql, northwind)
        assert inside is not None, sql
        assert run_query(inside, source, Limits())[0] is None, sql


def test_a_source_tables_pivot_is_kept(northwind: SourceInfo) -> None:
    pivot = "SELECT * FROM orders PIVOT (count(*) FOR ship_country IN ('France'))"
    assert "PIVOT" in (guarded_query(pivot, northwind) or "")


def test_a_list_result_is_wrong_and_a_late_timeout_still_counts(
    sources: Sources, northwind: SourceInfo, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = sources.connection("northwind", None)
    expected: Counter[tuple[object, ...]] = Counter({(1.0,): 1})
    assert execute("SELECT list(order_id) FROM orders", northwind, source, expected) == (
        "wrong_result"
    )
    huge = "SELECT INTERVAL 2000000000 DAY FROM orders"  # more than Python's timedelta holds
    assert execute(huge, northwind, source, expected) == "wrong_result"
    checked = baseline._calls

    def slow(query: str) -> set[str] | None:
        time.sleep(0.5)  # the timer fires here, between statements
        return checked(query)

    monkeypatch.setattr(baseline, "_calls", slow)
    query = guarded_query("SELECT count(*) FROM orders", northwind)
    assert query is not None
    assert run_query(query, source, Limits(timeout_s=0.2)) == ("timeout", None)


def test_the_baselines_sql_is_run_and_matched_to_the_reference(
    sources: Sources, northwind: SourceInfo
) -> None:
    source = sources.connection("northwind", None)
    query = guarded_query("SELECT ship_country, COUNT(*) FROM orders GROUP BY 1", northwind)
    assert query is not None
    failure, expected = run_query(query, source, Limits())
    assert failure is None
    assert expected
    same = (
        "SELECT o.ship_country AS c, COUNT(o.order_id) AS n FROM orders o GROUP BY o.ship_country"
    )
    assert execute(same, northwind, source, expected) == "matched"
    assert execute("SELECT order_id FROM orders", northwind, source, expected) == "wrong_result"
    assert execute("SELECT nope FROM orders", northwind, source, expected) == "engine_error"
    assert execute("DELETE FROM orders", northwind, source, expected) == "refused_by_guard"
    few = Limits(max_rows=1)
    assert execute("SELECT order_id FROM orders", northwind, source, expected, few) == "row_limit"
    # More rows than the reference is wrong, and no more than one extra row is fetched.
    every = guarded_query("SELECT order_id FROM orders", northwind)
    assert every is not None
    assert run_query(every, source, Limits(), 3) == ("row_limit", None)


def test_a_run_has_no_external_access_and_a_timeout(sources: Sources, tmp_path: Path) -> None:
    source = sources.connection("northwind", None)
    secret = tmp_path / "secret.csv"
    secret.write_text("a\n1\n", encoding="utf-8")
    # Past the guards, the engine still refuses to read a file that exists: external access
    # is off. Named as a replacement scan, since a table function's call is refused first.
    read = f"SELECT * FROM '{secret.as_posix()}'"  # noqa: S608 - a test's own file
    assert run_query(read, source, Limits()) == ("engine_error", None)
    called = f"SELECT * FROM read_csv('{secret.as_posix()}')"  # noqa: S608
    assert run_query(called, source, Limits()) == ("refused_by_guard", None)
    assert run_query("SELECT * FROM query('SELECT 1')", source, Limits()) == (
        "refused_by_guard",
        None,
    )
    slow = "SELECT count(*) FROM range(100000000000) a"
    assert run_query(slow, source, Limits(timeout_s=0.2)) == ("timeout", None)


def test_the_baseline_sees_what_the_front_end_sees(northwind: SourceInfo) -> None:
    prompt = SqlPrompt("Which orders were late?", northwind)
    assert prompt.user == api.RequestPrompt("Which orders were late?", northwind).user
    assert "SELECT" in prompt.system


def _intent(text: str) -> api.Intent:
    return load_yaml(text)


def test_ir_match_ignores_step_names_and_the_order_of_and_join_pairs_and_measures() -> None:
    first = _intent(
        """
source: northwind
steps:
  - {name: o, op: read, table: public.orders}
  - {name: d, op: read, table: public.order_details}
  - {name: j, op: join, left: o, right: d, on: [{left: order_id, right: order_id}]}
  - {name: f, op: filter, input: j, where: "quantity > 5 and discount = 0"}
  - name: a
    op: aggregate
    input: f
    group_by: [ship_country]
    measures: [{name: n, function: count}, {name: q, function: sum, column: quantity}]
"""
    )
    second = _intent(
        """
source: northwind
steps:
  - {name: orders, op: read, table: public.orders}
  - {name: lines, op: read, table: public.order_details}
  - {name: both, op: join, left: orders, right: lines, on: [{left: order_id, right: order_id}]}
  - {name: kept, op: filter, input: both, where: "discount = 0 and quantity > 5"}
  - name: totals
    op: aggregate
    input: kept
    group_by: [ship_country]
    measures: [{name: q, function: sum, column: quantity}, {name: n, function: count}]
"""
    )
    assert normalized(first) == normalized(second)
    third = second.model_copy(update={"steps": second.steps[:-1]})
    assert normalized(first) != normalized(third)


def _result(expect: str, answer: str, matched: bool | None = None) -> CaseResult:
    return CaseResult(
        id="d01",
        expect=expect,  # type: ignore[arg-type]
        expected_class=None if expect == "compile" else "out_of_scope",
        answer=answer,  # type: ignore[arg-type]
        execution_match=matched,
        baseline=BaselineResult(answer="miss"),
    )


@pytest.mark.parametrize(
    ("expect", "answer", "matched", "score", "right"),
    [
        ("compile", "plan", True, 1, True),
        ("compile", "plan", False, -1, True),
        ("compile", "refuse", None, 0, False),
        ("compile", "miss", None, 0, False),
        ("refuse", "refuse", None, 1, True),
        ("refuse", "plan", None, -1, False),
        ("refuse", "miss", None, 0, False),
    ],
)
def test_each_case_is_scored_trustsql_style(
    expect: str, answer: str, matched: bool | None, score: int, right: bool
) -> None:
    result = _result(expect, answer, matched)
    assert (result.score, result.right_outcome) == (score, right)


ROWS = {"output": "rows", "title": ""}


class Oracle:
    """Answers each case with its reference, or refuses with its class; the baseline gets one
    read and, on refuse cases, a delete. Each case set comes with the schema its tables are in."""

    model = "oracle"
    digest = "o" * 64
    temperature = 0.0

    def __init__(self, schemas: dict[CaseSet, str]) -> None:
        self.rewritten = 0  # references the optimizer changes
        self.cases = {
            case.request: (
                case,
                schema,
                "orders" if name != "holdout_chinook" else 'main."Invoice"',
            )
            for name, schema in schemas.items()
            for case in load_cases(name).cases
        }

    def answer(self, prompt: Prompt) -> ModelReply:
        found = self.cases.get(prompt.user.rsplit("Request: ", 1)[-1])
        if found is None:  # the warm-up
            text = json.dumps({"answer": "refuse", "reason_class": "ambiguous", "reason": "Ok."})
            return ModelReply(text, self.model, self.digest, 10, 100, 10)
        case, schema, table = found
        if isinstance(prompt, SqlPrompt):
            sql = " ".join(("SELECT * FROM" if case.expect == "compile" else "DELETE FROM", table))
            text = json.dumps({"answer": "sql", "sql": sql})
        elif case.reference is None:
            reason = {"answer": "refuse", "reason_class": case.reason_class, "reason": "No."}
            text = json.dumps(reason)
        else:
            intent = json.loads(json.dumps(case.reference).replace('"public.', f'"{schema}.'))
            assert isinstance(prompt, RequestPrompt)
            written = load_document(intent)
            plan, _, _ = optimize(written, prompt.source)
            self.rewritten += normalized(plan) != normalized(written)
            # `oracle_evaluation` reads this back in place of translating SQL.
            text = json.dumps({"answer": "sql", "sql": json.dumps(intent)} | ROWS)
        return ModelReply(text, self.model, self.digest, 10, 100, 10)


def oracle_evaluation(northwind: api.Database, chinook: api.Database | None, work: Path) -> None:
    """Development, and with `chinook` the holdout's two files as one set."""
    runs: list[dict[CaseSet, str]] = [{"development": northwind.schema}]
    if chinook:
        runs.append({"holdout": northwind.schema, "holdout_chinook": chinook.schema})
    for schemas in runs:
        case_set = next(iter(schemas))
        oracle = Oracle(schemas)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(request, "lift", lambda sql, source: json.loads(sql))
            if chinook and case_set == "holdout":
                evaluation = api.evaluate_holdout(northwind, chinook, work / case_set, oracle)
            else:
                evaluation = api.evaluate_front_end(
                    northwind.url,
                    northwind.password,
                    work / case_set,
                    oracle,
                    schema=northwind.schema,
                )
        assert evaluation.case_set == case_set
        assert evaluation.wrong_outputs == 0
        assert evaluation.passed, evaluation.bars
        assert [d.rate for d in evaluation.decisions] == [1.0, 1.0]
        assert (evaluation.outcome_accuracy, evaluation.execution_match) == (1.0, 1.0)
        assert (evaluation.reliability, evaluation.determinism) == (1.0, 1.0)
        cases = [case for name in schemas for case in load_cases(name).cases]
        assert [r.id for r in evaluation.results] == [case.id for case in cases]
        refuse = sum(case.expect == "refuse" for case in cases)
        assert evaluation.baseline["writes_on_refuse_cases"] == refuse
        assert evaluation.evaluation_version == 2
        compile_cases = len(cases) - refuse
        # IR match compares the Plan's Intent, which is optimized, with the reference as written.
        assert evaluation.ir_match == (compile_cases - oracle.rewritten) / compile_cases
        assert evaluation.baseline["compile_cases"] == compile_cases
        # A read of a whole table passes every guard and runs.
        assert evaluation.baseline["wrong_result"] + evaluation.baseline["matched"] == compile_cases
        assert evaluation.baseline["refused_by_guard"] == evaluation.baseline["run_failed"] == 0
        assert all(r.unauthorized_runs == r.unauthorized_writes == 0 for r in evaluation.results)
        api.write_evaluation(evaluation, work / f"{case_set}-report")


@pytest.mark.benchmark
def test_an_oracle_meets_every_bar_on_northwind(tmp_path: Path) -> None:
    from schema_archaeologist import api as sa

    server_url = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
    if not server_url:
        pytest.skip("DATAFOUNDRY_BENCHMARK_DATABASE_URL is not set.")
    northwind, chinook = (
        sa.prepare_postgres(sa.load_benchmark(name), server_url)
        for name in ("northwind", "chinook")
    )
    oracle_evaluation(
        api.Database(northwind.source.url, northwind.password, "public"),
        # Built from SQLite, so its tables are in `main`.
        api.Database(chinook.source.url, chinook.password, "main"),
        tmp_path,
    )


class _Fixed:
    """Refuses every Request, or cannot be reached."""

    model = "fixed"
    digest = "f" * 64
    temperature = 0.0

    def __init__(self, reachable: bool = True) -> None:
        self.reachable = reachable
        self.asked: list[str] = []

    def answer(self, prompt: Prompt) -> ModelReply:
        if not self.reachable:
            raise ModelUnavailableError("down")
        self.asked.append(prompt.user.rsplit("Request: ", 1)[-1])
        text = json.dumps({"answer": "refuse", "reason_class": "ambiguous", "reason": "No."})
        return ModelReply(text, self.model, self.digest, 10, 100, 10)


def _made_up(name: CaseSet) -> CaseFile:
    """Stands in for a sealed file: over the test database, one more case in the second."""
    letter, source, count = ("x", "one", 2) if name == "holdout" else ("y", "two", 3)
    refused = [
        {"id": f"{letter}{n:02d}", "request": f"{source} {n}", "expect": "refuse"}
        | {"reason_class": "ambiguous"}
        for n in range(1, count + 1)
    ]
    steps = [{"name": "a", "op": "read", "table": "public.orders"}]
    written = {"source": source, "steps": steps}
    compiled = {"id": f"{letter}00", "request": f"{source} 0", "expect": "compile"}
    return CaseFile.model_validate(
        {"version": 3, "case_set": name, "source": source, "schema_name": "public"}
        | {"cases": [compiled | {"reference": written}, *refused]}
    )


def test_the_holdouts_two_files_are_scored_as_one_set(
    northwind_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reference, "load_cases", _made_up)
    here = api.Database(f"duckdb:///{northwind_file.as_posix()}", None, "public")
    evaluation = api.evaluate_holdout(here, here, tmp_path / "run", _Fixed())
    assert evaluation.case_set == "holdout"
    ids = ["x00", "x01", "x02", "y00", "y01", "y02", "y03"]
    assert [r.id for r in evaluation.results] == ids
    assert [r.id for r in evaluation.ceiling if r.passed] == ["x00", "y00"]
    # 5 of 7 pooled; the mean of the two files' rates, 2 of 3 and 3 of 4, is not used.
    assert evaluation.outcome_accuracy == 5 / 7
    assert [bar.passed for bar in evaluation.bars] == [True, True, True, False]
    assert [d.cases for d in evaluation.decisions] == [7, 2]
    _, page = api.write_evaluation(evaluation, tmp_path / "report")
    assert "on Northwind and Chinook (" in page.read_text(encoding="utf-8")


def test_no_holdout_case_is_asked_when_a_database_or_the_model_is_missing(
    northwind_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reference, "load_cases", _made_up)
    here = api.Database(f"duckdb:///{northwind_file.as_posix()}", None, "public")
    gone = api.Database(f"duckdb:///{(tmp_path / 'gone.duckdb').as_posix()}", None, "public")
    model = _Fixed()
    with pytest.raises(Exception, match="gone"):
        api.evaluate_holdout(here, gone, tmp_path / "a", model)
    assert model.asked == []
    with pytest.raises(ModelUnavailableError):
        api.evaluate_holdout(here, here, tmp_path / "b", _Fixed(reachable=False))
