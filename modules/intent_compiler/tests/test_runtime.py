"""Ticket 407's runner, on a DuckDB file of the test catalog's tables."""

import csv
from collections.abc import Sequence
from importlib.resources import files
from pathlib import Path

import duckdb
import pytest

from intent_compiler.compiler.plan import Plan, compile_plan
from intent_compiler.parser.written_form import load_document, load_yaml
from intent_compiler.runtime.outcome import Limits, Outcome, Source
from intent_compiler.runtime.runner import run_plan
from intent_compiler.validation.catalog import Catalog, ColumnInfo, SourceInfo, TableInfo
from intent_compiler.validation.passes import check

LATE_ORDERS = files("intent_compiler").joinpath("examples/late_orders.yaml").read_text()


def _page(
    title: str, columns: Sequence[str], rows: Sequence[tuple[object, ...]], total: int
) -> str:
    return f"{title}|{','.join(columns)}|{len(rows)} of {total}"


def _plan(catalog: Catalog, *steps: dict[str, object]) -> Plan:
    intent = load_document({"source": "northwind", "steps": list(steps)})
    return compile_plan(check(intent, catalog, "file"))


def _run(plan: Plan, database: Path, tmp_path: Path, run: str = "run", **limits: object) -> Outcome:
    return run_plan(
        plan,
        Source(kind="duckdb", url=f"duckdb:///{database.as_posix()}", password=None),
        tmp_path / run,
        out=tmp_path / "out",
        limits=Limits(**limits),  # type: ignore[arg-type]
        render_report=_page,
    )


def test_the_demo_runs_and_publishes_its_export(
    catalog: Catalog, northwind_file: Path, tmp_path: Path
) -> None:
    plan = compile_plan(check(load_yaml(LATE_ORDERS), catalog, "file"))
    outcome = _run(plan, northwind_file, tmp_path)
    assert outcome.succeeded, outcome.message
    assert outcome.result_columns == ("ship_country", "late_orders", "average_days_late")
    assert outcome.preview == (("France", 2, 3.0), ("Germany", 1, 2.0), ("Switzerland", 1, 10.0))
    assert outcome.result_rows == 3
    assert (tmp_path / "run" / "result.parquet").is_file()
    exported = tmp_path / "out" / "late_orders_by_country" / "data.csv"
    with exported.open(newline="") as handle:
        assert list(csv.reader(handle)) == [
            ["ship_country", "late_orders", "average_days_late"],
            ["France", "2", "3.0"],
            ["Germany", "1", "2.0"],
            ["Switzerland", "1", "10.0"],
        ]
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["late_orders_by_country"]
    assert [t.step for t in outcome.steps][-1] == "late_by_country"


def test_the_same_plan_gives_the_same_result_hash(
    catalog: Catalog, northwind_file: Path, tmp_path: Path
) -> None:
    plan = _plan(
        catalog,
        {"name": "d", "op": "read", "table": "public.order_details"},
        {
            "name": "x",
            "op": "derive",
            "input": "d",
            "column": "total",
            "expression": "unit_price * quantity * (1 - discount)",
        },
        {
            "name": "a",
            "op": "aggregate",
            "input": "x",
            "group_by": ["order_id"],
            "measures": [
                {"name": "s", "function": "sum", "column": "total"},
                {"name": "m", "function": "avg", "column": "unit_price"},
            ],
        },
    )
    first = _run(plan, northwind_file, tmp_path, "one")
    second = _run(plan, northwind_file, tmp_path, "two")
    assert first.succeeded
    assert second.succeeded
    assert first.result_sha256 == second.result_sha256 is not None


def test_optimized_and_hand_written_plans_agree(
    catalog: Catalog, northwind_file: Path, tmp_path: Path
) -> None:
    redundant = _plan(
        catalog,
        {"name": "o", "op": "read", "table": "public.orders"},
        {"name": "f1", "op": "filter", "input": "o", "where": "freight > 2"},
        {"name": "f2", "op": "filter", "input": "f1", "where": "freight > 2"},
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
    )
    plain = _plan(
        catalog,
        {"name": "o", "op": "read", "table": "public.orders"},
        {"name": "f1", "op": "filter", "input": "o", "where": "freight > 2"},
        {"name": "s2", "op": "select", "input": "f1", "columns": ["freight", "ship_country"]},
        {
            "name": "a",
            "op": "aggregate",
            "input": "s2",
            "group_by": ["ship_country"],
            "measures": [{"name": "n", "function": "count"}],
        },
    )
    assert len(redundant.dropped) == 3
    one = _run(redundant, northwind_file, tmp_path, "one")
    two = _run(plain, northwind_file, tmp_path, "two")
    assert one.result_sha256 == two.result_sha256 is not None


