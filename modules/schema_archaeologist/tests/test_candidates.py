import pytest
from hypothesis import given
from hypothesis import strategies as st

from schema_archaeologist.domain import candidates
from schema_archaeologist.domain.candidates import KeyCandidate
from schema_archaeologist.domain.profiles import ColumnProfile, InclusionCandidate, Scalar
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
    data: dict[str, dict[str, tuple[str, list[Scalar]]]] = {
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


def test_composite_candidates_only_on_tables_without_a_single_key() -> None:
    structure, profiles, rows = _shop()
    singles = candidates.single_column_keys(structure, profiles, rows)
    pairs = candidates.composite_key_candidates(structure, profiles, rows, singles, 2)
    assert [(k.asset, k.columns) for k in pairs] == [("s.tag", ("order_id", "label"))]
    known = [*singles, *pairs]
    assert candidates.composite_key_candidates(structure, profiles, rows, known, 3) == []


def test_relationship_candidates_are_type_compatible_and_skip_the_key_itself() -> None:
    structure, _, _ = _shop()
    found = candidates.relationship_candidates(
        structure, [KeyCandidate(asset="s.customer", columns=("id",))]
    )
    assert {(c.dependent_asset, c.dependent_columns) for c in found} == {
        ("s.orders", ("id",)),
        ("s.orders", ("customer_id",)),
        ("s.tag", ("order_id",)),
    }


def test_prune_drops_disjoint_ranges_all_null_and_too_many_distinct_values() -> None:
    structure, profiles, rows = _shop()
    raw = candidates.relationship_candidates(
        structure,
        [
            KeyCandidate(asset="s.customer", columns=("id",)),
            KeyCandidate(asset="s.customer", columns=("email",)),
        ],
    )
    kept = candidates.prune(raw, profiles, rows, 0.9)
    assert {(c.dependent_asset, c.dependent_columns, c.referenced_columns) for c in kept} == {
        ("s.orders", ("customer_id",), ("id",)),
        ("s.tag", ("label",), ("email",)),  # ranges overlap; containment decides
    }


small = st.lists(st.one_of(st.none(), st.integers(0, 12)), min_size=1, max_size=12)


@given(small, st.lists(st.integers(0, 12), min_size=2, max_size=12, unique=True), st.floats(0.5, 1))
def test_prune_never_drops_a_candidate_that_meets_the_threshold(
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
    if values and len(values & set(referenced)) / len(values) >= threshold:
        assert candidates.prune([candidate], profiles, {"a.ref": len(referenced)}, threshold)
