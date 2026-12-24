"""The translator of the model's SQL: the rows of an Intent lifted from SQL are the SQL's own."""

from pathlib import Path
from typing import Any

import duckdb
import pytest

from intent_compiler.compiler.plan import compile_plan
from intent_compiler.ir.issues import IntentRefusedError
from intent_compiler.parser.lifting import LiftError, lift, output_step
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
        "SELECT order_id, order_date FROM orders ORDER BY 2 DESC LIMIT 2",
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
    ("kind", "year"),
    [
        ("sqlite", "strftime('%Y', order_date)"),
        ("sqlite", "CAST(strftime('%Y', order_date) AS INTEGER)"),
        ("postgresql", "EXTRACT(YEAR FROM order_date)"),
        ("postgresql", "DATE_PART('year', order_date)"),
    ],
)
def test_a_year_is_a_range_of_dates_and_only_a_columns_own(
    kind: str, year: str, northwind: SourceInfo
) -> None:
    source = northwind.model_copy(update={"kind": kind})
    sql = f"SELECT order_id FROM orders WHERE {year} = '1997'"  # noqa: S608 - only parsed
    where = lift(sql, source)["steps"][1]["where"]
    assert "1997-01-01" in where
    assert "1998-01-01" in where
    # The year of a date worked out is not the column's year: left to the parser, which refuses it.
    moved = lift(sql.replace("order_date", "order_date - 1"), source)["steps"][1]["where"]
    assert "1998-01-01" not in moved
    with pytest.raises(IntentRefusedError):
        load_document(lift(sql.replace("order_date", "order_date - 1"), source))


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
        # Parts that hang on a table, a join, a group or a measure, not on the SELECT.
        "FROM orders JOIN order_details ON orders.order_id = quantity",
        "SELECT order_id FROM orders TABLESAMPLE BERNOULLI (10)",
        "SELECT order_id FROM elsewhere.public.orders",
        "SELECT x FROM orders AS o(x)",
        "SELECT order_id FROM orders NATURAL JOIN customers WHERE orders.customer_id = country",
        "WITH RECURSIVE orders AS (SELECT * FROM orders) SELECT order_id FROM orders",
        "SELECT * EXCEPT (freight) FROM orders",
        "SELECT order_id FROM orders ORDER BY freight NULLS FIRST LIMIT 1",
        "SELECT order_id FROM orders ORDER BY 2 LIMIT 1",
        "SELECT MIN(freight, order_id) FROM orders",
        "SELECT COUNT(DISTINCT 'x') FROM orders",
        "SELECT order_id FROM orders WHERE freight BETWEEN SYMMETRIC 9 AND 1",
        # The name is a column and an alias of something else: databases group by either.
        "SELECT 1996 AS ship_country, COUNT(*) FROM orders GROUP BY ship_country",
        "SELECT 1 AS freight, COUNT(*) FROM orders o JOIN customers c"
        " ON o.customer_id = c.customer_id GROUP BY freight",
        "not sql at all (",
        "",
        "SELECT order_id FROM orders WHERE " + "NOT " * 990 + "freight > 1",
        # A group would have to be split, or one of its values picked.
        "SELECT ship_country, freight, COUNT(*) FROM orders GROUP BY ship_country",
        "SELECT order_id, product_id, SUM(quantity) FROM order_details GROUP BY order_id",
        "SELECT o.customer_id, c.company_name, COUNT(*) FROM orders o JOIN customers c"
        " ON o.customer_id = c.customer_id GROUP BY o.customer_id",
    ],
)
def test_sql_that_does_not_fit_is_refused(sql: str, northwind: SourceInfo) -> None:
    with pytest.raises(LiftError):
        lift(sql, northwind)


