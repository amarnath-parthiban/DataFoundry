import math
import random
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import numpy as np
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from data_mirage.domain import dp
from data_mirage.domain.dp import generate_dp
from data_mirage.domain.fidelity import measure
from data_mirage.domain.generation import (
    ORDER_MIN_ROWS,
    Generated,
    GenerationError,
    _deal,
    _Gap,
    _gaps,
    _Marginal,
    _repaired,
    _without_repeats,
    as_numbers,
    generate,
    number_decoder,
)
from data_mirage.domain.integrity import check_integrity
from data_mirage.domain.model import (
    MIN_EPSILON,
    Blueprint,
    Column,
    Family,
    GenerationConfig,
    Key,
    Relationship,
    SourceTable,
    Table,
)
from data_mirage.evaluation.harness import generator_for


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
            ("photo", "other", False),
            ("avatar", "binary", True),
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
                "avatar": [
                    None if i % 4 else bytes([i, 7]) * (1 + i % 3) for i in range(CUSTOMERS)
                ],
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
    assert customer.text_classes["name"].kind == "free_text"
    assert set(customer.text_classes) == {"name"}
    assert set(next(t for t in generated.tables if t.name == "s.customer").columns["photo"]) == {
        None
    }
    assert customer.reasons == {"photo": "no generator for type OTHER"}


def test_binary_columns_get_random_bytes_in_the_source_length_range() -> None:
    source = _source()
    generated = generate(BLUEPRINT, source, GenerationConfig())
    customer = next(s for s in generated.summaries if s.name == "s.customer")
    assert customer.columns["avatar"] == "random"
    made = next(t for t in generated.tables if t.name == "s.customer").columns["avatar"]
    present = [v for v in made if v is not None]
    assert present
    assert all(isinstance(v, bytes) and 2 <= len(v) <= 6 for v in present)
    assert not set(present) & set(source["s.customer"].columns["avatar"])  # nothing copied


def test_a_binary_key_gets_unique_bytes() -> None:
    blueprint = Blueprint(
        tables=(_table("s.blob", ("id", "binary", False)),),
        keys=(Key(table="s.blob", columns=("id",), primary=True),),
    )
    source = {"s.blob": SourceTable(30, {"id": [bytes([i]) for i in range(30)]})}
    made = generate(blueprint, source, GenerationConfig()).tables[0].columns["id"]
    assert len(set(made)) == 30
    assert all(isinstance(v, bytes) for v in made)


@settings(max_examples=40, deadline=None)
@given(
    counts=st.lists(st.integers(0, 6), min_size=1, max_size=12),
    nulls=st.integers(0, 3),
    others=st.integers(1, 4),
    seed=st.integers(0, 2**32),
)
def test_any_children_per_parent_keeps_integrity(
    counts: list[int], nulls: int, others: int, seed: int
) -> None:
    parents = len(counts)
    owners: list[object] = [p for p, k in enumerate(counts, start=1) for _ in range(k)]
    owners += [None] * nulls
    # A second parent, as a fact's second dimension: its counts must be kept too (issue 56).
    seconds: list[object] = [None if i % 5 == 4 else 1 + i * i % others for i in range(len(owners))]
    blueprint = Blueprint(
        tables=(
            _table("s.parent", ("id", "integer", False)),
            _table("s.other", ("id", "integer", False)),
            _table(
                "s.child",
                ("id", "integer", False),
                ("parent_id", "integer", True),
                ("other_id", "integer", True),
            ),
        ),
        keys=(
            Key(table="s.parent", columns=("id",), primary=True),
            Key(table="s.other", columns=("id",), primary=True),
        ),
        relationships=(
            _fk("s.child", ("parent_id",), "s.parent", ("id",)),
            _fk("s.child", ("other_id",), "s.other", ("id",)),
        ),
    )
    source = {
        "s.parent": SourceTable(parents, {"id": list(range(1, parents + 1))}),
        "s.other": SourceTable(others, {"id": list(range(1, others + 1))}),
        "s.child": SourceTable(
            len(owners),
            {"id": list(range(len(owners))), "parent_id": owners, "other_id": seconds},
        ),
    }
    generated = generate(blueprint, source, GenerationConfig(seed=seed))
    tables = {t.name: t for t in generated.tables}
    assert tables["s.child"].rows == len(owners)
    assert all(
        c.violations == 0 for c in check_integrity(tables, generated.keys, generated.relationships)
    )
    for column, parent, source_counts in (
        ("parent_id", "s.parent", counts),
        ("other_id", "s.other", [seconds.count(p) for p in range(1, others + 1)]),
    ):
        given_ = Counter(v for v in tables["s.child"].columns[column] if v is not None)
        assert sorted(given_.get(p, 0) for p in tables[parent].columns["id"]) == sorted(
            source_counts
        )


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_a_composite_link_to_a_junction_wins_over_single_links_on_its_columns(seed: int) -> None:
    # Issue #148: AdventureWorks' salesorderdetail -> specialofferproduct, beside links from
    # each of its two columns alone. Only some offer and product pairs exist.
    pairs = [(o, p) for o in range(1, 6) for p in range(1, 9) if (o + p) % 3 == 0]
    lines = [pairs[i % len(pairs)] for i in range(60)]
    blueprint = Blueprint(
        tables=(
            _table("s.offer", ("id", "integer", False)),
            _table("s.product", ("id", "integer", False)),
            _table(
                "s.offer_product", ("offer_id", "integer", False), ("product_id", "integer", False)
            ),
            _table(
                "s.line",
                ("id", "integer", False),
                ("offer_id", "integer", False),
                ("product_id", "integer", False),
            ),
        ),
        keys=(
            Key(table="s.offer", columns=("id",), primary=True),
            Key(table="s.product", columns=("id",), primary=True),
            Key(table="s.offer_product", columns=("offer_id", "product_id"), primary=True),
            Key(table="s.line", columns=("id",), primary=True),
        ),
        relationships=(
            _fk("s.offer_product", ("offer_id",), "s.offer", ("id",)),
            _fk("s.offer_product", ("product_id",), "s.product", ("id",)),
            _fk("s.line", ("offer_id",), "s.offer", ("id",)),
            _fk("s.line", ("product_id",), "s.product", ("id",)),
            _fk(
                "s.line",
                ("offer_id", "product_id"),
                "s.offer_product",
                ("offer_id", "product_id"),
            ),
        ),
    )
    source = {
        "s.offer": SourceTable(5, {"id": list(range(1, 6))}),
        "s.product": SourceTable(8, {"id": list(range(1, 9))}),
        "s.offer_product": SourceTable(
            len(pairs), {"offer_id": [o for o, _ in pairs], "product_id": [p for _, p in pairs]}
        ),
        "s.line": SourceTable(
            len(lines),
            {
                "id": list(range(1, len(lines) + 1)),
                "offer_id": [o for o, _ in lines],
                "product_id": [p for _, p in lines],
            },
        ),
    }
    generated = generate(blueprint, source, GenerationConfig(seed=seed))
    tables = {t.name: t for t in generated.tables}
    checks = check_integrity(tables, generated.keys, generated.relationships)
    assert [c for c in checks if c.violations] == []


