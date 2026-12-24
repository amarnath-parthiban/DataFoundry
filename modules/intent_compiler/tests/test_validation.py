"""Ticket 406's passes, on a Northwind-like Catalog."""

from importlib.resources import files

import pytest

from intent_compiler.ir.issues import IntentRefusedError
from intent_compiler.ir.model import Intent, SortKey
from intent_compiler.parser.written_form import load_document, load_yaml
from intent_compiler.validation.catalog import Catalog, JoinInfo, SourceInfo
from intent_compiler.validation.passes import CheckedIntent, OutputColumn, check

LATE_ORDERS = files("intent_compiler").joinpath("examples/late_orders.yaml").read_text()


def _intent(*steps: dict[str, object], source: str = "northwind") -> Intent:
    return load_document({"source": source, "steps": list(steps)})


def _read(name: str = "o", table: str = "public.orders") -> dict[str, object]:
    return {"name": name, "op": "read", "table": table}


def _refusal(intent: Intent, catalog: Catalog) -> set[tuple[str, str | None, str | None]]:
    with pytest.raises(IntentRefusedError) as refused:
        check(intent, catalog, "file")
    return {(i.code, i.step, i.field) for i in refused.value.issues}


def _checked(catalog: Catalog, *steps: dict[str, object]) -> CheckedIntent:
    return check(_intent(*steps), catalog, "file")


def test_the_demo_intent_passes_and_needs_approval_for_its_export(catalog: Catalog) -> None:
    checked = check(load_yaml(LATE_ORDERS), catalog, "file")
    assert checked.approval_needed
    assert list(checked.read_tables) == ["public.orders"]
    assert checked.types["by_country"].columns == (
        OutputColumn(
            name="ship_country",
            family="text",
            nullable=True,
            origin=("public.orders", "ship_country"),
        ),
        OutputColumn(name="late_orders", family="integer", nullable=False),
        OutputColumn(name="average_days_late", family="float", nullable=True),
    )
    assert checked.types["ranked"].order == (
        SortKey(column="late_orders", descending=True),
        SortKey(column="ship_country"),
        SortKey(column="average_days_late"),
    )
    assert checked.types["late_by_country"].columns is None
    assert [w.code for w in checked.warnings] == ["finding"]


def test_approval_follows_the_origin_and_the_steps(catalog: Catalog) -> None:
    intent = _intent(_read())
    assert not check(intent, catalog, "file").approval_needed
    assert check(intent, catalog, "request").approval_needed


def test_pass_one_refuses_bad_references(catalog: Catalog) -> None:
    intent = _intent(
        _read(),
        {"name": "s", "op": "select", "input": "later", "columns": ["order_id"]},
        {"name": "r", "op": "report", "input": "o", "title": "Orders"},
        {"name": "d", "op": "distinct", "input": "r"},
        {"name": "x", "op": "distinct", "input": "nowhere"},
        {"name": "o", "op": "distinct", "input": "o"},
        {"name": "later", "op": "distinct", "input": "o"},
    )
    assert _refusal(intent, catalog) == {
        ("later_step", "s", "input"),
        ("sink_input", "d", "input"),
        ("unknown_step", "x", "input"),
        ("duplicate_step", "o", "name"),
    }


def test_pass_two_refuses_unknown_sources_tables_and_unsafe_folders(catalog: Catalog) -> None:
    assert _refusal(_intent(_read(), source="prod"), catalog) == {
        ("unregistered_source", None, "source")
    }
    empty = SourceInfo(name="empty", kind="sqlite", snapshot_id=None)

    class Empty:
        def source(self, name: str) -> SourceInfo | None:
            return empty if name == "empty" else None

    assert _refusal(_intent(_read(), source="empty"), Empty()) == {("no_snapshot", None, "source")}
    folders = ["../up", "a/b", "a\\b", "C:", ".hidden", "CON", "nul.txt", "ok.", "/abs"]
    exports: list[dict[str, object]] = [
        {"name": f"e{i}", "op": "export", "input": "o", "folder": folder}
        for i, folder in enumerate(folders)
    ]
    intent = _intent(
        _read(table="public.nope"),
        _read("p"),
        *exports,
        {"name": "f1", "op": "export", "input": "p", "folder": "Late Orders"},
        {"name": "f2", "op": "export", "input": "p", "folder": "late orders"},
    )
    assert _refusal(intent, catalog) == {
        ("unknown_table", "o", "table"),
        *{("invalid_export_folder", f"e{i}", "folder") for i in range(len(folders))},
        ("duplicate_export_folder", "f2", "folder"),
    }


