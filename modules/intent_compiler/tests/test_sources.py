"""The Sources adapter over Schema Archaeologist's `api` (ticket 408), on a small SQLite file."""

import sqlite3
from collections.abc import Sequence
from pathlib import Path

import pytest

from intent_compiler import api
from schema_archaeologist import api as sa


def _page(
    title: str, columns: Sequence[str], rows: Sequence[tuple[object, ...]], total: int
) -> str:
    return title


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    path = tmp_path / "shop.sqlite"
    with sqlite3.connect(path) as connection:
        connection.executescript(
            """
            CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, country TEXT);
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY,
                customer_id INTEGER NOT NULL REFERENCES customers (id),
                total NUMERIC(10, 2),
                placed DATE
            );
            CREATE TABLE payments (reference TEXT NOT NULL, order_id INTEGER, amount REAL);
            """
        )
        countries = ["France", "Germany", "Spain"]
        connection.executemany(
            "INSERT INTO customers VALUES (?, ?, ?)",
            [(i, f"Customer {i}", countries[i % 3]) for i in range(1, 31)],
        )
        connection.executemany(
            "INSERT INTO orders VALUES (?, ?, ?, ?)",
            [(i, 1 + i % 30, 10 + i, f"1997-0{1 + i % 9}-1{i % 9}") for i in range(1, 121)],
        )
        connection.executemany(
            "INSERT INTO payments VALUES (?, ?, ?)",
            [(f"P-{i:04d}", 1 + i % 120, 5.0 + i) for i in range(1, 121)],
        )
    return path


def _registered(shop: Path, *, snapshot: bool = True) -> sa.Adapters:
    adapters = sa.in_memory()
    source = sa.add_source(adapters, name="shop", url=f"sqlite:///{shop.as_posix()}")
    if snapshot:
        sa.take_snapshot(adapters, source, None)
    return adapters


def test_only_a_registered_source_with_a_snapshot_is_readable(shop: Path) -> None:
    sources = api.SchemaArchaeologistSources(_registered(shop, snapshot=False))
    assert sources.source("nowhere") is None
    found = sources.source("shop")
    assert found is not None
    assert (found.kind, found.snapshot_id, found.tables) == ("sqlite", None, ())


def test_tables_types_and_declared_keys_come_from_the_latest_snapshot(shop: Path) -> None:
    sources = api.SchemaArchaeologistSources(_registered(shop))
    found = sources.source("shop")
    assert found is not None
    orders = found.table("main.orders")
    assert orders is not None
    assert [(c.name, c.family, c.nullable) for c in orders.columns] == [
        ("id", "integer", True),
        ("customer_id", "integer", False),
        ("total", "decimal", True),
        ("placed", "temporal", True),
    ]
    assert orders.keys == (("id",),)
    assert sources.current_structure("shop", None)["main.orders"] == orders.structure_hash()
    assert sources.connection("shop", None).kind == "sqlite"


def test_a_key_a_person_accepted_counts_and_findings_are_warnings(shop: Path) -> None:
    adapters = _registered(shop)
    source = sa.get_source(adapters, "shop")
    run = sa.analyze(adapters, source, None, trace_id="t")
    keys = [
        c
        for c in sa.get_claims(adapters, run.id)
        if isinstance(c, sa.InferredKey) and c.asset == "main.payments"
    ]
    assert keys, "Schema Archaeologist infers a Key on payments"
    sa.record_verdict(adapters, keys[0].id, "accept", decided_by="ana")
    payments = api.SchemaArchaeologistSources(adapters).source("shop")
    assert payments is not None
    table = payments.table("main.payments")
    assert table is not None
    assert keys[0].columns in table.keys


def test_the_joins_are_the_graphs_usable_relationships(shop: Path) -> None:
    adapters = _registered(shop)

    def joins() -> dict[tuple[str, str], bool] | None:
        found = api.SchemaArchaeologistSources(adapters).source("shop")
        assert found is not None
        if found.joins is None:
            return None
        return {(j.child_table, j.parent_table): j.reviewed for j in found.joins}

    assert joins() is None  # a snapshot alone says nothing about undeclared Relationships
    run = sa.analyze(adapters, sa.get_source(adapters, "shop"), None, trace_id="t")
    declared = ("main.orders", "main.customers")
    inferred = ("main.payments", "main.orders")
    assert joins() == {declared: True, inferred: False}

    payments = next(
        c
        for c in sa.get_claims(adapters, run.id)
        if isinstance(c, sa.InferredRelationship) and c.dependent_asset == "main.payments"
    )
    sa.record_verdict(adapters, payments.id, "accept", decided_by="ana")
    assert joins() == {declared: True, inferred: True}
    sa.record_verdict(adapters, payments.id, "reject", decided_by="ana")
    assert joins() == {declared: True}


def test_a_plan_compiles_and_runs_against_a_registered_source(shop: Path, tmp_path: Path) -> None:
    sources = api.SchemaArchaeologistSources(_registered(shop))
    store = api.in_memory()
    intent = api.load_yaml(
        "source: shop\nsteps:\n"
        "  - {name: o, op: read, table: main.orders}\n"
        "  - {name: c, op: read, table: main.customers}\n"
        "  - {name: r, op: rename, input: c, columns: {id: customer_id}}\n"
        "  - {name: j, op: join, left: o, right: r,"
        " on: [{left: customer_id, right: customer_id}]}\n"
        "  - {name: a, op: aggregate, input: j, group_by: [country],"
        " measures: [{name: n, function: count}, {name: spent, function: sum, column: total}]}\n"
        "  - {name: s, op: sort, input: a, by: [{column: spent, descending: true}]}\n"
    )
    attempt = api.compile_intent(store, sources, intent, origin="file", trace_id="t")
    assert attempt.plan is not None, attempt.issues
    run, outcome = api.run(
        store,
        sources,
        attempt.id,
        password=None,
        trace_id="t",
        render_report=_page,
        runs_root=tmp_path / "runs",
    )
    assert outcome.succeeded, outcome.message
    assert run.result_rows == 3
    assert outcome.result_columns == ("country", "n", "spent")
    assert sum(row[1] for row in outcome.preview) == 120  # type: ignore[misc]