def _shared_id_checks(
    ids: dict[str, list[int]], links: list[tuple[str, str]], seed: int
) -> list[str]:
    """The integrity checks that fail for tables whose key `id` also links to other tables."""
    blueprint = Blueprint(
        tables=tuple(_table(name, ("id", "integer", False)) for name in ids),
        keys=tuple(Key(table=name, columns=("id",), primary=True) for name in ids),
        relationships=tuple(_fk(child, ("id",), parent, ("id",)) for child, parent in links),
    )
    source = {name: SourceTable(len(rows), {"id": rows}) for name, rows in ids.items()}
    generated = generate(blueprint, source, GenerationConfig(seed=seed))
    tables = {t.name: t for t in generated.tables}
    checks = check_integrity(tables, generated.keys, generated.relationships)
    return [c.subject for c in checks if c.violations]


@given(
    names=st.permutations(["s.a", "s.b", "s.c", "s.d"]),
    sizes=st.lists(st.integers(1, 40), min_size=4, max_size=4),
    skips=st.sets(st.sampled_from([(2, 0), (3, 0), (3, 1)])),
    seed=st.integers(0, 2**16),
)
@example(names=["s.a", "s.b", "s.c", "s.d"], sizes=[40, 30, 20, 10], skips={(2, 0)}, seed=0)
def test_links_from_one_column_to_a_chain_of_parents_all_hold(
    names: list[str], sizes: list[int], skips: set[tuple[int, int]], seed: int
) -> None:
    # AdventureWorks' emailaddress -> person -> businessentity, with emailaddress ->
    # businessentity inferred beside them: whatever the names, each table's ids are some of the
    # next one's.
    ids = {
        name: list(range(1, size + 1))
        for name, size in zip(names, sorted(sizes, reverse=True), strict=True)
    }
    links = [(names[i], names[j]) for i, j in {(1, 0), (2, 1), (3, 2)} | skips]
    assert _shared_id_checks(ids, links, seed) == []


def test_a_nearer_parent_that_links_back_does_not_take_over() -> None:
    # s.b and s.c hold the same ids and link to each other. Each also links to s.a, which has
    # to fill both: filled from one another, neither would ever have a value to copy.
    ids = {"s.a": list(range(1, 31)), "s.b": list(range(1, 31)), "s.c": list(range(1, 31))}
    links = [("s.b", "s.a"), ("s.c", "s.a"), ("s.b", "s.c"), ("s.c", "s.b")]
    assert _shared_id_checks(ids, links, seed=0) == []


@settings(deadline=None)
@given(
    users=st.integers(2, 12),
    teams=st.integers(2, 12),
    kept=st.floats(0.05, 1),
    nulls=st.integers(0, 5),
    seed=st.integers(0, 2**16),
)
@example(users=12, teams=12, kept=1, nulls=0, seed=0)
def test_a_key_of_two_links_beside_the_primary_one_stays_unique(
    users: int, teams: int, kept: float, nulls: int, seed: int
) -> None:
    # AdventureWorks' salesterritoryhistory: (businessentityid, territoryid) is a Key, but not
    # the primary one. A null team repeats freely, as in SQL.
    pairs: list[tuple[int, int | None]] = [(u, t) for u in range(users) for t in range(teams)]
    pairs = random.Random(seed).sample(pairs, max(1, round(kept * len(pairs))))  # noqa: S311
    pairs += [(0, None)] * nulls
    blueprint = Blueprint(
        tables=(
            _table(
                "s.member",
                ("id", "integer", False),
                ("u", "integer", False),
                ("t", "integer", True),
            ),
            _table("s.team", ("id", "integer", False)),
            _table("s.user", ("id", "integer", False)),
        ),
        keys=(
            Key(table="s.member", columns=("id",), primary=True),
            Key(table="s.member", columns=("t", "u")),
        ),
        relationships=(
            _fk("s.member", ("t",), "s.team", ("id",)),
            _fk("s.member", ("u",), "s.user", ("id",)),
        ),
    )
    source = {
        "s.member": SourceTable(
            len(pairs),
            {
                "id": list(range(len(pairs))),
                "u": [u for u, _ in pairs],
                "t": [t for _, t in pairs],
            },
        ),
        "s.team": SourceTable(teams, {"id": list(range(teams))}),
        "s.user": SourceTable(users, {"id": list(range(users))}),
    }
    generated = generate(blueprint, source, GenerationConfig(seed=seed))
    tables = {t.name: t for t in generated.tables}
    checks = check_integrity(tables, generated.keys, generated.relationships)
    assert [c.subject for c in checks if c.violations] == []
    for column in ("t", "u"):  # each parent keeps its children, and the nulls stay
        real = Counter(source["s.member"].columns[column])
        made = Counter(tables["s.member"].columns[column])
        assert made.pop(None, 0) == real.pop(None, 0)
        assert sorted(made.values()) == sorted(real.values())


@pytest.mark.parametrize("seed", range(5))
def test_a_junction_keeps_each_parents_children_per_parent(seed: int) -> None:
    # Every order has two tags, and tag popularity is skewed: drawn uniformly, it flattens.
    per_tag = [20, 12, 8, 6, 4, 3, 3, 2, 1, 1]
    tags = [t for t, k in enumerate(per_tag, start=1) for _ in range(k)]
    orders = list(range(1, 31))
    links = sorted([*zip(orders, tags[:30], strict=True), *zip(orders, tags[30:], strict=True)])
    blueprint = Blueprint(
        tables=(
            _table("s.orders", ("id", "integer", False)),
            _table("s.tag", ("id", "integer", False)),
            _table("s.tag_link", ("order_id", "integer", False), ("tag_id", "integer", False)),
        ),
        keys=(
            Key(table="s.orders", columns=("id",), primary=True),
            Key(table="s.tag", columns=("id",), primary=True),
            Key(table="s.tag_link", columns=("order_id", "tag_id"), primary=True),
        ),
        relationships=(
            _fk("s.tag_link", ("order_id",), "s.orders", ("id",)),
            _fk("s.tag_link", ("tag_id",), "s.tag", ("id",)),
        ),
    )
    source = {
        "s.orders": SourceTable(30, {"id": list(range(1, 31))}),
        "s.tag": SourceTable(len(per_tag), {"id": list(range(1, len(per_tag) + 1))}),
        "s.tag_link": SourceTable(
            len(links), {"order_id": [o for o, _ in links], "tag_id": [t for _, t in links]}
        ),
    }
    assert len(set(links)) == len(links)
    generated = generate(blueprint, source, GenerationConfig(seed=seed))
    tables = {t.name: t for t in generated.tables}
    assert all(
        c.violations == 0 for c in check_integrity(tables, generated.keys, generated.relationships)
    )
    scores = {
        r.relationship: r.score for r in measure("gaussian_copula", source, generated).relationships
    }
    assert scores["s.tag_link (order_id) -> s.orders (id)"] == 1
    assert scores["s.tag_link (tag_id) -> s.tag (id)"] >= 0.8