@pytest.mark.parametrize(
    ("step", "expected"),
    [
        ({"op": "select", "columns": ["nope"]}, ("unknown_column", "columns")),
        ({"op": "select", "columns": ["freight", "freight"]}, ("duplicate_column", "columns")),
        ({"op": "rename", "columns": {"freight": "order_id"}}, ("duplicate_column", "columns")),
        ({"op": "filter", "where": "freight"}, ("type_mismatch", "where")),
        ({"op": "filter", "where": "ship_country > 3"}, ("type_mismatch", "where")),
        ({"op": "filter", "where": "freight + ship_country > 1"}, ("type_mismatch", "where")),
        ({"op": "filter", "where": "NOT freight"}, ("type_mismatch", "where")),
        ({"op": "filter", "where": "freight AND TRUE"}, ("type_mismatch", "where")),
        ({"op": "filter", "where": "nope IS NULL"}, ("unknown_column", "where")),
        ({"op": "derive", "column": "x", "expression": "NULL"}, ("type_mismatch", "expression")),
        ({"op": "derive", "column": "freight", "expression": "1"}, ("duplicate_column", "column")),
        (
            {"op": "derive", "column": "x", "expression": "days_between(order_date, freight)"},
            ("type_mismatch", "expression"),
        ),
        (
            {
                "op": "aggregate",
                "measures": [{"name": "s", "function": "sum", "column": "ship_country"}],
            },
            ("type_mismatch", "measures"),
        ),
        (
            {
                "op": "aggregate",
                "group_by": ["ship_country"],
                "measures": [{"name": "ship_country", "function": "count"}],
            },
            ("duplicate_column", "measures"),
        ),
        (
            {"op": "sort", "by": [{"column": "freight"}, {"column": "freight"}]},
            ("duplicate_column", "by"),
        ),
        ({"op": "limit", "count": 5}, ("limit_without_sort", "input")),
        (
            {"op": "check", "rule": "range", "column": "freight", "min": "1996-01-01"},
            ("type_mismatch", "min"),
        ),
        (
            {"op": "check", "rule": "range", "column": "order_date", "max": 5},
            ("type_mismatch", "max"),
        ),
        (
            {"op": "check", "rule": "range", "column": "ship_country", "max": 5},
            ("type_mismatch", "max"),
        ),
        ({"op": "check", "rule": "unique", "columns": ["nope"]}, ("unknown_column", "columns")),
    ],
)
def test_pass_three_refuses_type_errors(
    catalog: Catalog, step: dict[str, object], expected: tuple[str, str]
) -> None:
    intent = _intent(_read(), {"name": "s", "input": "o", **step})
    assert _refusal(intent, catalog) == {(expected[0], "s", expected[1])}


def test_an_error_is_reported_once_not_in_every_later_step(catalog: Catalog) -> None:
    intent = _intent(
        _read(),
        {"name": "s", "op": "select", "input": "o", "columns": ["nope"]},
        {"name": "t", "op": "distinct", "input": "s"},
    )
    assert _refusal(intent, catalog) == {("unknown_column", "s", "columns")}


