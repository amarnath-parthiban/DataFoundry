from collections.abc import Sequence

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schema_archaeologist.domain import candidates
from schema_archaeologist.domain.candidates import KeyCandidate
from schema_archaeologist.domain.profiles import (
    ColumnProfile,
    Containment,
    InclusionCandidate,
    Scalar,
)
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.domain.types import type_family


@pytest.mark.parametrize(
    ("data_type", "family"),
    [
        ("INTEGER", "integer"),
        ("BIGINT", "integer"),
        ("SMALLINT", "integer"),
        ("NUMERIC(10, 2)", "decimal"),
        ("MONEY", "decimal"),
        ("VARCHAR(20)", "text"),
        ("NVARCHAR(40)", "text"),
        ("CHAR(3)", "text"),
        ("TEXT", "text"),
        ("UUID", "uuid"),
        ("TIMESTAMP", "temporal"),
        ("DATETIME", "temporal"),
        ("DATE", "temporal"),
        ("DOUBLE PRECISION", "float"),
        ("REAL", "float"),
        ("BOOLEAN", "boolean"),
        ("BIT", "boolean"),
        ("BYTEA", "binary"),
        ("BLOB", "binary"),
        ("INTERVAL", "other"),
        ("POINT", "other"),
        ("ARRAY", "other"),
        ("TSVECTOR", "other"),
        ("JSONB", "other"),
    ],
)
def test_type_family(data_type: str, family: str) -> None:
    assert type_family(data_type) == family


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


def _shop() -> tuple[SnapshotStructure, dict[tuple[str, str], ColumnProfile], dict[str, int]]:
    data: Data = {
        "s.customer": {
            "id": ("INTEGER", [1, 2, 3]),
            "email": ("TEXT", ["a", "b", "c"]),
            "score": ("REAL", [1.0, 2.0, 3.0]),
        },
        "s.orders": {
            "id": ("INTEGER", [1, 2, 3, 4]),  # overlaps customer.id, too many distinct
            "customer_id": ("INTEGER", [1, 1, 2, None]),
            "note": ("TEXT", [None, None, None, None]),
        },
        "s.tag": {
            "order_id": ("INTEGER", [10, 10, 11]),
            "label": ("TEXT", ["a", "b", "a"]),
        },
    }
    return _build(data)


Data = dict[str, dict[str, tuple[str, list[Scalar]]]]


def _build(
    data: Data,
) -> tuple[SnapshotStructure, dict[tuple[str, str], ColumnProfile], dict[str, int]]:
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
                for asset, columns in data.items()
            ]
            + [{"qualified_name": "s.v", "kind": "view", "columns": []}]
        }
    )
    profiles = {
        (asset, c): _profile(asset, c, values)
        for asset, columns in data.items()
        for c, (_, values) in columns.items()
    }
    rows = {asset: len(next(iter(columns.values()))[1]) for asset, columns in data.items()}
    return structure, profiles, rows


def test_single_column_keys_need_no_nulls_and_full_distinctness() -> None:
    structure, profiles, rows = _shop()
    keys = candidates.single_column_keys(structure, profiles, rows)
    assert {(k.asset, k.columns) for k in keys} == {
        ("s.customer", ("id",)),
        ("s.customer", ("email",)),  # REAL score is unique too, but floats are never keys
        ("s.orders", ("id",)),
    }


def _stock() -> tuple[SnapshotStructure, dict[tuple[str, str], ColumnProfile], dict[str, int]]:
    return _build(
        {
            "s.stock": {
                "rowguid": ("UUID", ["u1", "u2", "u3", "u4"]),
                "shop_id": ("INTEGER", [1, 1, 2, 2]),
                "item_id": ("INTEGER", [5, 6, 5, 6]),
                "price": ("REAL", [1.0, 2.0, 3.0, 4.0]),
            },
        }
    )


def test_a_single_column_key_does_not_stop_the_composite_search() -> None:
    structure, profiles, rows = _stock()
    singles = candidates.single_column_keys(structure, profiles, rows)
    assert [k.columns for k in singles] == [("rowguid",)]
    pairs, _ = candidates.composite_key_candidates(structure, profiles, rows, singles, 2, 200)
    assert [k.columns for k in pairs] == [("shop_id", "item_id")]