def test_a_copy_of_the_source_scores_one_everywhere() -> None:
    generated = generate(BLUEPRINT, _source(), GenerationConfig())
    as_source = {t.name: SourceTable(t.rows, t.columns) for t in generated.tables}
    fidelity = measure("gaussian_copula", as_source, generated)
    scores = [m.score for m in fidelity.columns] + [m.score for m in fidelity.pairs]
    scores += [m.score for m in fidelity.relationships]
    scores += [m.score for m in fidelity.cross_pairs]
    assert fidelity.seasonality
    scores += [s for m in fidelity.seasonality for s in (m.weekday_score, m.month_score)]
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


def _sdv(seed: int = 1) -> Generated:
    """The optional SDV adapter (ADR 0011); the test skips unless the `sdv` extra is installed."""
    pytest.importorskip("sdv")
    from data_mirage.infrastructure.sdv_generator import generate_with_sdv

    return generate_with_sdv(BLUEPRINT, _source(), GenerationConfig(seed=seed, generator="sdv"))


def test_sdv_keeps_the_built_in_keys_links_and_holdout() -> None:
    made = _sdv()
    built_in = generate(BLUEPRINT, _source(), GenerationConfig(seed=1))
    assert made.fitted == built_in.fitted
    assert made.summaries == built_in.summaries
    checks = check_integrity({t.name: t for t in made.tables}, made.keys, made.relationships)
    assert all(c.violations == 0 for c in checks), checks


def test_sdv_keeps_column_types_and_its_seed() -> None:
    made = {t.name: t.columns for t in _sdv().tables}
    placed = [v for v in made["s.orders"]["placed"] if v is not None]
    assert placed
    assert all(isinstance(v, date) for v in placed)
    assert all(isinstance(v, float) for v in made["s.orders"]["amount"] if v is not None)
    assert all(isinstance(v, int) for v in made["s.line"]["qty"] if v is not None)
    # SDV keeps rare labels such as "vip"; the privacy audit reports them, nothing filters them.
    assert set(made["s.customer"]["segment"]) - {None} <= {"retail", "wholesale", "vip"}
    assert _sdv(7) == _sdv(7)
    assert _sdv(7) != _sdv(8)


def _dp(epsilon: float = 1.0, seed: int = 0, noise: int = 0) -> Generated:
    """The experimental DP generator (ADR 0013), its noise from a seeded source for the test."""
    config = GenerationConfig(seed=seed, generator="dp", epsilon=epsilon)
    return generate_dp(BLUEPRINT, _source(), config, random.Random(noise))  # noqa: S311


def test_dp_keeps_the_built_in_keys_links_holdout_and_random_columns() -> None:
    made = _dp()
    built_in = generate(BLUEPRINT, _source(), GenerationConfig(generator="independent_marginals"))
    assert made.fitted == built_in.fitted
    checks = check_integrity({t.name: t for t in made.tables}, made.keys, made.relationships)
    assert all(c.violations == 0 for c in checks), checks
    for table, same, summary in zip(made.tables, built_in.tables, built_in.summaries, strict=True):
        for name, method in summary.columns.items():
            if method not in ("marginal", "categorical"):
                assert table.columns[name] == same.columns[name], (table.name, name)


def test_dp_noise_comes_from_its_own_source_and_the_rows_from_the_seed() -> None:
    assert _dp(seed=7, noise=1) == _dp(seed=7, noise=1)
    assert _dp(seed=7, noise=1) != _dp(seed=7, noise=2)


def test_dp_draws_few_valued_columns_by_value_and_drops_values_under_k_noisy_rows() -> None:
    made = {t.name: t.columns for t in _dp(epsilon=1e9).tables}
    source = _source()
    assert "vip" not in made["s.customer"]["segment"]
    for table, column in [("s.line", "qty"), ("s.orders", "placed"), ("s.orders", "amount")]:
        drawn = [v for v in made[table][column] if v is not None]
        assert drawn
        assert set(drawn) <= set(source[table].columns[column]), column


def test_dp_bins_a_long_tailed_column_by_ratio() -> None:
    sizes = [round(10 ** (i / 100)) for i in range(1000)]  # 1 to about 1e10, mostly distinct
    blueprint = Blueprint(
        tables=(_table("s.t", ("id", "integer", False), ("size", "integer", False)),),
        keys=(Key(table="s.t", columns=("id",), primary=True),),
    )
    source = {"s.t": SourceTable(1000, {"id": list(range(1000)), "size": sizes})}
    config = GenerationConfig(generator="dp", epsilon=1e9)
    (made,) = generate_dp(blueprint, source, config, random.Random(0)).tables  # noqa: S311
    drawn = [v for v in made.columns["size"] if isinstance(v, int) and 1 <= v <= max(sizes)]
    assert len(drawn) == len(made.columns["size"])
    # Equal-width bins would put the median near 1e8, three decades off; equal-ratio ones
    # keep it within a decade of the source's 1e5.
    assert abs(np.log10(float(np.median(drawn)) / float(np.median(sizes)))) < 1


def test_only_the_dp_generator_takes_an_epsilon() -> None:
    with pytest.raises(ValidationError, match="needs an epsilon"):
        GenerationConfig(generator="dp")
    with pytest.raises(ValidationError, match="needs an epsilon"):
        GenerationConfig(epsilon=1.0)
    # Infinity would add no noise and NaN none either; a subnormal overflows the noise scale.
    for bad in (0, -1.0, math.inf, math.nan, 1e-320, MIN_EPSILON / 2):
        with pytest.raises(ValidationError):
            GenerationConfig(generator="dp", epsilon=bad)
    assert GenerationConfig(generator="dp", epsilon=MIN_EPSILON).epsilon == MIN_EPSILON


