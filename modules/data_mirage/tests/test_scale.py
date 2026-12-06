"""The scale factor (issue 57): which tables scale, and what a scaled copy keeps."""

from collections import Counter
from datetime import date

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from data_mirage.domain.fidelity import measure
from data_mirage.domain.generation import (
    GenerationError,
    generate,
    scale_of,
    scaled_rows,
    table_rules,
)
from data_mirage.domain.integrity import check_integrity
from data_mirage.domain.model import (
    Blueprint,
    Column,
    Family,
    GeneratedTable,
    GenerationConfig,
    GeneratorName,
    Key,
    Relationship,
    Role,
    SourceTable,
    Table,
)


def _table(name: str, *columns: tuple[str, Family]) -> Table:
    return Table(
        name=name,
        columns=tuple(
            Column(name=n, data_type=f.upper(), family=f, nullable=False) for n, f in columns
        ),
    )


def _fk(child: str, column: str, parent: str) -> Relationship:
    return Relationship(child=child, child_columns=(column,), parent=parent, parent_columns=("id",))


ROLES: dict[str, Role] = {
    "s.region": "lookup",
    "s.tag": "lookup",
    "s.customer": "entity",
    "s.orders": "fact",
    "s.tag_link": "junction",
    "s.price": "history",
    "s.region_tag": "junction",  # pairs two lookups, so it keeps its rows
}
BLUEPRINT = Blueprint(
    tables=(
        _table("s.region", ("id", "integer"), ("name", "text")),
        _table("s.tag", ("id", "integer")),
        _table("s.customer", ("id", "integer"), ("region_id", "integer"), ("score", "float")),
        _table(
            "s.orders",
            ("id", "integer"),
            ("customer_id", "integer"),
            ("placed", "temporal"),
            ("amount", "integer"),
        ),
        _table("s.tag_link", ("order_id", "integer"), ("tag_id", "integer")),
        _table("s.price", ("customer_id", "integer"), ("since", "temporal"), ("value", "float")),
        _table("s.region_tag", ("region_id", "integer"), ("tag_id", "integer")),
    ),
    keys=(
        Key(table="s.region", columns=("id",), primary=True),
        Key(table="s.tag", columns=("id",), primary=True),
        Key(table="s.customer", columns=("id",), primary=True),
        Key(table="s.orders", columns=("id",), primary=True),
        Key(table="s.tag_link", columns=("order_id", "tag_id"), primary=True),
        Key(table="s.price", columns=("customer_id", "since"), primary=True),
        Key(table="s.region_tag", columns=("region_id", "tag_id"), primary=True),
    ),
    relationships=(
        _fk("s.customer", "region_id", "s.region"),
        _fk("s.orders", "customer_id", "s.customer"),
        _fk("s.tag_link", "order_id", "s.orders"),
        _fk("s.tag_link", "tag_id", "s.tag"),
        _fk("s.price", "customer_id", "s.customer"),
        _fk("s.region_tag", "region_id", "s.region"),
        _fk("s.region_tag", "tag_id", "s.tag"),
    ),
    roles=ROLES,
)
# Driven by a parent of the same scale, so their row counts come from children per parent.
FOLLOWERS = ("s.orders", "s.tag_link", "s.price")
ORDERS_PER_CUSTOMER = [3, 0, 1, 2, 5, 0, 1, 1, 2, 4, 0, 1, 3, 2, 1, 0, 2, 1, 1, 2, 0, 4, 1, 1]
CUSTOMERS = len(ORDERS_PER_CUSTOMER)


def _source() -> dict[str, SourceTable]:
    owners = [c for c, k in enumerate(ORDERS_PER_CUSTOMER, start=1) for _ in range(k)]
    links = [(o, t) for o in range(1, len(owners) + 1) for t in range(1, o % 3 + 2)]
    prices = [(c, v) for c in range(1, CUSTOMERS + 1) for v in range(1, c % 3 + 2)]
    return {
        "s.region": SourceTable(4, {"id": [1, 2, 3, 4], "name": ["n", "s", "e", "w"]}),
        "s.tag": SourceTable(3, {"id": [1, 2, 3]}),
        "s.customer": SourceTable(
            CUSTOMERS,
            {
                "id": list(range(1, CUSTOMERS + 1)),
                "region_id": [1 + c % 3 for c in range(CUSTOMERS)],  # region 4 has none
                "score": [c * 1.5 for c in range(CUSTOMERS)],
            },
        ),
        "s.orders": SourceTable(
            len(owners),
            {
                "id": list(range(1, len(owners) + 1)),
                "customer_id": owners,
                "placed": [date(2024, 1, 1 + i % 28) for i in range(len(owners))],
                "amount": [10 + i % 7 for i in range(len(owners))],
            },
        ),
        "s.tag_link": SourceTable(
            len(links), {"order_id": [o for o, _ in links], "tag_id": [t for _, t in links]}
        ),
        "s.price": SourceTable(
            len(prices),
            {
                "customer_id": [c for c, _ in prices],
                "since": [date(2020 + v, 1, 1) for _, v in prices],
                "value": [c + v / 10 for c, v in prices],
            },
        ),
        "s.region_tag": SourceTable(4, {"region_id": [1, 1, 2, 3], "tag_id": [1, 2, 2, 3]}),
    }


def _rules(blueprint: Blueprint = BLUEPRINT, keep: tuple[str, ...] = ()) -> dict[str, str]:
    return {name: f"{r.rule} {r.reason}" for name, r in table_rules(blueprint, keep).items()}


def test_roles_decide_which_tables_scale() -> None:
    assert _rules() == {
        "s.customer": "scale entity",
        "s.orders": "scale fact",
        "s.price": "scale history",
        "s.region": "keep lookup",
        "s.region_tag": "keep junction",
        "s.tag": "keep lookup",
        "s.tag_link": "scale junction",
    }