def test_types_follow_the_rules(catalog: Catalog) -> None:
    checked = _checked(
        catalog,
        _read("d", "public.order_details"),
        {
            "name": "x",
            "op": "derive",
            "input": "d",
            "column": "total",
            "expression": "unit_price * quantity * (1 - discount)",
        },
        {"name": "y", "op": "derive", "input": "x", "column": "q", "expression": "quantity / 2"},
        {"name": "z", "op": "derive", "input": "y", "column": "n", "expression": "quantity + 1"},
        {"name": "w", "op": "derive", "input": "z", "column": "c", "expression": "discount * 2"},
        {
            "name": "a",
            "op": "aggregate",
            "input": "w",
            "group_by": ["order_id"],
            "measures": [
                {"name": "sum_n", "function": "sum", "column": "n"},
                {"name": "sum_c", "function": "sum", "column": "c"},
                {"name": "max_q", "function": "max", "column": "q"},
                {"name": "lines", "function": "count"},
            ],
        },
    )
    families = {c.name: (c.family, c.nullable) for c in checked.types["w"].columns or ()}
    assert families["total"] == ("float", False)
    assert families["q"] == ("float", False)
    assert families["n"] == ("integer", False)
    assert families["c"] == ("decimal", False)
    aggregated = {c.name: (c.family, c.nullable) for c in checked.types["a"].columns or ()}
    assert aggregated == {
        "order_id": ("integer", False),
        "sum_n": ("integer", False),
        "sum_c": ("decimal", False),
        "max_q": ("float", False),
        "lines": ("integer", False),
    }


def test_a_join_puts_left_then_right_and_drops_a_same_named_key(catalog: Catalog) -> None:
    checked = _checked(
        catalog,
        _read(),
        _read("c", "public.customers"),
        {
            "name": "j",
            "op": "join",
            "left": "o",
            "right": "c",
            "how": "left",
            "on": [{"left": "customer_id", "right": "customer_id"}],
        },
    )
    joined = checked.types["j"]
    assert joined.names[-2:] == ("company_name", "country")
    assert joined.names.count("customer_id") == 1
    assert joined.column("company_name") == OutputColumn(
        name="company_name",
        family="text",
        nullable=True,
        origin=("public.customers", "company_name"),
    )
    assert "join_may_multiply" not in {w.code for w in checked.warnings}


class _One:
    """A Catalog of one source."""

    def __init__(self, only: SourceInfo) -> None:
        self._only = only

    def source(self, name: str) -> SourceInfo:
        return self._only


def _known(child: str, parent: str, *columns: tuple[str, str]) -> JoinInfo:
    return JoinInfo(
        child_table=f"public.{child}",
        child_columns=tuple(c for c, _ in columns),
        parent_table=f"public.{parent}",
        parent_columns=tuple(p for _, p in columns),
        reviewed=True,
    )


def test_a_join_outside_the_known_relationships_is_a_warning(catalog: Catalog) -> None:
    northwind = catalog.source("northwind")
    assert northwind is not None

    def warned(
        joins: tuple[JoinInfo, ...] | None, left: str, right: str, *on: tuple[str, str]
    ) -> bool:
        assert northwind is not None
        count = {"name": "n", "function": "count"}
        checked = _checked(
            _One(northwind.model_copy(update={"joins": joins})),
            _read("orders"),
            _read("customers", "public.customers"),
            _read("details", "public.order_details"),
            {"name": "lands", "op": "select", "input": "customers", "columns": ["country"]},
            {
                "name": "per_order",
                "op": "aggregate",
                "input": "orders",
                "group_by": ["order_id"],
                "measures": [count],
            },
            {
                "name": "computed",
                "op": "derive",
                "input": "per_order",
                "column": "following",
                "expression": "order_id + 1",
            },
            {"name": "next", "op": "select", "input": "computed", "columns": ["following"]},
            {
                "name": "j",
                "op": "join",
                "left": left,
                "right": right,
                "on": [{"left": a, "right": b} for a, b in on],
            },
        )
        return ("join_not_in_graph", "j") in {(w.code, w.step) for w in checked.warnings}

    customer = ("customer_id", "customer_id")
    country = ("ship_country", "country")
    order = ("order_id", "order_id")
    graph = (_known("orders", "customers", customer),)

    assert not warned(graph, "orders", "customers", customer)
    assert not warned(graph, "customers", "orders", customer)
    assert not warned(graph, "orders", "customers", customer, country)  # one more condition
    assert warned(graph, "orders", "lands", country)
    assert warned((), "orders", "customers", customer)  # the analysis found none
    assert not warned(None, "orders", "lands", country)  # no analysis to ask
    # Half of a Relationship of two columns is not that Relationship.
    assert warned(
        (_known("orders", "customers", customer, country),), "orders", "customers", customer
    )
    assert not warned((), "orders", "per_order", order)  # a total, back to its own rows
    assert warned(graph, "details", "next", ("order_id", "following"))  # a computed column
    # Two children of one parent mean the same thing, whichever parent it is.
    siblings = (
        _known("orders", "batches", ("order_id", "id")),
        _known("order_details", "batches", ("order_id", "id")),
    )
    assert not warned(siblings, "orders", "details", order)


