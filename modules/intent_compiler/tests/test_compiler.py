# ruff: noqa: S608 - golden SQL is written out as the text the compiler must render
"""Ticket 407's compiler and optimizer. The golden SQL fixes what each operation compiles to, so
a sqlglot upgrade that changes it fails here."""

import hashlib
import json
from importlib.resources import files

import pytest

from intent_compiler.compiler.optimizer import Dropped, Moved
from intent_compiler.compiler.plan import Plan, compile_plan
from intent_compiler.ir.model import Intent
from intent_compiler.parser.written_form import load_document, load_yaml
from intent_compiler.validation.catalog import Catalog
from intent_compiler.validation.passes import check

LATE_ORDERS = files("intent_compiler").joinpath("examples/late_orders.yaml").read_text()


def _intent(*steps: dict[str, object]) -> Intent:
    return load_document({"source": "northwind", "steps": list(steps)})


def _plan(catalog: Catalog, *steps: dict[str, object]) -> Plan:
    return compile_plan(check(_intent(*steps), catalog, "file"))


def _sql(plan: Plan) -> dict[str, str]:
    return {step.name: step.sql for step in plan.steps}


def test_the_demo_compiles_to_this_sql(catalog: Catalog) -> None:
    plan = compile_plan(check(load_yaml(LATE_ORDERS), catalog, "file"))
    order = 'ORDER BY "late_orders" DESC, "ship_country" ASC, "average_days_late" ASC'
    assert _sql(plan) == {
        "orders": (
            'SELECT "order_id", "customer_id", "order_date", "required_date", "shipped_date",'
            ' "freight", "ship_country" FROM src."public"."orders"'
        ),
        "late": 'SELECT * FROM "orders" WHERE "shipped_date" > "required_date"',
        "shipped": 'SELECT COUNT(*) > 0, COUNT(*) FROM "late" WHERE "ship_country" IS NULL',
        "with_delay": (
            'SELECT *, DATE_DIFF(\'day\', "required_date", "shipped_date") AS "days_late"'
            ' FROM "shipped"'
        ),
        "by_country": (
            'SELECT "ship_country", COUNT(*) AS "late_orders", AVG("days_late") AS'
            ' "average_days_late" FROM "with_delay" GROUP BY "ship_country"'
        ),
        "ranked": f'SELECT * FROM "by_country" {order}',
        "late_by_country": f'SELECT * FROM "ranked" {order}',
    }
    assert plan.result_step == "ranked"
    assert plan.result_sql == f'SELECT * FROM "ranked" {order}'
    assert plan.approval_needed
    assert plan.dropped == ()


