"""Name handling and the features that read structure across candidates."""

from collections import Counter

import pytest

from schema_archaeologist.domain.candidates import KeyCandidate
from schema_archaeologist.domain.features import (
    FeatureContext,
    _range_fit,
    key_features,
    relationship_features,
)
from schema_archaeologist.domain.names import NameIndex, table_prefix
from schema_archaeologist.domain.profiles import (
    ColumnProfile,
    Containment,
    InclusionCandidate,
    Scalar,
)
from schema_archaeologist.domain.structure import SnapshotStructure


@pytest.mark.parametrize(
    ("columns", "prefix"),
    [
        (["o_orderkey", "o_custkey"], "o_"),
        (["ps_partkey", "ps_suppkey", "ps_comment"], "ps_"),
        (["customer_id", "customer_name"], "customer_"),
        (["id", "o_custkey"], ""),
        (["o_custkey"], ""),
        (["o_", "o_custkey"], ""),
        (["_a", "_b"], ""),
    ],
)
def test_table_prefix(columns: list[str], prefix: str) -> None:
    assert table_prefix(columns) == prefix


def test_run_together_names_split_at_known_endings_and_leading_entities() -> None:
    names = ["address", "addressid", "billtoaddressid", "productphotoid", "cust", "customer"]
    index = NameIndex(names, entities=["address", "product", "customer"])
    assert index.tokens("billtoaddressid") == ["billto", "address", "id"]
    assert index.tokens("productphotoid") == ["product", "photo", "id"]
    # `cust` is a word of this source but not an entity: it does not cut `customer`.
    assert index.tokens("customer") == ["customer"]
    assert NameIndex(names).tokens("productphotoid") == ["productphoto", "id"]


def test_coverage_is_the_weighted_share_of_the_target_that_names_spell_out() -> None:
    index = NameIndex(["vendor", "vendorid", "businessentityid", "o_custkey", "customer"])
    assert index.coverage(["vendorid"], "vendor", ignore={"id"}) == 1.0
    assert index.coverage(["o_custkey"], "customer", ignore={"key"}) == 1.0
    assert index.coverage(["businessentityid"], "vendor", ignore={"id"}) == 0.0
    assert index.coverage(["vendorid"], "id", ignore={"id"}) == 0.0


def _profile(asset: str, column: str, values: list[Scalar]) -> ColumnProfile:
    present = [v for v in values if v is not None]
    lengths = [len(str(v)) for v in present]
    return ColumnProfile(
        asset=asset,
        column=column,
        null_count=len(values) - len(present),
        distinct_count=len(set(present)),
        min_value=min(present) if present else None,
        max_value=max(present) if present else None,
        min_length=min(lengths, default=None),
        max_length=max(lengths, default=None),
        mean_length=sum(lengths) / len(lengths) if lengths else None,
    )


def test_range_fit_is_the_share_of_a_numeric_range_inside_the_referenced_one() -> None:
    def fit(dependent: list[Scalar], referenced: list[Scalar]) -> float:
        return _range_fit(_profile("s.d", "c", dependent), _profile("s.r", "c", referenced))

    assert fit([2, 5], [1, 10]) == 1.0
    assert fit([1, 11], [1, 10]) == pytest.approx(0.9)  # one stray value past the end
    assert fit([20, 30], [1, 10]) == 0.0
    assert fit(["b", "z"], ["a", "c"]) == 0.0  # text has no share
    assert fit([1, 2], ["a", "b"]) == 0.5
    assert fit([None], [1, 2]) == 0.5


Table = dict[str, tuple[str, list[Scalar]]]