def test_keep_overrides_a_role_and_followers_follow_it() -> None:
    rules = _rules(keep=("s.customer",))
    assert rules["s.customer"] == "keep keep_option"
    assert rules["s.price"] == "keep history"  # its only parent keeps its rows
    assert rules["s.orders"] == "scale fact"
    assert rules["s.tag_link"] == "scale junction"


def test_a_run_without_role_claims_scales_every_table() -> None:
    bare = BLUEPRINT.model_copy(update={"roles": {}})
    assert set(_rules(bare).values()) == {"scale no_role"}
    assert _rules(bare, keep=("s.tag",))["s.tag"] == "keep keep_option"


def test_keep_must_name_a_table_of_the_run() -> None:
    with pytest.raises(GenerationError, match=r"s\.nope"):
        table_rules(BLUEPRINT, ("s.nope",))


def test_a_scaled_table_with_rows_keeps_at_least_one() -> None:
    assert scaled_rows(1, 0.5) == 1
    assert scaled_rows(0, 10) == 0
    assert scaled_rows(7, 1) == 7
    assert scaled_rows(5, 0.5) == 2  # rounded half to even
    assert scaled_rows(3, 10) == 30


def _config(
    scale: float, seed: int = 0, generator: GeneratorName = "gaussian_copula"
) -> GenerationConfig:
    return GenerationConfig(
        seed=seed, scale=scale, generator=generator, table_rules=table_rules(BLUEPRINT)
    )


def _children(table: GeneratedTable, column: str, parents: int) -> Counter[int]:
    """How many parents have each number of children."""
    per_parent = Counter(table.columns[column])
    return Counter(per_parent.get(p, 0) for p in range(1, parents + 1))


@pytest.mark.parametrize("generator", ["gaussian_copula", "independent_marginals"])
@pytest.mark.parametrize("scale", [0.5, 1, 3, 10])
def test_a_scaled_copy_keeps_keys_relationships_and_lookups(
    generator: GeneratorName, scale: float
) -> None:
    source = _source()
    config = _config(scale, generator=generator)
    generated = generate(BLUEPRINT, source, config)
    tables = {t.name: t for t in generated.tables}
    checks = check_integrity(tables, generated.keys, generated.relationships)
    assert len(checks) == len(BLUEPRINT.keys) + len(BLUEPRINT.relationships)
    assert all(c.violations == 0 for c in checks), checks
    for name, table in source.items():  # followers take the children their parents draw
        if name not in FOLLOWERS:
            assert tables[name].rows == scaled_rows(table.rows, scale_of(config, name)), name
    at_one = {
        t.name: t for t in generate(BLUEPRINT, source, _config(1, generator=generator)).tables
    }
    for kept in ("s.region", "s.tag", "s.region_tag"):
        assert tables[kept] == at_one[kept]
    if scale == 1:  # the rules change nothing at scale 1
        assert (
            generated.tables
            == generate(BLUEPRINT, source, GenerationConfig(generator=generator)).tables
        )


@pytest.mark.parametrize("scale", [3, 10])
def test_a_whole_scale_keeps_children_per_parent_exactly(scale: int) -> None:
    source = _source()
    generated = generate(BLUEPRINT, source, _config(scale))
    tables = {t.name: t for t in generated.tables}
    for name in FOLLOWERS:
        assert tables[name].rows == source[name].rows * scale
    customers = CUSTOMERS * scale
    orders = Counter(ORDERS_PER_CUSTOMER)
    assert _children(tables["s.orders"], "customer_id", customers) == Counter(
        {k: n * scale for k, n in orders.items()}
    )
    versions = Counter(c % 3 + 1 for c in range(1, CUSTOMERS + 1))
    assert _children(tables["s.price"], "customer_id", customers) == Counter(
        {k: n * scale for k, n in versions.items()}
    )
    # The kept regions get `scale` times their source's customers: the shape, not the count.
    per_region = Counter(tables["s.customer"].columns["region_id"])
    assert sorted(per_region.get(r, 0) for r in (1, 2, 3, 4)) == sorted(
        scale * Counter(source["s.customer"].columns["region_id"]).get(r, 0) for r in (1, 2, 3, 4)
    )
    scores = {
        r.relationship: r.score for r in measure("gaussian_copula", source, generated).relationships
    }
    assert scores["s.customer (region_id) -> s.region (id)"] == 1
    assert scores["s.orders (customer_id) -> s.customer (id)"] == 1
    assert scores["s.price (customer_id) -> s.customer (id)"] == 1


@settings(max_examples=60, deadline=None)
@given(
    scale=st.floats(0.02, 12),
    seed=st.integers(0, 3),
    roles=st.booleans(),
    keep=st.sets(st.sampled_from(sorted(ROLES)), max_size=2),
)
def test_any_scale_holds_every_key_and_relationship(
    scale: float, seed: int, roles: bool, keep: set[str]
) -> None:
    """Also without role claims, where the lookups shrink too, and with any tables kept: a
    junction never pairs a row with the same parent twice, even when its parents shrank."""
    source = _source()
    blueprint = BLUEPRINT if roles else BLUEPRINT.model_copy(update={"roles": {}})
    config = GenerationConfig(seed=seed, scale=scale, table_rules=table_rules(blueprint, keep))
    generated = generate(blueprint, source, config)
    tables = {t.name: t for t in generated.tables}
    checks = check_integrity(tables, generated.keys, generated.relationships)
    assert all(c.violations == 0 for c in checks), checks
    for name in ("s.region", "s.tag"):  # no Relationship drives them
        assert tables[name].rows == scaled_rows(source[name].rows, scale_of(config, name))