def test_a_join_refuses_collisions_and_incompatible_keys(catalog: Catalog) -> None:
    both = _intent(
        _read(),
        _read("p"),
        {
            "name": "j",
            "op": "join",
            "left": "o",
            "right": "p",
            "on": [{"left": "order_id", "right": "freight"}],
        },
    )
    assert _refusal(both, catalog) == {("name_collision", "j", "right")}
    wrong = _intent(
        _read(),
        _read("c", "public.customers"),
        {
            "name": "j",
            "op": "join",
            "left": "o",
            "right": "c",
            "on": [{"left": "order_id", "right": "customer_id"}],
        },
    )
    assert _refusal(wrong, catalog) == {("type_mismatch", "j", "on")}


def test_pass_four_warns_and_refuses_checks_that_never_pass(catalog: Catalog) -> None:
    checked = _checked(
        catalog,
        _read("d", "public.order_details"),
        _read(),
        {
            "name": "j",
            "op": "join",
            "left": "o",
            "right": "d",
            "on": [{"left": "order_id", "right": "order_id"}],
        },
        {"name": "f", "op": "filter", "input": "d", "where": "quantity > 1 AND unit_price IS NULL"},
        {
            "name": "a",
            "op": "aggregate",
            "input": "d",
            "measures": [{"name": "n", "function": "count"}],
        },
    )
    assert [(w.code, w.step) for w in checked.warnings] == [
        ("join_may_multiply", "j"),
        ("filter_never_true", "f"),
        ("aggregate_one_row", "a"),
        ("finding", "o"),
    ]
    for rule, low, high in (("row_count", 5, 1), ("range", 2.5, 1)):
        column = {"column": "freight"} if rule == "range" else {}
        intent = _intent(
            _read(),
            {
                "name": "c",
                "op": "check",
                "input": "o",
                "rule": rule,
                "min": low,
                "max": high,
                **column,
            },
        )
        assert _refusal(intent, catalog) == {("check_never_passes", "c", "min")}
    dates = _intent(
        _read(),
        {
            "name": "c",
            "op": "check",
            "input": "o",
            "rule": "range",
            "column": "order_date",
            "min": "1998-01-01",
            "max": "1997-01-01",
        },
    )
    assert _refusal(dates, catalog) == {("check_never_passes", "c", "min")}


def test_order_survives_select_rename_and_filter_so_limit_accepts_it(catalog: Catalog) -> None:
    checked = _checked(
        catalog,
        _read(),
        {
            "name": "s",
            "op": "sort",
            "input": "o",
            "by": [{"column": "freight", "descending": True}],
        },
        {"name": "k", "op": "select", "input": "s", "columns": ["order_id", "freight"]},
        {"name": "r", "op": "rename", "input": "k", "columns": {"freight": "cost"}},
        {"name": "f", "op": "filter", "input": "r", "where": "cost > 10"},
        {"name": "l", "op": "limit", "input": "f", "count": 3},
    )
    assert checked.types["l"].order == (
        SortKey(column="cost", descending=True),
        SortKey(column="order_id"),
    )
    assert checked.types["l"].names == ("order_id", "cost")
