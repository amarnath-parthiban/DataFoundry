from collections import Counter
from datetime import date
from decimal import Decimal

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from data_mirage.domain.fidelity import measure
from data_mirage.domain.generation import generate
from data_mirage.domain.integrity import check_integrity
from data_mirage.domain.model import (
    Blueprint,
    Column,
    Family,
    GenerationConfig,
    Key,
    Relationship,
    SourceTable,
    Table,
)


def _table(name: str, *columns: tuple[str, Family, bool]) -> Table:
    return Table(
        name=name,
        columns=tuple(
            Column(name=n, data_type=f.upper(), family=f, nullable=nullable)
            for n, f, nullable in columns
        ),
    )


def _fk(
    child: str, child_columns: tuple[str, ...], parent: str, parent_columns: tuple[str, ...]
) -> Relationship:
    return Relationship(
        child=child, child_columns=child_columns, parent=parent, parent_columns=parent_columns
    )


SEGMENTS = ["retail"] * 12 + ["wholesale"] * 6 + ["vip"] * 2  # "vip" is rare: under 5 rows
CUSTOMERS = 20
ORDERS_PER_CUSTOMER = [3, 0, 1, 2, 5, 0, 1, 1, 2, 4, 0, 1, 3, 2, 1, 0, 2, 1, 1, 2]
ORDER_OWNERS = [c for c, k in enumerate(ORDERS_PER_CUSTOMER, start=1) for _ in range(k)]
LINES_PER_ORDER = [(i % 3) + 1 for i in range(len(ORDER_OWNERS))]

BLUEPRINT = Blueprint(
    tables=(
        _table(
            "s.customer",
            ("id", "integer", False),
            ("name", "text", True),
            ("segment", "text", True),
            ("photo", "binary", False),
        ),
        _table(
            "s.orders",
            ("id", "integer", False),
            ("customer_id", "integer", False),
            ("placed", "temporal", True),
            ("amount", "decimal", True),
        ),
        _table(
            "s.line",
            ("order_id", "integer", False),
            ("line_no", "integer", False),
            ("qty", "integer", True),
        ),
        _table("s.tag", ("id", "integer", False), ("label", "text", False)),
        _table("s.tag_link", ("order_id", "integer", False), ("tag_id", "integer", False)),
        _table("s.store", ("id", "integer", False), ("manager_id", "integer", False)),
        _table(
            "s.staff",
            ("id", "integer", False),
            ("store_id", "integer", False),
            ("boss_id", "integer", True),
        ),
    ),
    keys=(
        Key(table="s.customer", columns=("id",), primary=True),
        Key(table="s.orders", columns=("id",), primary=True),
        Key(table="s.line", columns=("order_id", "line_no"), primary=True),
        Key(table="s.tag", columns=("id",), primary=True),
        Key(table="s.tag_link", columns=("order_id", "tag_id"), primary=True),
        Key(table="s.store", columns=("id",), primary=True),
        Key(table="s.staff", columns=("id",), primary=True),
    ),
    relationships=(
        _fk("s.orders", ("customer_id",), "s.customer", ("id",)),
        _fk("s.line", ("order_id",), "s.orders", ("id",)),
        _fk("s.tag_link", ("order_id",), "s.orders", ("id",)),
        _fk("s.tag_link", ("tag_id",), "s.tag", ("id",)),
        # A cycle of NOT NULL foreign keys, as Pagila's store and staff, and a self-reference.
        _fk("s.store", ("manager_id",), "s.staff", ("id",)),
        _fk("s.staff", ("store_id",), "s.store", ("id",)),
        _fk("s.staff", ("boss_id",), "s.staff", ("id",)),
    ),
)


def _source() -> dict[str, SourceTable]:
    orders = len(ORDER_OWNERS)
    lines = [(o, n) for o, k in enumerate(LINES_PER_ORDER, start=1) for n in range(1, k + 1)]
    links = [(o, t) for o in range(1, orders + 1) for t in range(1, (o % 3) + 1)]
    return {
        "s.customer": SourceTable(
            CUSTOMERS,
            {
                "id": list(range(1, CUSTOMERS + 1)),
                "name": [f"person {i}" for i in range(CUSTOMERS)],
                "segment": SEGMENTS,
            },
        ),
        "s.orders": SourceTable(
            orders,
            {
                "id": list(range(1, orders + 1)),
                "customer_id": ORDER_OWNERS,
                "placed": [date(2024, 1, 1 + i % 28) for i in range(orders)],
                "amount": [Decimal(f"{i}.25") for i in range(orders)],
            },
        ),
        "s.line": SourceTable(
            len(lines),
            {
                "order_id": [o for o, _ in lines],
                "line_no": [n for _, n in lines],
                "qty": [n * 2 for _, n in lines],
            },
        ),
        "s.tag": SourceTable(3, {"id": [1, 2, 3], "label": ["a", "b", "c"]}),
        "s.tag_link": SourceTable(
            len(links), {"order_id": [o for o, _ in links], "tag_id": [t for _, t in links]}
        ),
        "s.store": SourceTable(2, {"id": [1, 2], "manager_id": [1, 2]}),
        "s.staff": SourceTable(
            4, {"id": [1, 2, 3, 4], "store_id": [1, 2, 1, 2], "boss_id": [None, 1, 1, 2]}
        ),
    }