def test_the_smallest_epsilon_still_generates() -> None:
    generated = _dp(epsilon=MIN_EPSILON)
    assert all(t.rows > 0 for t in generated.tables)


def test_geometric_noise_has_the_spread_its_epsilon_sets() -> None:
    noise = dp.geometric(20_000, 1.0, random.Random(0))  # noqa: S311
    alpha = math.exp(-1.0 / 2)  # sensitivity 2
    assert abs(noise.mean()) < 0.1
    assert noise.var() == pytest.approx(2 * alpha / (1 - alpha) ** 2, rel=0.1)


_PAIRS = st.lists(st.tuples(st.integers(0, 3), st.integers(0, 3)), min_size=2, max_size=25)


@given(_PAIRS)
def test_tau_a_is_concordant_minus_discordant_pairs_over_all_pairs(
    rows: list[tuple[int, int]],
) -> None:
    x, y = (np.asarray(column, dtype=float) for column in zip(*rows, strict=True))
    n = len(rows)
    signed = sum(
        np.sign(x[i] - x[j]) * np.sign(y[i] - y[j]) for i in range(n) for j in range(i + 1, n)
    )
    assert dp.tau_a(x, y) == pytest.approx(signed / (n * (n - 1) / 2), abs=1e-9)


@given(_PAIRS, st.integers(0, 24), st.tuples(st.integers(0, 3), st.integers(0, 3)))
def test_one_row_moves_tau_a_by_at_most_4_over_n(
    rows: list[tuple[int, int]], row: int, other: tuple[int, int]
) -> None:
    """The sensitivity the DP generator's correlation noise is calibrated to."""
    changed = list(rows)
    changed[row % len(rows)] = other
    before, after = (
        dp.tau_a(*(np.asarray(c, dtype=float) for c in zip(*r, strict=True)))
        for r in (rows, changed)
    )
    assert abs(before - after) <= 4 / len(rows) + 1e-9


def test_the_harness_imports_sdv_only_when_asked() -> None:
    assert generator_for("gaussian_copula") is generate
    assert generator_for("dp") is generate_dp
    pytest.importorskip("sdv")
    from data_mirage.infrastructure.sdv_generator import generate_with_sdv

    assert generator_for("sdv") is generate_with_sdv


def test_without_the_sdv_extra_the_sdv_generator_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "data_mirage.infrastructure.sdv_generator", None)
    with pytest.raises(GenerationError, match="uv sync --extra sdv"):
        generator_for("sdv")


def test_a_cycle_of_nullable_foreign_keys_generates() -> None:
    # Departments and employees reference each other's keys through nullable columns.
    blueprint = Blueprint(
        tables=(
            _table("s.dept", ("id", "integer", False), ("manager_id", "integer", True)),
            _table("s.emp", ("id", "integer", False), ("dept_id", "integer", True)),
        ),
        keys=(
            Key(table="s.dept", columns=("id",), primary=True),
            Key(table="s.emp", columns=("id",), primary=True),
        ),
        relationships=(
            _fk("s.dept", ("manager_id",), "s.emp", ("id",)),
            _fk("s.emp", ("dept_id",), "s.dept", ("id",)),
        ),
    )
    source = {
        "s.dept": SourceTable(2, {"id": [1, 2], "manager_id": [1, None]}),
        "s.emp": SourceTable(3, {"id": [1, 2, 3], "dept_id": [1, 1, None]}),
    }
    generated = generate(blueprint, source, GenerationConfig())
    tables = {t.name: t for t in generated.tables}
    checks = check_integrity(tables, generated.keys, generated.relationships)
    assert len(checks) == 4
    assert all(c.violations == 0 for c in checks)


def test_a_ring_of_not_null_key_columns_refuses() -> None:
    # Each table's key is a foreign key to the other's, so no column can start the copying.
    blueprint = Blueprint(
        tables=(_table("s.a", ("id", "integer", False)), _table("s.b", ("id", "integer", False))),
        keys=(
            Key(table="s.a", columns=("id",), primary=True),
            Key(table="s.b", columns=("id",), primary=True),
        ),
        relationships=(_fk("s.a", ("id",), "s.b", ("id",)), _fk("s.b", ("id",), "s.a", ("id",))),
    )
    source = {"s.a": SourceTable(2, {"id": [1, 2]}), "s.b": SourceTable(2, {"id": [1, 2]})}
    with pytest.raises(GenerationError, match=r"in a cycle: s\.a \(id\) -> s\.b \(id\)"):
        generate(blueprint, source, GenerationConfig())


STORE = Blueprint(
    tables=(_table("s.store", ("id", "integer", False), ("manager_id", "integer", False)),),
    keys=(Key(table="s.store", columns=("id",), primary=True),),
)


@pytest.mark.parametrize("generator", ["gaussian_copula", "independent_marginals"])
def test_a_unique_column_without_a_key_stays_unique(generator: str) -> None:
    # Pagila's store.manager_staff_id (issue 53): {1, 2} over two rows, under no Key.
    source = {"s.store": SourceTable(2, {"id": [1, 2], "manager_id": [1, 2]})}
    for seed in range(20):
        config = GenerationConfig.model_validate({"seed": seed, "generator": generator})
        generated = generate(STORE, source, config)
        assert set(generated.tables[0].columns["manager_id"]) == {1, 2}
        fidelity = measure(config.generator, source, generated)
        assert fidelity.unique_columns is not None
        assert [(u.column, u.kept) for u in fidelity.unique_columns] == [("manager_id", True)]
        assert fidelity.uniqueness_preserved == 1


def test_a_column_with_a_repeat_or_one_value_is_not_made_unique() -> None:
    source = {
        "s.store": SourceTable(3, {"id": [1, 2, 3], "manager_id": [7, 7, 9]}),
        "s.one": SourceTable(3, {"id": [1, 2, 3], "manager_id": [5, None, None]}),
    }
    blueprint = Blueprint(
        tables=(STORE.tables[0], STORE.tables[0].model_copy(update={"name": "s.one"})),
        keys=(STORE.keys[0], Key(table="s.one", columns=("id",), primary=True)),
    )
    fidelity = measure("gaussian_copula", source, generate(blueprint, source, GenerationConfig()))
    assert fidelity.unique_columns == ()
    assert fidelity.uniqueness_preserved is None