@pytest.mark.parametrize(
    ("how", "side", "where"),
    [
        ("inner", "c", "country = 'France'"),
        ("left", "o", "freight > 5 AND ship_country = 'France'"),
    ],
)
def test_a_filter_moved_before_a_join_gives_the_same_rows(
    catalog: Catalog, northwind_file: Path, tmp_path: Path, how: str, side: str, where: str
) -> None:
    def join(left: str, right: str) -> dict[str, object]:
        on = [{"left": "customer_id", "right": "customer_id"}]
        return {"name": "j", "op": "join", "left": left, "right": right, "how": how, "on": on}

    reads: list[dict[str, object]] = [
        {"name": "o", "op": "read", "table": "public.orders"},
        {"name": "c", "op": "read", "table": "public.customers"},
    ]
    after_join = _plan(
        catalog,
        *reads,
        join("o", "c"),
        {"name": "f", "op": "filter", "input": "j", "where": where},
        {"name": "x", "op": "distinct", "input": "f"},
    )
    written_first = _plan(
        catalog,
        *reads,
        {"name": "f", "op": "filter", "input": side, "where": where},
        join("f" if side == "o" else "o", "f" if side == "c" else "c"),
        {"name": "x", "op": "distinct", "input": "j"},
    )
    assert [m.rule for m in after_join.moved] == ["filter_before_join"]
    assert written_first.moved == ()
    assert [s.sql for s in after_join.steps] == [s.sql for s in written_first.steps]
    one = _run(after_join, northwind_file, tmp_path, "one")
    two = _run(written_first, northwind_file, tmp_path, "two")
    assert one.result_rows == two.result_rows
    assert one.result_rows  # the filter keeps rows, so the check compares something
    assert one.result_sha256 == two.result_sha256 is not None


def test_a_broken_check_stops_the_run_and_publishes_nothing(
    catalog: Catalog, northwind_file: Path, tmp_path: Path
) -> None:
    plan = _plan(
        catalog,
        {"name": "o", "op": "read", "table": "public.orders"},
        {"name": "e", "op": "export", "input": "o", "folder": "orders"},
        {
            "name": "c",
            "op": "check",
            "input": "o",
            "rule": "not_null",
            "columns": ["shipped_date", "customer_id"],
        },
        {"name": "r", "op": "report", "input": "c", "title": "Orders"},
    )
    outcome = _run(plan, northwind_file, tmp_path)
    assert not outcome.succeeded
    assert (outcome.failed_step, outcome.failure_class) == ("c", "check_failed")
    assert (outcome.check_rule, outcome.check_count) == ("not_null", 2)
    assert not (tmp_path / "out").exists()
    assert sorted(p.name for p in (tmp_path / "run").iterdir()) == []


@pytest.mark.parametrize(
    ("check_step", "count"),
    [
        ({"rule": "unique", "columns": ["ship_country"]}, 5),
        ({"rule": "row_count", "max": 5}, 6),
        ({"rule": "range", "column": "order_date", "max": "1997-05-01"}, 1),
    ],
)
def test_each_check_counts_what_broke_it(
    catalog: Catalog,
    northwind_file: Path,
    tmp_path: Path,
    check_step: dict[str, object],
    count: int,
) -> None:
    plan = _plan(
        catalog,
        {"name": "o", "op": "read", "table": "public.orders"},
        {"name": "c", "op": "check", "input": "o", **check_step},
    )
    outcome = _run(plan, northwind_file, tmp_path)
    assert (outcome.failure_class, outcome.check_count) == ("check_failed", count)