def _run(seed: int = 0) -> dict[str, dict[str, list[object]]]:
    generated = generate(BLUEPRINT, _source(), GenerationConfig(seed=seed))
    return {t.name: t.columns for t in generated.tables}


@pytest.mark.parametrize("generator", ["gaussian_copula", "independent_marginals"])
def test_row_counts_keys_and_relationships_hold(generator: str) -> None:
    config = GenerationConfig.model_validate({"generator": generator})
    generated = generate(BLUEPRINT, _source(), config)
    tables = {t.name: t for t in generated.tables}
    assert {t.name: t.rows for t in generated.tables} == {
        name: table.rows for name, table in _source().items()
    }
    checks = check_integrity(tables, generated.keys, generated.relationships)
    assert len(checks) == len(BLUEPRINT.keys) + len(BLUEPRINT.relationships)
    assert all(c.violations == 0 for c in checks), checks


def test_a_fifth_of_each_table_is_held_out() -> None:
    generated = generate(BLUEPRINT, _source(), GenerationConfig())
    for name, table in _source().items():
        fitted = generated.fitted[name]
        assert len(fitted) == table.rows - int(table.rows * 0.2)
        assert list(fitted) == sorted(set(fitted))
        assert set(fitted) <= set(range(table.rows))


def test_children_per_parent_counts_are_kept() -> None:
    data = _run()
    per_customer = Counter(data["s.orders"]["customer_id"])
    counts = sorted(per_customer.get(c, 0) for c in data["s.customer"]["id"])
    assert counts == sorted(ORDERS_PER_CUSTOMER)


def test_line_numbers_restart_for_each_order() -> None:
    data = _run()
    lines: dict[object, list[object]] = {}
    for order, number in zip(data["s.line"]["order_id"], data["s.line"]["line_no"], strict=True):
        lines.setdefault(order, []).append(number)
    assert all(numbers == list(range(1, len(numbers) + 1)) for numbers in lines.values())


def test_same_seed_same_data_and_another_seed_differs() -> None:
    assert _run(seed=7) == _run(seed=7)
    assert _run(seed=7) != _run(seed=8)


def test_rare_labels_and_source_text_never_appear() -> None:
    data = _run()
    assert set(data["s.customer"]["segment"]) - {None} <= {"retail", "wholesale"}
    names = set(_source()["s.customer"].columns["name"])
    assert names.isdisjoint(data["s.customer"]["name"])


def test_marginals_keep_types_and_ranges() -> None:
    data = _run()
    placed = [v for v in data["s.orders"]["placed"] if v is not None]
    assert all(isinstance(v, date) and date(2024, 1, 1) <= v <= date(2024, 1, 28) for v in placed)
    amounts = [v for v in data["s.orders"]["amount"] if v is not None]
    assert all(isinstance(v, float) and round(v, 2) == v for v in amounts)


def test_unsupported_columns_are_null_and_reported() -> None:
    generated = generate(BLUEPRINT, _source(), GenerationConfig())
    customer = next(s for s in generated.summaries if s.name == "s.customer")
    assert customer.columns["photo"] == "not_generated"
    assert customer.columns["id"] == "key"
    assert customer.columns["segment"] == "categorical"
    assert customer.columns["name"] == "random"
    assert set(next(t for t in generated.tables if t.name == "s.customer").columns["photo"]) == {
        None
    }