@settings(max_examples=60, deadline=None)
@given(
    values=st.lists(st.integers(-(10**6), 10**6), min_size=2, max_size=40, unique=True),
    nulls=st.integers(0, 5),
    seed=st.integers(0, 2**32),
)
def test_a_unique_column_stays_unique_while_its_range_has_room(
    values: list[int], nulls: int, seed: int
) -> None:
    column: list[object] = [*values, *[None] * nulls]
    rows = len(column)
    blueprint = Blueprint(
        tables=(_table("s.t", ("id", "integer", False), ("x", "integer", True)),),
        keys=(Key(table="s.t", columns=("id",), primary=True),),
    )
    source = {"s.t": SourceTable(rows, {"id": list(range(rows)), "x": column})}
    generated = generate(blueprint, source, GenerationConfig(seed=seed))
    made = [v for v in generated.tables[0].columns["x"] if v is not None]
    fitted = [v for i in generated.fitted["s.t"] if isinstance(v := column[i], int)]
    if max(fitted) - min(fitted) + 1 >= 2 * len(made):  # the integers the marginal can give
        assert len(set(made)) == len(made)


def _unique_table(family: Family = "integer") -> Blueprint:
    return Blueprint(
        tables=(_table("s.t", ("id", "integer", False), ("x", family, False)),),
        keys=(Key(table="s.t", columns=("id",), primary=True),),
    )


def test_a_unique_column_whose_distribution_runs_out_keeps_repeats() -> None:
    # Two values for twenty rows: a not-null column whose source rows are mostly null.
    column: list[object] = [1, 2, *[None] * 18]
    source = {"s.t": SourceTable(20, {"id": list(range(20)), "x": column})}
    config = GenerationConfig(holdout_share=0)
    generated = generate(_unique_table(), source, config)
    assert set(generated.tables[0].columns["x"]) == {1, 2}
    fidelity = measure(config.generator, source, generated)
    assert fidelity.unique_columns is not None
    assert [u.kept for u in fidelity.unique_columns] == [False]
    assert fidelity.uniqueness_preserved == 0


@pytest.mark.parametrize("seed", range(3))
def test_a_dense_range_comes_out_as_a_permutation_of_itself(seed: int) -> None:
    column: list[object] = list(range(1, 201))
    source = {"s.t": SourceTable(200, {"id": list(range(200)), "x": column})}
    generated = generate(_unique_table(), source, GenerationConfig(seed=seed, holdout_share=0))
    assert sorted(generated.tables[0].columns["x"]) == column  # type: ignore[type-var]


def test_a_unique_label_column_is_left_to_its_draws() -> None:
    # Unique labels survive only with rare labels allowed; made unique, each would be copied.
    column: list[object] = [f"label {i}" for i in range(10)]
    source = {"s.t": SourceTable(10, {"id": list(range(10)), "x": column})}
    config = GenerationConfig(rare_label_min_rows=1)
    generated = generate(_unique_table("text"), source, config)
    assert generated.summaries[0].columns["x"] == "categorical"
    assert measure(config.generator, source, generated).unique_columns == ()


def _two_values(at: float, calls: list[int]) -> _Marginal:
    """A marginal of 0 below `at` and 1 from it, noting how many values each read asks for."""

    def invert(u: np.ndarray) -> list[object]:
        calls.append(len(u))
        return [int(x >= at) for x in u.tolist()]

    return _Marginal("marginal", 0.0, lambda v: 0.0, invert)


def test_running_out_of_values_costs_a_few_columns_of_draws() -> None:
    rows = 10_000
    calls: list[int] = []
    marginal = _two_values(0.5, calls)
    made = _without_repeats([0, 1, *[0] * (rows - 2)], marginal, np.random.default_rng(0))
    assert set(made) == {0, 1}
    assert max(calls) <= rows
    assert sum(calls) <= 6 * rows


@pytest.mark.parametrize("seed", range(5))
def test_a_value_the_draws_rarely_reach_is_still_found(seed: int) -> None:
    marginal = _two_values(0.9995, [])
    assert set(_without_repeats([0] * 1000, marginal, np.random.default_rng(seed))) == {0, 1}


TRIPS = Blueprint(
    tables=(
        _table("s.city", ("id", "integer", False), ("founded", "temporal", False)),
        _table(
            "s.trip",
            ("id", "integer", False),
            ("city_id", "integer", False),
            ("booked", "temporal", False),
            ("left", "temporal", True),
            ("back", "temporal", True),
            ("fare", "decimal", False),
        ),
    ),
    keys=(
        Key(table="s.city", columns=("id",), primary=True),
        Key(table="s.trip", columns=("id",), primary=True),
    ),
    relationships=(_fk("s.trip", ("city_id",), "s.city", ("id",)),),
)


def _trips(rows: int = 120) -> dict[str, SourceTable]:
    """Booked, then left (null in every seventh row), then back; every city founded before."""
    rng = np.random.default_rng(7)
    booked = [date(2024, 1, 1) + timedelta(days=int(d)) for d in rng.integers(0, 365, rows)]
    left = [
        None if i % 7 == 0 else b + timedelta(days=int(d))
        for i, (b, d) in enumerate(zip(booked, rng.integers(0, 30, rows), strict=True))
    ]
    back = [
        None if v is None else v + timedelta(days=int(d))
        for v, d in zip(left, rng.integers(1, 15, rows), strict=True)
    ]
    return {
        "s.city": SourceTable(
            5, {"id": [1, 2, 3, 4, 5], "founded": [date(2023, 1, 1 + i) for i in range(5)]}
        ),
        "s.trip": SourceTable(
            rows,
            {
                "id": list(range(rows)),
                "city_id": [1 + i % 5 for i in range(rows)],
                "booked": booked,
                "left": left,
                "back": back,
                "fare": [Decimal(f"{(i * 37) % 500}.50") for i in range(rows)],
            },
        ),
    }


def _orders(
    generator: str, seed: int, source: dict[str, SourceTable], blueprint: Blueprint | None = None
) -> dict[tuple[str | None, str, str], float | None]:
    config = GenerationConfig.model_validate({"seed": seed, "generator": generator})
    fidelity = measure(config.generator, source, generate(blueprint or TRIPS, source, config))
    assert fidelity.date_orders is not None
    return {(o.relationship, *o.columns): o.violation_rate for o in fidelity.date_orders}


WITHIN = [(None, "booked", "left"), (None, "booked", "back"), (None, "left", "back")]
ACROSS = [
    ("s.trip (city_id) -> s.city (id)", "founded", column) for column in ("booked", "left", "back")
]


