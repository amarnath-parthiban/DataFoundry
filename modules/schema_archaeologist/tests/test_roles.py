"""Role rules (ticket 016), their ground truth, and how roles are scored."""

from importlib.resources import files
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schema_archaeologist.domain.claims import ROLES, Evidence, InferredKey, InferredRelationship
from schema_archaeologist.domain.profiles import AssetProfile
from schema_archaeologist.domain.roles import ROLE_FEATURES, label_roles
from schema_archaeologist.domain.structure import AssetStructure, ColumnStructure, SnapshotStructure
from schema_archaeologist.evaluation.benchmarks import (
    Roles,
    TrueRole,
    benchmark_names,
    load_benchmark,
)
from schema_archaeologist.evaluation.harness import name_roles
from schema_archaeologist.evaluation.metrics import score_roles


def _table(name: str, *columns: tuple[str, str]) -> AssetStructure:
    return AssetStructure(
        qualified_name=f"main.{name}",
        kind="table",
        columns=tuple(
            ColumnStructure(name=c, ordinal=i, data_type=t, nullable=False)
            for i, (c, t) in enumerate(columns)
        ),
    )


def _key(asset: str, *columns: str) -> InferredKey:
    return InferredKey(
        id=uuid4(),
        asset=f"main.{asset}",
        columns=columns,
        confidence=0.9,
        matches_declared=False,
        evidence=Evidence(),
    )


def _link(dependent: str, column: str, referenced: str) -> InferredRelationship:
    return InferredRelationship(
        id=uuid4(),
        dependent_asset=f"main.{dependent}",
        dependent_columns=(column,),
        referenced_asset=f"main.{referenced}",
        referenced_columns=("id",),
        confidence=0.9,
        matches_declared=False,
        evidence=Evidence(),
    )


INT, TEXT, REAL, DATE = "INTEGER", "TEXT", "REAL", "DATE"
STRUCTURE = SnapshotStructure(
    assets=(
        _table("genre", ("id", INT), ("name", TEXT)),
        _table("customer", ("id", INT), ("name", TEXT), ("email", TEXT), ("phone", TEXT)),
        _table(
            "orders",
            ("id", INT),
            ("customer_id", INT),
            ("ordered_at", DATE),
            ("total", REAL),
            ("last_update", "TIMESTAMP"),
        ),
        _table("order_line", ("order_id", INT), ("product_id", INT), ("quantity", INT)),
        _table("product", ("id", INT), ("name", TEXT), ("genre_id", INT), ("price", REAL)),
        _table("product_genre", ("product_id", INT), ("genre_id", INT)),
        _table("price_history", ("product_id", INT), ("valid_from", DATE), ("price", REAL)),
    )
)
ROWS = {
    "genre": 5,
    "customer": 100,
    "orders": 1000,
    "order_line": 3000,
    "product": 500,
    "product_genre": 800,
    "price_history": 1500,
}
KEYS = [
    _key("genre", "id"),
    _key("customer", "id"),
    _key("orders", "id"),
    _key("order_line", "order_id", "product_id"),
    _key("product", "id"),
    _key("product_genre", "product_id", "genre_id"),
    _key("price_history", "product_id", "valid_from"),
]
LINKS = [
    _link("orders", "customer_id", "customer"),
    _link("order_line", "order_id", "orders"),
    _link("order_line", "product_id", "product"),
    _link("product", "genre_id", "genre"),
    _link("product_genre", "product_id", "product"),
    _link("product_genre", "genre_id", "genre"),
    _link("price_history", "product_id", "product"),
]
PROFILES = [AssetProfile(asset=f"main.{a}", row_count=n, columns=()) for a, n in ROWS.items()]


def test_rules_label_each_kind_of_table() -> None:
    roles = {r.asset: r for r in label_roles(STRUCTURE, PROFILES, KEYS, LINKS)}

    assert {a.removeprefix("main."): r.role for a, r in roles.items()} == {
        "genre": "lookup",
        "customer": "entity",
        "orders": "fact",
        "order_line": "fact",
        "product": "entity",
        "product_genre": "junction",
        "price_history": "history",
    }
    # The default role is less certain than one a rule names.
    assert roles["main.customer"].confidence == 0.5
    assert roles["main.orders"].confidence == 1.0
    # A Key of references with measures, under a fact, holds that fact's lines.
    assert "main.orders" in roles["main.order_line"].message
    # The audit timestamp is not an event date.
    assert roles["main.orders"].evidence.features["event_dates"] == 1.0


