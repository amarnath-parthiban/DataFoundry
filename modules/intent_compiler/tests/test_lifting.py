"""The S3.2 experiment's translator: the rows of an Intent lifted from SQL are the SQL's own."""

import json
from pathlib import Path
from typing import Any

import duckdb
import pytest

from ai import ModelReply
from intent_compiler.application.request import RequestPrompt
from intent_compiler.compiler.plan import compile_plan
from intent_compiler.evaluation.lifting import LiftError, LiftingModel, lift
from intent_compiler.parser.written_form import load_document
from intent_compiler.runtime.outcome import Limits, Source
from intent_compiler.runtime.runner import run_plan
from intent_compiler.validation.catalog import Catalog, SourceInfo
from intent_compiler.validation.passes import check


@pytest.fixture
def northwind(catalog: Catalog) -> SourceInfo:
    source = catalog.source("northwind")
    assert source is not None
    return source


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM public.customers",
        "SELECT customer_id, country AS land FROM customers c WHERE c.country = 'France'",
        "SELECT order_id FROM orders WHERE ship_country IN ('France', 'Germany') AND freight > 6",
        "SELECT order_id FROM orders WHERE ship_country NOT IN ('France', 'Germany')",
        "SELECT order_id FROM orders WHERE freight BETWEEN 5 AND 20 OR customer_id IS NULL",
        "SELECT order_id FROM orders WHERE NOT (freight > 6) AND shipped_date IS NOT NULL",
        "SELECT order_id FROM orders WHERE order_date >= '1997-03-01'",
        "SELECT order_id FROM orders WHERE EXTRACT(YEAR FROM order_date) = 1997",
        "SELECT order_id FROM orders WHERE EXTRACT(YEAR FROM order_date) <> 1997",
        "SELECT order_id FROM orders WHERE 1996 < EXTRACT(YEAR FROM order_date)",
        "SELECT order_id FROM orders WHERE EXTRACT(YEAR FROM order_date) <= 1996",
        "SELECT DISTINCT ship_country FROM orders",
        "SELECT DISTINCT ship_country FROM orders ORDER BY ship_country DESC",
        "SELECT order_id, freight * 2 AS twice FROM orders ORDER BY freight * 2 DESC, order_id",
        "SELECT order_id, order_date FROM orders ORDER BY order_date DESC LIMIT 2",
        "SELECT COUNT(*) FROM orders",
        "SELECT MIN(order_date) AS a, MAX(order_date) AS b FROM orders",
        "SELECT ship_country, COUNT(*) AS n, AVG(freight) FROM orders GROUP BY ship_country",
        "SELECT ship_country AS c, COUNT(customer_id) FROM orders GROUP BY 1 ORDER BY 2 DESC, c",
        "SELECT ship_country, COUNT(*) AS n FROM orders GROUP BY ship_country HAVING COUNT(*) > 1",
        "SELECT ship_country, COUNT(DISTINCT customer_id) FROM orders GROUP BY ship_country",
        "SELECT ship_country FROM orders GROUP BY ship_country ORDER BY SUM(order_id) DESC LIMIT 1",
        "SELECT order_id, SUM(quantity * (1 - discount)) FROM order_details GROUP BY order_id",
        "SELECT SUM(quantity) / COUNT(*) AS mean FROM order_details",
        "SELECT o.order_id, c.company_name FROM orders o JOIN customers c"
        " ON o.customer_id = c.customer_id",
        "SELECT o.order_id, c.company_name FROM orders o LEFT JOIN customers c"
        " ON c.customer_id = o.customer_id",
        "SELECT o.order_id, c.country FROM orders o, customers c"
        " WHERE o.customer_id = c.customer_id AND c.country = 'France'",
        "SELECT o.order_id FROM orders o JOIN customers c"
        " ON o.customer_id = c.customer_id AND o.freight > 6",
        "SELECT c.company_name, SUM(d.quantity) AS sold FROM customers c"
        " JOIN orders o ON o.customer_id = c.customer_id"
        " JOIN order_details d ON d.order_id = o.order_id"
        " GROUP BY c.company_name ORDER BY sold DESC",
        "WITH big AS (SELECT order_id, freight FROM orders WHERE freight > 6)"
        " SELECT COUNT(*) FROM big",
        "SELECT AVG(n) FROM (SELECT ship_country, COUNT(*) AS n FROM orders"
        " GROUP BY ship_country) t",
    ],
)
def test_a_lifted_intent_gives_the_rows_of_its_sql(
    sql: str, catalog: Catalog, northwind: SourceInfo, northwind_file: Path, tmp_path: Path
) -> None:
    plan = compile_plan(check(load_document(lift(sql, northwind)), catalog, "file"))
    outcome = run_plan(
        plan,
        Source(kind="duckdb", url=f"duckdb:///{northwind_file.as_posix()}", password=None),
        tmp_path / "run",
        out=tmp_path / "out",
        limits=Limits(),
        render_report=lambda title, columns, rows, total: title,
    )
    assert outcome.succeeded, outcome.message
    with duckdb.connect(str(northwind_file), read_only=True) as connection:
        connection.execute("SET schema = 'public'")
        rows = connection.execute(sql).fetchall()
    found = [tuple(row) for row in outcome.preview]
    if "ORDER BY" not in sql:
        rows, found = sorted(rows, key=str), sorted(found, key=str)
    assert [_iso(r) for r in found] == [_iso(r) for r in rows]