@pytest.mark.parametrize("seed", range(5))
def test_dates_ordered_in_every_fitted_row_stay_ordered_in_every_row(seed: int) -> None:
    source = _trips()
    generated = generate(TRIPS, source, GenerationConfig(seed=seed))
    trip = next(t for t in generated.tables if t.name == "s.trip").columns
    for first, then in [(a, b) for _, a, b in WITHIN]:
        pairs = [(a, b) for a, b in zip(trip[first], trip[then], strict=True) if a and b]
        assert pairs
        assert all(a <= b for a, b in pairs)  # type: ignore[operator]
    assert any(v is None for v in trip["left"])  # nulls stay
    orders = _orders("gaussian_copula", seed, source)
    assert list(orders) == WITHIN + ACROSS
    assert all(orders[o] == 0 for o in WITHIN)


SHOP = Blueprint(
    tables=(
        _table("s.person", ("id", "integer", False), ("born", "temporal", False)),
        _table(
            "s.account",
            ("id", "integer", False),
            ("person_id", "integer", False),
            ("opened", "temporal", False),
        ),
        _table(
            "s.payment",
            ("id", "integer", False),
            ("account_id", "integer", True),
            ("sent", "temporal", False),
            ("settled", "temporal", True),
            ("amount", "decimal", False),
        ),
    ),
    keys=tuple(
        Key(table=t, columns=("id",), primary=True) for t in ("s.person", "s.account", "s.payment")
    ),
    relationships=(
        _fk("s.account", ("person_id",), "s.person", ("id",)),
        _fk("s.payment", ("account_id",), "s.account", ("id",)),
    ),
)


def _shop(rows: int = 600) -> dict[str, SourceTable]:
    """People over four years; accounts opened soon after; payments sent soon after that."""
    rng = np.random.default_rng(3)
    people, accounts = rows // 6, rows // 3

    def after(starts: list[date], days: int) -> list[date]:
        return [
            s + timedelta(days=int(d))
            for s, d in zip(starts, rng.integers(0, days, len(starts)), strict=True)
        ]

    born = after([date(2020, 1, 1)] * people, 1400)
    owner = [i % people for i in range(accounts)]
    opened = after([born[i] for i in owner], 60)
    account = [i % accounts for i in range(rows)]
    sent = after([opened[i] for i in account], 60)
    settled = after(sent, 10)
    return {
        "s.person": SourceTable(people, {"id": list(range(people)), "born": born}),
        "s.account": SourceTable(
            accounts, {"id": list(range(accounts)), "person_id": owner, "opened": opened}
        ),
        "s.payment": SourceTable(
            rows,
            {
                "id": list(range(rows)),
                "account_id": [None if i % 50 == 0 else a for i, a in enumerate(account)],
                "sent": sent,
                "settled": [None if i % 9 == 0 else s for i, s in enumerate(settled)],
                "amount": [Decimal(int(v)) for v in rng.integers(1, 900, rows)],
            },
        ),
    }


@pytest.mark.parametrize("seed", range(3))
def test_child_rows_are_dealt_to_parents_that_come_before_them(seed: int) -> None:
    source = _shop()
    ordered = _orders("gaussian_copula", seed, source, SHOP)
    baseline = _orders("independent_marginals", seed, source, SHOP)
    across = [o for o in ordered if o[0] is not None]
    assert len(across) == 3  # born/opened, opened/sent, opened/settled
    for order in across:
        after, before = ordered[order], baseline[order]
        assert after is not None
        assert before is not None
        assert after < before / 3  # some rows can fit nowhere
    assert ordered[(None, "sent", "settled")] == 0  # rows move whole
    copy = generate(SHOP, source, GenerationConfig(seed=seed))
    checks = check_integrity({t.name: t for t in copy.tables}, copy.keys, copy.relationships)
    assert all(c.violations == 0 for c in checks)


def test_held_out_rows_do_not_change_how_rows_are_dealt() -> None:
    source, config = _shop(), GenerationConfig(seed=1)
    copy = generate(SHOP, source, config)
    kept = set(copy.fitted["s.person"])
    born = source["s.person"].columns["born"]
    changed = {
        **source,
        "s.person": SourceTable(
            len(born),
            {
                **source["s.person"].columns,
                "born": [b if i in kept else date(2035, 1, 1) for i, b in enumerate(born)],
            },
        ),
    }
    assert len(kept) < len(born)
    assert generate(SHOP, changed, config).tables == copy.tables


DAYS = st.one_of(st.just(math.nan), st.integers(0, 6).map(float))


@given(
    st.lists(st.tuples(DAYS, DAYS), min_size=1, max_size=7),
    st.floats(0, 1),
    st.integers(0, 2**16),
)
def test_dealing_moves_every_row_once_and_places_as_many_as_can_be(
    pairs: list[tuple[float, float]], follow: float, seed: int
) -> None:
    start, end = (np.asarray(side) for side in zip(*pairs, strict=True))
    row_at = _deal(start, end, follow, np.random.default_rng(seed))
    assert sorted(row_at) == list(range(len(pairs)))

    def fits(place: int, row: int) -> bool:
        return not start[place] > end[row]  # a missing date fits anywhere

    def place(row: int, seen: set[int]) -> bool:  # an augmenting path: the known best
        for p in range(len(pairs)):
            if fits(p, row) and p not in seen:
                seen.add(p)
                if p not in holder or place(holder[p], seen):
                    holder[p] = row
                    return True
        return False

    holder: dict[int, int] = {}
    best = sum(place(row, set()) for row in range(len(pairs)))
    assert sum(fits(p, r) for p, r in enumerate(row_at)) >= best


def test_the_baseline_is_measured_not_ordered() -> None:
    # The baseline stays independent marginals: it shows in the record as violation rates.
    source = _trips()
    baseline = _orders("independent_marginals", 0, source)
    assert all(baseline[o] is not None for o in WITHIN + ACROSS)
    assert any(baseline[o] for o in WITHIN)
    # Cities are founded in 2023 and trips booked in 2024, so even unordered draws keep these.
    assert all(_orders("gaussian_copula", 0, source)[o] == 0 for o in ACROSS)