def test_a_failed_sink_takes_the_others_partial_folders_with_it(
    catalog: Catalog, northwind_file: Path, tmp_path: Path
) -> None:
    plan = _plan(
        catalog,
        {"name": "o", "op": "read", "table": "public.orders"},
        {
            "name": "a",
            "op": "aggregate",
            "input": "o",
            "group_by": ["ship_country"],
            "measures": [{"name": "n", "function": "count"}],
        },
        {"name": "small", "op": "export", "input": "a", "folder": "small", "format": "parquet"},
        {"name": "page", "op": "report", "input": "a", "title": "Small"},
        {"name": "big", "op": "export", "input": "o", "folder": "big"},
    )
    outcome = _run(plan, northwind_file, tmp_path, max_rows=3)
    assert (outcome.failed_step, outcome.failure_class) == ("big", "row_limit")
    assert list((tmp_path / "out").iterdir()) == []
    assert list((tmp_path / "run").iterdir()) == []


def test_reports_are_written_into_the_run_folder(
    catalog: Catalog, northwind_file: Path, tmp_path: Path
) -> None:
    plan = _plan(
        catalog,
        {"name": "c", "op": "read", "table": "public.customers"},
        {"name": "page", "op": "report", "input": "c", "title": "Customers"},
    )
    outcome = _run(plan, northwind_file, tmp_path)
    assert outcome.succeeded
    page = (tmp_path / "run" / "reports" / "page.html").read_text()
    assert page == "Customers|customer_id,company_name,country|3 of 3"


def test_limits_stop_a_run_with_their_own_class(
    catalog: Catalog, northwind_file: Path, tmp_path: Path
) -> None:
    plan = _plan(catalog, {"name": "o", "op": "read", "table": "public.orders"})
    assert _run(plan, northwind_file, tmp_path, "a", timeout_s=0.0).failure_class == "timeout"
    assert _run(plan, northwind_file, tmp_path, "b", max_rows=5).failure_class == "row_limit"


def _many_rows(tmp_path: Path) -> tuple[Catalog, Path, Plan]:
    """20,000 rows sharing one key: joined with themselves, 400 million rows."""
    path = tmp_path / "many.duckdb"
    with duckdb.connect(str(path)) as connection:
        connection.execute("CREATE TABLE t AS SELECT 1 AS k, range AS v FROM range(20000)")
    columns = (
        ColumnInfo(name="k", data_type="INTEGER", family="integer", nullable=False),
        ColumnInfo(name="v", data_type="BIGINT", family="integer", nullable=False),
    )
    table = TableInfo(qualified_name="main.t", columns=columns)
    many = SourceInfo(name="many", kind="duckdb", snapshot_id="s", tables=(table,))

    class Many:
        def source(self, name: str) -> SourceInfo | None:
            return many if name == "many" else None

    catalog = Many()
    intent = load_document(
        {
            "source": "many",
            "steps": [
                {"name": "a", "op": "read", "table": "main.t"},
                {"name": "b", "op": "read", "table": "main.t"},
                {"name": "r", "op": "rename", "input": "b", "columns": {"v": "w"}},
                {
                    "name": "j",
                    "op": "join",
                    "left": "a",
                    "right": "r",
                    "on": [{"left": "k", "right": "k"}],
                },
            ],
        }
    )
    return catalog, path, compile_plan(check(intent, catalog, "file"))


def test_a_run_over_its_memory_or_time_is_stopped_with_that_class(tmp_path: Path) -> None:
    _, path, plan = _many_rows(tmp_path)
    memory = _run(plan, path, tmp_path, "a", memory_limit="30MB")
    assert (memory.failed_step, memory.failure_class) == ("j", "memory_limit")
    slow = _run(plan, path, tmp_path, "b", memory_limit="4GB", timeout_s=0.3)
    assert (slow.failed_step, slow.failure_class) == ("j", "timeout")
    assert not any((tmp_path / "a").iterdir())
    assert not any((tmp_path / "b").iterdir())


def test_a_missing_table_is_an_engine_error_and_its_message_is_not_kept(
    catalog: Catalog, tmp_path: Path, northwind_file: Path
) -> None:
    plan = _plan(catalog, {"name": "o", "op": "read", "table": "public.orders"})
    plan = plan.model_copy(
        update={"steps": (plan.steps[0].model_copy(update={"sql": 'SELECT 1 FROM src."x"."y"'}),)}
    )
    outcome = _run(plan, northwind_file, tmp_path)
    assert (outcome.failed_step, outcome.failure_class) == ("o", "engine_error")
    assert outcome.message