@pytest.mark.parametrize("cap", [1, 2, 5, 6, 200])
def test_every_composite_candidate_is_kept_or_counted_as_capped(cap: int) -> None:
    # Two integer and two text columns, no Key: six pairs, all worth a check. As a composite
    # Key's columns, (a, b) can come from three integer columns and (a, s) from both families.
    structure, profiles, rows = _build(
        {
            "s.wide": {
                "a": ("INTEGER", [1, 1, 2, 2]),
                "b": ("INTEGER", [1, 2, 1, 2]),
                "s": ("TEXT", ["x", "y", "y", "x"]),
                "t": ("TEXT", ["x", "x", "y", "y"]),
            },
            "s.other": {
                "p": ("INTEGER", [1, 1]),
                "q": ("INTEGER", [1, 1]),
                "r": ("INTEGER", [1, 1]),
                "u": ("TEXT", ["x", "x"]),
            },
        }
    )
    kept, capped = candidates.composite_key_candidates(structure, profiles, rows, [], 2, cap)
    assert (len(kept), capped) == (min(cap, 6), max(0, 6 - cap))

    for columns, pairings in ((("a", "b"), 3 * 2), (("a", "s"), 3 * 1), (("s", "t"), 0)):
        key = KeyCandidate(asset="s.wide", columns=columns)
        links, capped = candidates.relationship_candidates(structure, [key], cap)
        assert (len(links), capped) == (min(cap, pairings), max(0, pairings - cap))


def test_leading_key_candidates_are_leading_supersets_of_a_known_key() -> None:
    structure, profiles, rows = _stock()
    singles = candidates.single_column_keys(structure, profiles, rows)
    leading = candidates.leading_key_candidates(structure, profiles, singles, 3)
    assert [k.columns for k in leading] == [
        ("rowguid", "shop_id"),
        ("rowguid", "shop_id", "item_id"),
    ]
    # A leading prefix that is a Key itself ends the run.
    known = [*singles, KeyCandidate(asset="s.stock", columns=("rowguid", "shop_id"))]
    assert candidates.leading_key_candidates(structure, profiles, known, 3) == []
    # A float or a column with nulls ends it too: customer stops at REAL score, orders at
    # customer_id, and tag has no known Key to hold.
    shop, shop_profiles, shop_rows = _shop()
    shop_keys = candidates.single_column_keys(shop, shop_profiles, shop_rows)
    leading = candidates.leading_key_candidates(shop, shop_profiles, shop_keys, 3)
    assert [(k.asset, k.columns) for k in leading] == [("s.customer", ("id", "email"))]


def test_relationship_candidates_are_type_compatible_and_skip_the_key_itself() -> None:
    structure, _, _ = _shop()
    found, _ = candidates.relationship_candidates(
        structure, [KeyCandidate(asset="s.customer", columns=("id",))], 50
    )
    assert {(c.dependent_asset, c.dependent_columns) for c in found} == {
        ("s.orders", ("id",)),
        ("s.orders", ("customer_id",)),
        ("s.tag", ("order_id",)),
    }


def test_prune_drops_disjoint_ranges_all_null_and_two_values_too_many() -> None:
    structure, profiles, rows = _shop()
    raw, _ = candidates.relationship_candidates(
        structure,
        [
            KeyCandidate(asset="s.customer", columns=("id",)),
            KeyCandidate(asset="s.customer", columns=("email",)),
        ],
        50,
    )
    kept = candidates.prune(raw, profiles, rows, 0.9)
    assert {(c.dependent_asset, c.dependent_columns, c.referenced_columns) for c in kept} == {
        ("s.orders", ("customer_id",), ("id",)),
        # Four values against a three-row Key: below 0.9, but one missing value may hold.
        ("s.orders", ("id",), ("id",)),
        ("s.tag", ("label",), ("email",)),  # ranges overlap; containment decides
    }
    tighter = {**rows, "s.customer": 2}
    assert ("s.orders", ("id",)) not in {
        (c.dependent_asset, c.dependent_columns)
        for c in candidates.prune(raw, profiles, tighter, 0.9)
    }


small = st.lists(st.one_of(st.none(), st.integers(0, 12)), min_size=1, max_size=12)