def test_held_out_rows_never_decide_an_order() -> None:
    source = _trips()
    fitted = set(generate(TRIPS, source, GenerationConfig()).fitted["s.trip"])
    held_out = next(
        i for i in range(120) if i not in fitted and source["s.trip"].columns["left"][i]
    )
    fitted_row = next(i for i in sorted(fitted) if source["s.trip"].columns["left"][i])

    def broken(row: int) -> dict[str, SourceTable]:
        columns = {name: list(v) for name, v in source["s.trip"].columns.items()}
        columns["left"][row] = date(2023, 12, 1)  # before every booking, after every founding
        return {**source, "s.trip": SourceTable(120, columns)}

    assert _orders("gaussian_copula", 0, broken(held_out))[(None, "booked", "left")] == 0
    assert (None, "booked", "left") not in _orders("gaussian_copula", 0, broken(fitted_row))

    # A held-out trip comes back ten years after it left: no copy's gap comes near it.
    far = timedelta(days=3650)
    columns = {name: list(v) for name, v in source["s.trip"].columns.items()}
    columns["back"][held_out] = columns["left"][held_out] + far  # type: ignore[operator]
    sealed = {**source, "s.trip": SourceTable(120, columns)}
    for seed in range(3):
        trip = generate(TRIPS, sealed, GenerationConfig(seed=seed)).tables[1].columns
        for booked, left, back in zip(trip["booked"], trip["left"], trip["back"], strict=True):
            start = max(s for s in (booked, left) if isinstance(s, date))
            assert not isinstance(back, date) or back - start < far


@settings(max_examples=40, deadline=None)
@given(
    rows=st.lists(
        st.tuples(
            st.one_of(st.none(), st.integers(0, 10**8)), st.one_of(st.none(), st.integers(0, 10**7))
        ),
        min_size=2,
        max_size=40,
    ),
    seed=st.integers(0, 2**32),
)
def test_an_ordered_datetime_pair_holds_in_every_generated_row(
    rows: list[tuple[int | None, int | None]], seed: int
) -> None:
    start = [
        None if s is None else datetime(2020, 1, 1, tzinfo=UTC) + timedelta(seconds=s)
        for s, _ in rows
    ]
    end = [
        None if s is None or g is None else v + timedelta(seconds=g)  # type: ignore[operator]
        for (s, g), v in zip(rows, start, strict=True)
    ]
    blueprint = Blueprint(
        tables=(
            _table(
                "s.t", ("id", "integer", False), ("a", "temporal", True), ("b", "temporal", True)
            ),
        ),
        keys=(Key(table="s.t", columns=("id",), primary=True),),
    )
    source = {"s.t": SourceTable(len(rows), {"id": list(range(len(rows))), "a": start, "b": end})}
    config = GenerationConfig(seed=seed)
    generated = generate(blueprint, source, config)
    gaps = sum(end[i] is not None for i in generated.fitted["s.t"])
    if gaps < max(ORDER_MIN_ROWS, config.rare_label_min_rows):
        return  # too few fitted gaps to keep the pair ordered: it is measured only
    made = generated.tables[0].columns
    assert all(a <= b for a, b in zip(made["a"], made["b"], strict=True) if a and b)  # type: ignore[operator]


@pytest.mark.parametrize("seed", range(5))
def test_a_unique_column_drawn_after_a_start_stays_unique(seed: int) -> None:
    # Every row starts on one day; the ends differ, ten days apart (issues 53 and 62).
    start: list[object] = [date(2024, 1, 1)] * 100
    end: list[object] = [date(2024, 1, 1) + timedelta(days=10 * i) for i in range(100)]
    blueprint = Blueprint(
        tables=(
            _table(
                "s.t", ("id", "integer", False), ("a", "temporal", False), ("b", "temporal", False)
            ),
        ),
        keys=(Key(table="s.t", columns=("id",), primary=True),),
    )
    source = {"s.t": SourceTable(100, {"id": list(range(100)), "a": start, "b": end})}
    config = GenerationConfig(seed=seed, holdout_share=0)
    generated = generate(blueprint, source, config)
    made = generated.tables[0].columns["b"]
    assert len(set(made)) == len(made)
    fidelity = measure(config.generator, source, generated)
    assert fidelity.unique_columns is not None
    assert [(u.column, u.kept) for u in fidelity.unique_columns] == [("b", True)]
    assert fidelity.date_orders is not None
    assert [(o.columns, o.violation_rate) for o in fidelity.date_orders] == [(("a", "b"), 0)]