def _iso(row: tuple[Any, ...]) -> str:
    return str(tuple(v.isoformat() if hasattr(v, "isoformat") else v for v in row))


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "SELECT 1",
        "SELECT order_id FROM orders; SELECT order_id FROM orders",
        "SELECT order_id FROM orders LIMIT 5",  # which five is not said
        "SELECT order_id FROM orders UNION SELECT order_id FROM order_details",
        "SELECT order_id, ROW_NUMBER() OVER (ORDER BY freight) AS r FROM orders",
        "SELECT order_id, SUM(freight) OVER (PARTITION BY ship_country) FROM orders",
        "SELECT order_id FROM orders WHERE freight > (SELECT AVG(freight) FROM orders)",
        "SELECT order_id FROM orders WHERE customer_id IN (SELECT customer_id FROM customers)",
        "SELECT o.order_id FROM orders o, customers c",
        "SELECT order_id FROM orders JOIN order_details ON orders.order_id = quantity",
        "SELECT o.order_id FROM orders o FULL JOIN customers c ON o.customer_id = c.customer_id",
        "SELECT nothing FROM orders",
        "SELECT order_id FROM elsewhere.orders",
        "SELECT order_id FROM orders OFFSET 3",
        "SELECT ship_country, COUNT(*), COUNT(DISTINCT customer_id) FROM orders"
        " GROUP BY ship_country",
        "not sql at all (",
    ],
)
def test_sql_that_does_not_fit_is_refused(sql: str, northwind: SourceInfo) -> None:
    with pytest.raises(LiftError):
        lift(sql, northwind)


class _Fixed:
    model, digest, temperature = "fake", "0" * 64, 0.0

    def __init__(self, answer: dict[str, Any]) -> None:
        self.text = json.dumps(answer)
        self.asked: list[object] = []

    def answer(self, prompt: object) -> ModelReply:
        self.asked.append(prompt)
        return ModelReply(text=self.text, model="fake", digest="0" * 64, latency_ms=1)


def test_the_model_is_asked_for_sql_and_only_an_intent_or_a_refusal_comes_back(
    northwind: SourceInfo,
) -> None:
    prompt = RequestPrompt("How many orders?", northwind)

    def answered(answer: dict[str, Any]) -> tuple[Any, LiftingModel, _Fixed]:
        inner = _Fixed(answer)
        model = LiftingModel(inner)
        return json.loads(model.answer(prompt).text or ""), model, inner

    given, model, inner = answered({"answer": "sql", "sql": "SELECT COUNT(*) FROM orders"})
    assert given["answer"] == "intent"
    assert [s["op"] for s in given["intent"]["steps"]] == ["read", "aggregate", "select"]
    assert model.answers == {"How many orders?": None}
    assert inner.asked != [prompt]  # another prompt, over the same source

    named = {"answer": "sql", "sql": "SELECT order_id FROM orders", "title": "all_orders"}
    given, _, _ = answered({**named, "output": "parquet"})
    export = {"op": "export", "folder": "all_orders", "format": "parquet"}
    assert given["intent"]["steps"][-1] == {"name": "s3", "input": "s2", **export}
    assert len(load_document(given["intent"]).steps) == 3
    given, _, _ = answered({**named, "output": "page"})
    assert given["intent"]["steps"][-1]["op"] == "report"
    assert len(answered({**named, "output": "rows"})[0]["intent"]["steps"]) == 2

    given, model, _ = answered({"answer": "sql", "sql": "DROP TABLE orders"})
    assert given == {"answer": "unlifted"}
    assert model.answers == {"How many orders?": "a drop"}

    refusal = {"answer": "refuse", "reason_class": "ambiguous", "reason": "Which orders?"}
    assert answered(refusal)[0] == refusal