def test_every_operation_compiles_to_this_sql(catalog: Catalog) -> None:
    plan = _plan(
        catalog,
        {"name": "o", "op": "read", "table": "public.orders"},
        {"name": "c", "op": "read", "table": "public.customers"},
        {"name": "k", "op": "select", "input": "c", "columns": ["customer_id", "company_name"]},
        {"name": "r", "op": "rename", "input": "k", "columns": {"company_name": 'it\'s "x"'}},
        {
            "name": "j",
            "op": "join",
            "left": "o",
            "right": "r",
            "how": "left",
            "on": [{"left": "customer_id", "right": "customer_id"}],
        },
        {
            "name": "f",
            "op": "filter",
            "input": "j",
            "where": "NOT (freight > 1.5 OR order_date < DATE '1997-01-01') AND -2 * freight != 0"
            " AND ship_country = 'it''s' AND (shipped_date IS NULL) = FALSE",
        },
        {"name": "d", "op": "distinct", "input": "f"},
        {"name": "s", "op": "sort", "input": "d", "by": [{"column": "freight"}]},
        {"name": "l", "op": "limit", "input": "s", "count": 5},
        {"name": "u", "op": "check", "input": "l", "rule": "unique", "columns": ["order_id"]},
        {"name": "n", "op": "check", "input": "u", "rule": "row_count", "min": 1, "max": 5},
        {"name": "g", "op": "check", "input": "n", "rule": "range", "column": "freight", "min": 0},
        {
            "name": "t",
            "op": "check",
            "input": "g",
            "rule": "range",
            "column": "order_date",
            "min": "1996-01-01",
            "max": "1999-01-01",
        },
        {
            "name": "a",
            "op": "aggregate",
            "input": "t",
            "measures": [
                {"name": "m", "function": "max", "column": "freight"},
                {"name": "p", "function": "count", "column": "shipped_date"},
                {"name": "q", "function": "sum", "column": "freight"},
            ],
        },
        {"name": "e", "op": "export", "input": "l", "folder": "first five", "format": "parquet"},
        {"name": "h", "op": "report", "input": "a", "title": "Totals"},
    )
    names = [
        '"order_id"',
        '"customer_id"',
        '"order_date"',
        '"required_date"',
        '"shipped_date"',
        '"freight"',
        '"ship_country"',
    ]
    columns = ", ".join(names)
    left = ", ".join(f'"l".{c}' for c in names)
    tie_breakers = [c for c in [*names, '"it\'s ""x"""'] if c != '"freight"']
    order = 'ORDER BY "freight" ASC, ' + ", ".join(f"{c} ASC" for c in tie_breakers)
    assert _sql(plan) == {
        "o": f'SELECT {columns} FROM src."public"."orders"',
        "c": 'SELECT "customer_id", "company_name", "country" FROM src."public"."customers"',
        "k": 'SELECT "customer_id", "company_name" FROM "c"',
        "r": 'SELECT "customer_id", "company_name" AS "it\'s ""x""" FROM "k"',
        "j": (
            f'SELECT {left}, "r"."it\'s ""x""" FROM "f" AS "l" LEFT JOIN "r" AS "r"'
            ' ON "l"."customer_id" = "r"."customer_id"'
        ),
        "f": (
            'SELECT * FROM "o" WHERE (((NOT (("freight" > 1.5) OR ("order_date" <'
            " CAST('1997-01-01' AS DATE)))) AND ((-2 * \"freight\") <> 0)) AND"
            " (\"ship_country\" = 'it''s')) AND ((\"shipped_date\" IS NULL) = FALSE)"
        ),
        "d": 'SELECT DISTINCT * FROM "j"',
        "s": f'SELECT * FROM "d" {order}',
        "l": f'SELECT * FROM "s" {order} LIMIT 5',
        "u": (
            'SELECT COALESCE(SUM("n"), 0) > 0, COALESCE(SUM("n"), 0) FROM (SELECT COUNT(*) AS'
            ' "n" FROM "l" GROUP BY "order_id" HAVING COUNT(*) > 1) AS "g"'
        ),
        "n": 'SELECT NOT (COUNT(*) >= 1 AND COUNT(*) <= 5), COUNT(*) FROM "u"',
        "g": 'SELECT COUNT(*) > 0, COUNT(*) FROM "n" WHERE "freight" < 0',
        "t": (
            'SELECT COUNT(*) > 0, COUNT(*) FROM "g" WHERE "order_date" < CAST(\'1996-01-01\''
            " AS DATE) OR \"order_date\" > CAST('1999-01-01' AS DATE)"
        ),
        "a": (
            'SELECT MAX("freight") AS "m", COUNT("shipped_date") AS "p", SUM("freight") AS "q"'
            ' FROM "t"'
        ),
        "e": f'SELECT * FROM "l" {order}',
        "h": 'SELECT * FROM "a" ORDER BY "m" ASC, "p" ASC, "q" ASC',
    }
    assert plan.result_step == "a"


def test_the_plan_hash_changes_with_the_snapshot(catalog: Catalog) -> None:
    intent = _intent({"name": "o", "op": "read", "table": "public.orders"})
    plan = compile_plan(check(intent, catalog, "file"))
    again = compile_plan(check(intent, catalog, "file"))
    assert plan.plan_hash() == again.plan_hash()
    newer = plan.model_copy(update={"snapshot_id": "22222222-2222-2222-2222-222222222222"})
    assert newer.plan_hash() != plan.plan_hash()
    assert Plan.model_validate_json(plan.model_dump_json()) == plan


def test_the_optimizer_drops_steps_and_says_why(catalog: Catalog) -> None:
    plan = _plan(
        catalog,
        {"name": "o", "op": "read", "table": "public.orders"},
        {"name": "f1", "op": "filter", "input": "o", "where": "freight > 10"},
        {"name": "f2", "op": "filter", "input": "f1", "where": "freight > 10"},
        {
            "name": "s1",
            "op": "select",
            "input": "f2",
            "columns": ["order_id", "freight", "ship_country"],
        },
        {"name": "s2", "op": "select", "input": "s1", "columns": ["freight", "ship_country"]},
        {"name": "by", "op": "sort", "input": "s2", "by": [{"column": "freight"}]},
        {
            "name": "a",
            "op": "aggregate",
            "input": "by",
            "group_by": ["ship_country"],
            "measures": [{"name": "n", "function": "count"}],
        },
        {"name": "top", "op": "sort", "input": "a", "by": [{"column": "n", "descending": True}]},
        {"name": "lim", "op": "limit", "input": "top", "count": 3},
    )
    assert plan.dropped == (
        Dropped(step="f2", rule="repeated_filter"),
        Dropped(step="s1", rule="select_of_select"),
        Dropped(step="by", rule="discarded_sort"),
    )
    assert [s.name for s in plan.steps] == ["o", "f1", "s2", "a", "top", "lim"]
    assert _sql(plan)["s2"] == 'SELECT "freight", "ship_country" FROM "f1"'
    assert _sql(plan)["a"].endswith('FROM "s2" GROUP BY "ship_country"')