def test_a_column_fixed_by_a_grouped_key_joins_the_group(northwind: SourceInfo) -> None:
    sql = (
        "SELECT c.company_name, COUNT(*) AS n FROM customers c JOIN orders o"
        " ON o.customer_id = c.customer_id GROUP BY c.customer_id"
    )
    grouped = [s for s in lift(sql, northwind)["steps"] if s["op"] == "aggregate"]
    assert grouped[0]["group_by"] == ["c__customer_id", "c__company_name"]
    assert not [s for s in lift(sql, northwind)["steps"] if s["op"] == "check"]
    # A Key that may be null fixes nothing: its nulls are one group of many rows.
    table = next(t for t in northwind.tables if t.qualified_name == "public.customers")
    columns = tuple(c.model_copy(update={"nullable": True}) for c in table.columns)
    loose = table.model_copy(update={"columns": columns})
    others = tuple(t for t in northwind.tables if t is not table)
    steps = lift(sql, northwind.model_copy(update={"tables": (*others, loose)}))["steps"]
    assert [s["columns"] for s in steps if s["op"] == "check"] == [["c__customer_id"]]


@pytest.mark.parametrize(
    ("sql", "checked", "repeated", "rows"),
    [
        (
            "SELECT c.company_name, c.country, COUNT(*) AS n FROM customers c JOIN orders o"
            " ON o.customer_id = c.customer_id GROUP BY c.customer_id",
            ["c__customer_id"],
            0,
            3,
        ),
        (
            "SELECT order_id, product_id, SUM(quantity) FROM order_details"
            " GROUP BY order_id, unit_price",
            ["order_id", "unit_price"],
            0,
            5,
        ),
        # The filter leaves one row for each order, but the table is what is checked.
        (
            "SELECT order_id, product_id, SUM(quantity) FROM order_details"
            " WHERE product_id = 11 GROUP BY order_id",
            ["order_id"],
            2,
            0,
        ),
        ("SELECT country, company_name FROM customers GROUP BY country", ["country"], 0, 3),
        (
            "SELECT ship_country, freight, COUNT(*) FROM orders GROUP BY ship_country",
            ["ship_country"],
            5,
            0,
        ),
    ],
)
def test_without_a_known_key_the_run_proves_the_group(
    sql: str,
    checked: list[str],
    repeated: int,
    rows: int,
    catalog: Any,
    northwind: SourceInfo,
    northwind_file: Path,
    tmp_path: Path,
) -> None:
    bare = tuple(t.model_copy(update={"keys": ()}) for t in northwind.tables)
    source = northwind.model_copy(update={"tables": bare})
    document = lift(sql, source)
    checks = [s for s in document["steps"] if s["op"] == "check"]
    assert [(s["rule"], s["columns"]) for s in checks] == [("unique", checked)]
    outcome = run_plan(
        compile_plan(check(load_document(document), type(catalog)(source), "file")),
        Source(kind="duckdb", url=f"duckdb:///{northwind_file.as_posix()}", password=None),
        tmp_path / "run",
        out=tmp_path / "out",
        limits=Limits(),
        render_report=lambda title, columns, rows, total: title,
    )
    if repeated:
        assert (outcome.failure_class, outcome.check_count) == ("check_failed", repeated)
    else:
        assert outcome.succeeded, outcome.message
    assert len(outcome.preview) == rows


def test_a_shown_column_with_nothing_of_its_table_grouped_is_refused(
    northwind: SourceInfo,
) -> None:
    bare = tuple(t.model_copy(update={"keys": ()}) for t in northwind.tables)
    with pytest.raises(LiftError, match="neither grouped"):
        lift(
            "SELECT o.customer_id, c.company_name, COUNT(*) FROM orders o JOIN customers c"
            " ON o.customer_id = c.customer_id GROUP BY o.customer_id",
            northwind.model_copy(update={"tables": bare}),
        )


def test_a_file_or_page_becomes_the_last_step(northwind: SourceInfo) -> None:
    steps = lift("SELECT order_id FROM orders", northwind)["steps"]
    export = {"op": "export", "folder": "all_orders", "format": "parquet"}
    assert output_step("parquet", "all_orders", steps) == [{"name": "s3", "input": "s2", **export}]
    page = {"name": "s3", "input": "s2", "op": "report", "title": "Orders"}
    assert output_step("page", "Orders", steps) == [page]
    assert output_step("rows", "", steps) == []