@pytest.mark.parametrize("seed", range(3))
def test_an_ordered_column_keeps_its_own_draw_unless_it_breaks_the_order(
    seed: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = GenerationConfig(seed=seed)
    made = generate(TRIPS, _trips(), config).tables[1].columns
    monkeypatch.setattr("data_mirage.domain.generation._gaps", lambda *_: {})
    own = generate(TRIPS, _trips(), config).tables[1].columns  # the same draws, none moved
    assert made["booked"] == own["booked"]
    moved = 0
    for name, starts in (("left", ("booked",)), ("back", ("booked", "left"))):
        breaks = []
        for row, drawn in enumerate(own[name]):
            latest = max((s for c in starts if isinstance(s := made[c][row], date)), default=None)
            breaks.append(isinstance(drawn, date) and latest is not None and drawn < latest)
            if breaks[-1]:  # moved after its start, or swapped for another row's null
                assert made[name][row] is None or made[name][row] >= latest  # type: ignore[operator]
        taken = [d for d, broke in zip(own[name], breaks, strict=True) if broke]
        for row, drawn in enumerate(own[name]):
            # Kept, or swapped for the draw of a row that breaks the order.
            assert breaks[row] or made[name][row] in (drawn, *taken)
        moved += sum(breaks)
    assert moved  # the copula alone breaks the order somewhere


def test_a_pair_with_too_few_gaps_is_measured_not_moved() -> None:
    # 4 fitted gaps: under rare_label_min_rows, moving a date would read one of them back.
    d: list[object] = [date(2024, 1, day) for day in range(1, 9)]
    columns = {"a": d[:4], "b": d[4:]}
    own = _Marginal("marginal", 0.0, lambda _: 0.0, lambda u: [])
    modelled = {name: (own, values, i) for i, (name, values) in enumerate(columns.items())}
    source = {"s.t": SourceTable(4, columns)}
    assert not _gaps("s.t", modelled, source, range(4), 5)
    assert list(_gaps("s.t", modelled, source, range(4), 4)) == ["b"]
    config = GenerationConfig(holdout_share=0)
    blueprint = Blueprint(
        tables=(_table("s.t", ("a", "temporal", False), ("b", "temporal", False)),)
    )
    fidelity = measure(config.generator, source, generate(blueprint, source, config))
    assert fidelity.date_orders is not None
    assert [o.columns for o in fidelity.date_orders] == [("a", "b")]  # still measured


def test_a_moved_date_reads_the_gaps_of_its_starts_weekday() -> None:
    # Orders on Mondays ship that week, orders on Fridays the next week: never on a weekend.
    monday, friday = date(2024, 1, 1), date(2024, 1, 5)
    gap = _Gap(
        starts=((None, "a"),),
        gaps=np.arange(8.0),  # pooled: a Monday order read here could ship on a weekend
        decode=number_decoder([monday]),
        kind=date,
        by_weekday={0: np.arange(5.0), 4: np.arange(3.0, 8.0)},
    )
    # The last row has no value, and a start too late to take a moved row's draw in a swap.
    days = [monday.toordinal()] * 50 + [friday.toordinal()] * 50
    latest = np.asarray([*days, np.nan, friday.toordinal()])
    drawn: list[object] = [date(2023, 12, 1)] * 100 + [date(2023, 12, 1), None]
    out = _repaired(drawn, gap, latest, False, np.random.default_rng(0))
    assert all(monday <= d <= date(2024, 1, 5) for d in out[:50])  # type: ignore[operator]
    assert all(date(2024, 1, 8) <= d <= date(2024, 1, 12) for d in out[50:100])  # type: ignore[operator]
    assert out[100:] == [date(2023, 12, 1), None]  # no start, or no value: left as drawn


@pytest.mark.parametrize(
    ("sentinel", "last"),
    [
        (date(9999, 1, 1), date.max),
        (datetime(9999, 1, 1), datetime.max),
        (datetime(9999, 1, 1, tzinfo=UTC), datetime.max.replace(tzinfo=UTC)),
    ],
)
def test_a_date_past_the_calendars_end_reads_as_its_last(sentinel: object, last: object) -> None:
    # employees writes an open end as 9999-01-01: a later start plus that gap has no date.
    numbers, decode = as_numbers([sentinel]), number_decoder([sentinel])
    assert numbers is not None
    assert decode(numbers[0]) == sentinel
    assert decode(numbers[0] * 1.01) == last


def test_a_moved_date_swaps_draws_with_a_row_that_can_take_its_own() -> None:
    # AdventureWorks' shapes (issue 62): a history row's modified date is its end date, and a
    # bill of materials has no end date where it starts in December. Start plus gap alone put
    # every moved row on its start's weekday, or in a month the column never has.
    mon, tue, wed, dec = (date(2024, 1, d) for d in (1, 2, 3, 31))
    gap = _Gap(
        starts=((None, "a"),),
        gaps=np.zeros(5),
        decode=number_decoder([mon]),
        kind=date,
        by_weekday={},
    )
    starts = [tue, tue, None, mon, dec, mon, tue, tue, wed]
    latest = np.asarray([np.nan if s is None else s.toordinal() for s in starts])
    drawn: list[object] = [mon, mon, tue, tue, wed, None, mon, tue, None]
    out = _repaired(drawn, gap, latest, False, np.random.default_rng(0))
    # Rows 0 and 1 take the Tuesdays of rows 2 and 3, whose starts allow a Monday. Row 4 takes
    # row 5's null. No row left can take row 6's Monday: it moves to its start plus gap.
    assert out == [tue, tue, mon, mon, None, wed, tue, tue, None]


@settings(max_examples=60, deadline=None)
@given(
    rows=st.lists(
        st.tuples(
            st.one_of(st.none(), st.integers(0, 20)), st.one_of(st.none(), st.integers(0, 20))
        ),
        min_size=1,
        max_size=30,
    ),
    gaps=st.lists(st.integers(0, 5), min_size=1, max_size=8),
    seed=st.integers(0, 2**32 - 1),
    unique=st.booleans(),
)
# A unique column whose one moved row swaps with the row that drew its start plus gap.
@example(rows=[(5, 1), (None, 5)], gaps=[0], seed=0, unique=True)
def test_a_repair_keeps_the_order_and_loses_a_drawn_value_only_where_no_swap_is_found(
    rows: list[tuple[int | None, int | None]], gaps: list[int], seed: int, unique: bool
) -> None:
    first = date(2024, 1, 1)
    starts = [None if s is None else first + timedelta(days=s) for s, _ in rows]
    drawn: list[object] = [None if v is None else first + timedelta(days=v) for _, v in rows]
    if unique:  # a unique column's draws all differ
        drawn = [None if v in drawn[:i] else v for i, v in enumerate(drawn)]
    gap = _Gap(
        starts=((None, "a"),),
        gaps=np.sort(np.asarray(gaps, dtype=float)),
        decode=number_decoder([first]),
        kind=date,
        by_weekday={},
    )
    latest = np.asarray([np.nan if s is None else s.toordinal() for s in starts])
    out = _repaired(drawn, gap, latest, unique, np.random.default_rng(seed))
    pairs = zip(starts, drawn, strict=True)
    broken = [s is not None and isinstance(v, date) and v < s for s, v in pairs]
    taken = {v for v, broke in zip(drawn, broken, strict=True) if broke}
    swapped = 0
    for start, own, made, broke in zip(starts, drawn, out, broken, strict=True):
        assert start is None or made is None or start <= made  # type: ignore[operator]
        if not broke and made != own:
            assert made in taken  # a row that keeps its order changes only in a swap
            swapped += 1
    # Each swap keeps both draws; only a moved row with no partner loses its own.
    assert (Counter(drawn) - Counter(out)).total() <= sum(broken) - swapped
    if unique and swapped == sum(broken):  # every moved row swapped: a swap never repeats
        values = [v for v in out if v is not None]
        assert len(set(values)) == len(values)


def test_orders_in_a_cycle_through_nulls_still_generate() -> None:
    # a <= b, b <= c and c <= a, each over rows where the third is null.
    d = [date(2024, 1, day) for day in range(1, 7)]
    columns: dict[str, list[object]] = {
        "id": list(range(6)),
        "a": [d[0], d[1], None, None, d[4], d[5]],
        "b": [d[2], d[3], d[0], d[1], None, None],
        "c": [None, None, d[2], d[3], d[0], d[1]],
    }
    blueprint = Blueprint(
        tables=(
            _table(
                "s.t",
                ("id", "integer", False),
                ("a", "temporal", True),
                ("b", "temporal", True),
                ("c", "temporal", True),
            ),
        ),
        keys=(Key(table="s.t", columns=("id",), primary=True),),
    )
    source = {"s.t": SourceTable(6, columns)}
    config = GenerationConfig(holdout_share=0)
    fidelity = measure(config.generator, source, generate(blueprint, source, config))
    assert fidelity.date_orders is not None
    assert [o.columns for o in fidelity.date_orders] == [("a", "b"), ("c", "a"), ("b", "c")]