@given(small, st.lists(st.integers(0, 12), min_size=2, max_size=12, unique=True), st.floats(0.5, 1))
def test_prune_never_drops_a_candidate_that_would_hold(
    dependent: list[int | None], referenced: list[int], threshold: float
) -> None:
    profiles = {
        ("a.dep", "x"): _profile("a.dep", "x", list(dependent)),
        ("a.ref", "id"): _profile("a.ref", "id", list(referenced)),
    }
    candidate = InclusionCandidate(
        dependent_asset="a.dep",
        dependent_columns=("x",),
        referenced_asset="a.ref",
        referenced_columns=("id",),
    )
    values = {v for v in dependent if v is not None}
    containment = Containment(
        candidate=candidate,
        dependent_distinct=len(values),
        missing_distinct=len(values - set(referenced)),
    )
    if containment.holds(threshold):
        assert candidates.prune([candidate], profiles, {"a.ref": len(referenced)}, threshold)


def _contained(
    candidate: InclusionCandidate,
    dependent: Sequence[tuple[Scalar, ...]],
    referenced: Sequence[tuple[Scalar, ...]],
) -> Containment:
    """The exact containment of non-null dependent tuples in non-null referenced tuples."""
    values = {t for t in dependent if None not in t}
    found = {t for t in referenced if None not in t}
    return Containment(
        candidate=candidate, dependent_distinct=len(values), missing_distinct=len(values - found)
    )


def _composite_case(
    dependent: Sequence[tuple[Scalar, Scalar]], referenced: Sequence[tuple[Scalar, Scalar]]
) -> tuple[
    InclusionCandidate, dict[InclusionCandidate, Containment], candidates.Profiles, Containment
]:
    candidate = InclusionCandidate(
        dependent_asset="a.dep",
        dependent_columns=("x", "y"),
        referenced_asset="a.ref",
        referenced_columns=("p", "q"),
    )
    pairs = {
        pair: _contained(pair, [(row[i],) for row in dependent], [(row[i],) for row in referenced])
        for i, pair in enumerate(candidates.column_pairs(candidate))
    }
    profiles = {
        ("a.dep", "x"): _profile("a.dep", "x", [row[0] for row in dependent]),
        ("a.dep", "y"): _profile("a.dep", "y", [row[1] for row in dependent]),
    }
    return candidate, pairs, profiles, _contained(candidate, dependent, referenced)


def test_fails_by_pairs_rejects_a_composite_whose_column_misses_most_values() -> None:
    dependent = [(i, f"c{i}") for i in range(10)]
    referenced = [(i, "other") for i in range(10)]
    candidate, pairs, profiles, exact = _composite_case(dependent, referenced)
    assert not exact.holds(0.9)
    assert candidates.fails_by_pairs(candidate, pairs, profiles, {"a.dep": 10}, 0.9)
    # A null in a dependent column turns the bound off.
    nullable, pairs, profiles, _ = _composite_case([*dependent, (None, "c0")], referenced)
    assert not candidates.fails_by_pairs(nullable, pairs, profiles, {"a.dep": 11}, 0.9)


def test_fails_by_pairs_rejects_a_composite_whose_few_valued_column_is_never_contained() -> None:
    # Two missing values among 1000 tuples: only the contained-values bound rejects it, as
    # TPC-H SF10's `l_shipinstruct` paired with `o_comment` (issue #42).
    dependent = [(i, "AB"[i % 2]) for i in range(1000)]
    referenced = [(i, "other") for i in range(1000)]
    candidate, pairs, profiles, exact = _composite_case(dependent, referenced)
    assert not exact.holds(0.9)
    assert candidates.fails_by_pairs(candidate, pairs, profiles, {"a.dep": 1000}, 0.9)


pair_value = st.one_of(st.none(), st.integers(0, 4))


@given(
    st.lists(st.tuples(pair_value, pair_value), min_size=1, max_size=12),
    st.lists(st.tuples(pair_value, pair_value), min_size=1, max_size=12),
    st.floats(0.5, 1),
    st.booleans(),
)
def test_fails_by_pairs_never_rejects_a_composite_that_would_hold(
    dependent: list[tuple[Scalar, Scalar]],
    referenced: list[tuple[Scalar, Scalar]],
    threshold: float,
    nulls: bool,
) -> None:
    if not nulls:  # else few examples would have a null-free dependent side
        dependent = [(0 if x is None else x, 0 if y is None else y) for x, y in dependent]
    candidate, pairs, profiles, exact = _composite_case(dependent, referenced)
    if exact.holds(threshold):
        rows = {"a.dep": len(dependent)}
        assert not candidates.fails_by_pairs(candidate, pairs, profiles, rows, threshold)