def test_a_key_with_a_date_is_a_history_even_when_its_reference_is_missed() -> None:
    links = [link for link in LINKS if link.dependent_asset != "main.price_history"]
    roles = {r.asset: r.role for r in label_roles(STRUCTURE, PROFILES, KEYS, links)}

    assert roles["main.price_history"] == "history"


def test_a_one_column_date_key_is_not_a_history() -> None:
    keys = [k for k in KEYS if k.asset != "main.price_history"]
    keys.append(_key("price_history", "valid_from"))
    roles = {r.asset: r.role for r in label_roles(STRUCTURE, PROFILES, keys, LINKS)}

    assert roles["main.price_history"] != "history"


def test_role_evidence_holds_features_and_counts_only() -> None:
    for role in label_roles(STRUCTURE, PROFILES, KEYS, LINKS):
        assert set(role.evidence.features) == {*ROLE_FEATURES, "references_fact"}
        assert set(role.evidence.observations) == {"row_count"}
        assert role.subject_key == f"role:{role.role}:{role.asset}"


def test_a_junction_without_measures_under_a_fact_stays_a_junction() -> None:
    structure = STRUCTURE.model_copy(
        update={
            "assets": (
                *STRUCTURE.assets,
                _table("order_reason", ("order_id", INT), ("reason_id", INT)),
                _table("reason", ("id", INT), ("name", TEXT)),
            )
        }
    )
    keys = [*KEYS, _key("order_reason", "order_id", "reason_id"), _key("reason", "id")]
    links = [
        *LINKS,
        _link("order_reason", "order_id", "orders"),
        _link("order_reason", "reason_id", "reason"),
    ]
    profiles = [
        *PROFILES,
        AssetProfile(asset="main.order_reason", row_count=900, columns=()),
        AssetProfile(asset="main.reason", row_count=3, columns=()),
    ]

    roles = {r.asset: r.role for r in label_roles(structure, profiles, keys, links)}

    assert roles["main.order_reason"] == "junction"


@given(
    rows=st.lists(st.integers(min_value=0, max_value=10_000), min_size=7, max_size=7),
    links=st.sets(st.tuples(st.integers(0, 6), st.integers(0, 6))),
)
def test_every_table_gets_exactly_one_role(rows: list[int], links: set[tuple[int, int]]) -> None:
    names = [a.qualified_name.removeprefix("main.") for a in STRUCTURE.assets]
    profiles = [
        AssetProfile(asset=f"main.{n}", row_count=r, columns=())
        for n, r in zip(names, rows, strict=True)
    ]
    relationships = [_link(names[d], "id", names[r]) for d, r in links]

    roles = label_roles(STRUCTURE, profiles, KEYS, relationships)

    assert sorted(r.asset for r in roles) == sorted(a.qualified_name for a in STRUCTURE.assets)
    assert {r.role for r in roles} <= set(ROLES)


def test_name_only_baseline_reads_names_alone() -> None:
    assert name_roles(STRUCTURE) == {
        "main.genre": "entity",
        "main.customer": "entity",
        "main.orders": "fact",
        "main.order_line": "fact",
        "main.product": "entity",
        "main.product_genre": "junction",
        "main.price_history": "history",
    }


def test_role_scores_count_a_wrong_role_against_both_roles() -> None:
    truth = Roles(
        roles=(
            TrueRole(asset="a", role="lookup", justification="."),
            TrueRole(asset="b", role="entity", justification="."),
            TrueRole(asset="c", role="fact", justification="."),
        )
    )

    scores = score_roles({"a": "lookup", "b": "lookup", "unlabelled": "fact"}, truth)

    assert (scores["lookup"].true_positives, scores["lookup"].false_positives) == (1, 1)
    assert scores["entity"].false_negatives == 1
    # "c" was never labelled by the rules: a miss for fact; "unlabelled" is not scored.
    assert (scores["fact"].false_negatives, scores["fact"].false_positives) == (1, 0)


@pytest.mark.parametrize("name", benchmark_names())
def test_every_benchmark_table_has_one_justified_role(name: str) -> None:
    benchmark = load_benchmark(name)
    truth = benchmark.ground_truth
    tables = {k.asset for k in truth.keys} | {
        a for r in truth.relationships for a in (r.from_asset, r.to_asset)
    }
    labelled = [r.asset for r in benchmark.roles.roles]

    assert sorted(labelled) == sorted(tables)
    assert all(r.justification.endswith(".") for r in benchmark.roles.roles)


def test_no_holdout_has_role_labels() -> None:
    """Roles are labelled for benchmarks only, until ticket 016's next sealed holdout."""
    holdouts = files("schema_archaeologist.evaluation") / "holdout"
    assert [h.name for h in holdouts.iterdir() if (h / "roles.json").is_file()] == []