def test_a_sort_before_a_limit_or_a_sink_is_kept(catalog: Catalog) -> None:
    plan = _plan(
        catalog,
        {"name": "o", "op": "read", "table": "public.orders"},
        {"name": "s", "op": "sort", "input": "o", "by": [{"column": "freight"}]},
        {"name": "l", "op": "limit", "input": "s", "count": 3},
        {"name": "t", "op": "sort", "input": "o", "by": [{"column": "order_id"}]},
        {"name": "e", "op": "report", "input": "t", "title": "All"},
        {"name": "d", "op": "distinct", "input": "t"},
    )
    assert plan.dropped == ()


COUNT: dict[str, object] = {"name": "n", "function": "count"}


def _joined(how: str, where: str, *after: dict[str, object]) -> tuple[dict[str, object], ...]:
    return (
        {"name": "o", "op": "read", "table": "public.orders"},
        {"name": "c", "op": "read", "table": "public.customers"},
        {
            "name": "j",
            "op": "join",
            "left": "o",
            "right": "c",
            "how": how,
            "on": [{"left": "customer_id", "right": "customer_id"}],
        },
        {"name": "f", "op": "filter", "input": "j", "where": where},
        *after,
    )


def test_a_filter_on_one_side_moves_before_the_join(catalog: Catalog) -> None:
    after: dict[str, object] = {"name": "a", "op": "aggregate", "input": "f", "measures": [COUNT]}
    plan = _plan(catalog, *_joined("inner", "country = 'Mexico'", after))
    assert plan.moved == (Moved(step="f", before="j", rule="filter_before_join"),)
    assert [s.name for s in plan.steps] == ["o", "c", "f", "j", "a"]
    assert _sql(plan)["f"] == 'SELECT * FROM "c" WHERE "country" = \'Mexico\''
    assert ' FROM "o" AS "l" INNER JOIN "f" AS "r" ' in _sql(plan)["j"]
    assert _sql(plan)["a"].endswith('FROM "j"')


@pytest.mark.parametrize("how", ["inner", "left"])
def test_a_filter_on_the_shared_key_moves_to_the_left_side(catalog: Catalog, how: str) -> None:
    plan = _plan(catalog, *_joined(how, "customer_id = 'ALFKI'"))
    assert plan.moved == (Moved(step="f", before="j", rule="filter_before_join"),)
    assert _sql(plan)["f"].startswith('SELECT * FROM "o" ')


@pytest.mark.parametrize(
    ("how", "where"),
    [
        ("left", "country = 'Mexico'"),  # would keep the orders it drops, with nulls
        ("inner", "country = 'Mexico' OR freight > 10"),  # reads both sides
    ],
)
def test_a_filter_that_cannot_move_stays_after_the_join(
    catalog: Catalog, how: str, where: str
) -> None:
    assert _plan(catalog, *_joined(how, where)).moved == ()


def test_a_join_another_step_reads_keeps_its_filter(catalog: Catalog) -> None:
    report: dict[str, object] = {"name": "e", "op": "report", "input": "j", "title": "All"}
    assert _plan(catalog, *_joined("inner", "country = 'Mexico'", report)).moved == ()


def test_only_a_plan_that_moved_a_step_hashes_its_moves(catalog: Catalog) -> None:
    plan = compile_plan(check(load_yaml(LATE_ORDERS), catalog, "file"))
    assert plan.moved == ()
    before = plan.model_dump(mode="json", exclude={"moved"})
    canonical = json.dumps(before, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert plan.plan_hash() == hashlib.sha256(canonical.encode()).hexdigest()
    moved = plan.model_copy(update={"moved": (Moved(step="x", before="y", rule="r"),)})
    assert moved.plan_hash() != plan.plan_hash()