@settings(max_examples=40, deadline=None)
@given(
    counts=st.lists(st.integers(0, 6), min_size=1, max_size=12),
    nulls=st.integers(0, 3),
    seed=st.integers(0, 2**32),
)
def test_any_children_per_parent_keeps_integrity(counts: list[int], nulls: int, seed: int) -> None:
    parents = len(counts)
    owners: list[object] = [p for p, k in enumerate(counts, start=1) for _ in range(k)]
    owners += [None] * nulls
    blueprint = Blueprint(
        tables=(
            _table("s.parent", ("id", "integer", False)),
            _table("s.child", ("id", "integer", False), ("parent_id", "integer", True)),
        ),
        keys=(Key(table="s.parent", columns=("id",), primary=True),),
        relationships=(_fk("s.child", ("parent_id",), "s.parent", ("id",)),),
    )
    source = {
        "s.parent": SourceTable(parents, {"id": list(range(1, parents + 1))}),
        "s.child": SourceTable(len(owners), {"id": list(range(len(owners))), "parent_id": owners}),
    }
    generated = generate(blueprint, source, GenerationConfig(seed=seed))
    tables = {t.name: t for t in generated.tables}
    assert tables["s.child"].rows == len(owners)
    assert all(
        c.violations == 0 for c in check_integrity(tables, generated.keys, generated.relationships)
    )
    given_ = Counter(v for v in tables["s.child"].columns["parent_id"] if v is not None)
    assert sorted(given_.get(p, 0) for p in tables["s.parent"].columns["id"]) == sorted(counts)


def test_a_copy_of_the_source_scores_one_everywhere() -> None:
    generated = generate(BLUEPRINT, _source(), GenerationConfig())
    as_source = {t.name: SourceTable(t.rows, t.columns) for t in generated.tables}
    fidelity = measure("gaussian_copula", as_source, generated)
    scores = [m.score for m in fidelity.columns] + [m.score for m in fidelity.pairs]
    scores += [m.score for m in fidelity.relationships]
    scores += [m.score for m in fidelity.cross_pairs]
    assert scores
    assert fidelity.cross_pairs
    assert all(s == 1 for s in scores)
    assert all(c.null_score == 1 for c in fidelity.columns)


def test_the_driving_relationship_keeps_children_per_parent() -> None:
    generated = generate(BLUEPRINT, _source(), GenerationConfig())
    scores = {
        r.relationship: r.score
        for r in measure("gaussian_copula", _source(), generated).relationships
    }
    assert scores["s.orders (customer_id) -> s.customer (id)"] == 1


def test_children_follow_every_parent_they_have() -> None:
    """A line's price follows its order's (the driving parent) and its product's, whose
    foreign key is null in half the lines; the baseline loses both (issue 55)."""
    rng = np.random.default_rng(0)
    orders, products, lines = 300, 100, 900
    order_size = rng.normal(size=orders)
    list_price = rng.normal(size=products)
    order_id = np.repeat(np.arange(orders), 3)
    product_id = rng.integers(0, products, lines)
    sold = rng.random(lines) < 0.5
    blueprint = Blueprint(
        tables=(
            _table("s.orders", ("id", "integer", False), ("size", "float", False)),
            _table("s.product", ("id", "integer", False), ("price", "float", False)),
            _table(
                "s.line",
                ("id", "integer", False),
                ("order_id", "integer", False),
                ("product_id", "integer", True),
                ("amount", "float", False),
                ("price", "float", False),
            ),
        ),
        keys=tuple(Key(table=f"s.{t}", columns=("id",)) for t in ("orders", "product", "line")),
        relationships=(
            _fk("s.line", ("order_id",), "s.orders", ("id",)),
            _fk("s.line", ("product_id",), "s.product", ("id",)),
        ),
    )
    source = {
        "s.orders": SourceTable(orders, {"id": list(range(orders)), "size": order_size.tolist()}),
        "s.product": SourceTable(
            products, {"id": list(range(products)), "price": list_price.tolist()}
        ),
        "s.line": SourceTable(
            lines,
            {
                "id": list(range(lines)),
                "order_id": order_id.tolist(),
                "product_id": [
                    int(p) if s else None for p, s in zip(product_id, sold, strict=True)
                ],
                "amount": (order_size[order_id] + rng.normal(scale=0.2, size=lines)).tolist(),
                "price": np.where(sold, list_price[product_id], rng.normal(size=lines)).tolist(),
            },
        ),
    }

    def cross(generator: str) -> dict[tuple[str, str], float]:
        config = GenerationConfig.model_validate({"generator": generator})
        generated = generate(blueprint, source, config)
        fidelity = measure(config.generator, source, generated)
        return {p.columns: p.score for p in fidelity.cross_pairs}

    copula, baseline = cross("gaussian_copula"), cross("independent_marginals")
    for columns in (("size", "amount"), ("price", "price")):
        assert copula[columns] > 0.97 > 0.6 > baseline[columns]