def _context(
    tables: dict[str, Table],
    keys: list[tuple[str, tuple[str, ...]]],
    links: list[tuple[str, str, str, str]],
) -> tuple[FeatureContext, list[Containment]]:
    structure = SnapshotStructure.model_validate(
        {
            "assets": [
                {
                    "qualified_name": asset,
                    "kind": "table",
                    "columns": [
                        {"name": c, "ordinal": i, "data_type": t, "nullable": True}
                        for i, (c, (t, _)) in enumerate(columns.items())
                    ],
                }
                for asset, columns in tables.items()
            ]
        }
    )
    profiles = {
        (asset, c): _profile(asset, c, values)
        for asset, columns in tables.items()
        for c, (_, values) in columns.items()
    }
    rows = {asset: len(next(iter(columns.values()))[1]) for asset, columns in tables.items()}
    containments = [
        Containment(
            candidate=InclusionCandidate(
                dependent_asset=dependent,
                dependent_columns=(column,),
                referenced_asset=referenced,
                referenced_columns=(key,),
            ),
            dependent_distinct=profiles[(dependent, column)].distinct_count,
            missing_distinct=0,
        )
        for dependent, column, referenced, key in links
    ]
    context = FeatureContext.build(
        structure,
        profiles,
        rows,
        [KeyCandidate(asset=a, columns=c) for a, c in keys],
        containments,
    )
    return context, containments


def test_a_reference_down_a_hierarchy_is_credited_to_the_most_specific_table() -> None:
    ids: list[Scalar] = list(range(1, 11))
    context, containments = _context(
        {
            "s.entity": {"entity_id": ("INTEGER", ids)},
            "s.person": {"entity_id": ("INTEGER", ids[:8])},
            "s.employee": {"entity_id": ("INTEGER", ids[:3])},
            "s.pay": {"entity_id": ("INTEGER", [1, 1, 2, 3])},
        },
        [
            ("s.entity", ("entity_id",)),
            ("s.person", ("entity_id",)),
            ("s.employee", ("entity_id",)),
        ],
        [
            ("s.pay", "entity_id", "s.employee", "entity_id"),
            ("s.pay", "entity_id", "s.person", "entity_id"),
            ("s.pay", "entity_id", "s.entity", "entity_id"),
            ("s.employee", "entity_id", "s.person", "entity_id"),
            ("s.employee", "entity_id", "s.entity", "entity_id"),
        ],
    )
    features = {
        (c.candidate.dependent_asset, c.candidate.referenced_asset): relationship_features(
            context, c
        )
        for c in containments
    }
    assert features[("s.pay", "s.employee")]["most_specific"] == 1.0
    assert features[("s.pay", "s.person")]["most_specific"] == 0.0
    assert features[("s.employee", "s.person")]["most_specific"] == 1.0
    # `entity_id` names the root, but the root is not the most specific holder of the values.
    entity = features[("s.pay", "s.entity")]
    assert (entity["most_specific"], entity["names_referenced_table"]) == (0.0, 0.0)


def test_an_association_tables_leading_references_are_its_key() -> None:
    context, _ = _context(
        {
            "s.film": {"film_id": ("INTEGER", [1, 2, 3])},
            "s.category": {"category_id": ("INTEGER", [7, 8])},
            "s.film_category": {
                "film_id": ("INTEGER", [1, 2, 3]),
                "category_id": ("INTEGER", [7, 7, 8]),
                "last_update": ("TEXT", ["x", "y", "z"]),
            },
        },
        [
            ("s.film", ("film_id",)),
            ("s.category", ("category_id",)),
            ("s.film_category", ("film_id",)),
        ],
        [
            ("s.film_category", "film_id", "s.film", "film_id"),
            ("s.film_category", "category_id", "s.category", "category_id"),
        ],
    )
    none: Counter[tuple[str, tuple[str, ...]]] = Counter()
    pair = key_features(
        context, KeyCandidate(asset="s.film_category", columns=("film_id", "category_id")), none
    )
    single = key_features(
        context, KeyCandidate(asset="s.film_category", columns=("film_id",)), none
    )
    wider = key_features(
        context,
        KeyCandidate(asset="s.film_category", columns=("film_id", "category_id", "last_update")),
        none,
    )
    assert (pair["association"], pair["redundant"], pair["leading"]) == (1.0, 0.0, 1.0)
    assert (single["inside_association"], single["redundant"]) == (1.0, 0.0)
    assert (wider["association"], wider["redundant"]) == (0.0, 1.0)
    # A table's own identity is not a reference: film.film_id starts no association.
    assert context.association("s.film") == frozenset()
