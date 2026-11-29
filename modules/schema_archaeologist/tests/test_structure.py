import random as stdlib_random

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from schema_archaeologist.domain.diff import diff_structures
from schema_archaeologist.domain.structure import (
    AssetStructure,
    ColumnStructure,
    DeclaredKey,
    DeclaredRelationship,
    SnapshotStructure,
)

names = st.sampled_from(["id", "name", "film_id", "actor_id", "amount", "created_at"])
types = st.sampled_from(["INTEGER", "TEXT", "BIGINT", "NUMERIC(5, 2)"])


@st.composite
def assets(draw: st.DrawFn) -> AssetStructure:
    column_names = draw(st.lists(names, min_size=1, max_size=4, unique=True))
    return AssetStructure(
        qualified_name=draw(st.sampled_from(["public.film", "public.actor", "main.t", "s.v"])),
        kind=draw(st.sampled_from(["table", "view"])),
        columns=tuple(
            ColumnStructure(name=n, ordinal=i, data_type=draw(types), nullable=draw(st.booleans()))
            for i, n in enumerate(column_names)
        ),
    )


@st.composite
def structures(draw: st.DrawFn) -> SnapshotStructure:
    drawn = draw(st.lists(assets(), max_size=4, unique_by=lambda a: a.qualified_name))
    keys = [
        DeclaredKey(asset=a.qualified_name, columns=(a.columns[0].name,), kind="primary")
        for a in drawn
        if draw(st.booleans())
    ]
    relationships = [
        DeclaredRelationship(
            from_asset=a.qualified_name,
            from_columns=(a.columns[-1].name,),
            to_asset=b.qualified_name,
            to_columns=(b.columns[0].name,),
        )
        for a in drawn
        for b in drawn
        if draw(st.booleans())
    ]
    return SnapshotStructure(
        assets=tuple(drawn), keys=tuple(keys), relationships=tuple(relationships)
    )


@given(structures(), st.randoms())
def test_hash_ignores_read_order(
    structure: SnapshotStructure, random: stdlib_random.Random
) -> None:
    def shuffled[T](items: tuple[T, ...]) -> tuple[T, ...]:
        return tuple(random.sample(items, len(items)))

    again = SnapshotStructure(
        assets=shuffled(structure.assets),
        keys=shuffled(structure.keys + structure.keys),  # duplicates collapse
        relationships=shuffled(structure.relationships),
    )
    assert again == structure
    assert again.content_hash() == structure.content_hash()


@given(structures())
def test_structure_round_trips_through_json(structure: SnapshotStructure) -> None:
    restored = SnapshotStructure.model_validate(structure.model_dump(mode="json"))
    assert restored.content_hash() == structure.content_hash()


@given(structures())
def test_diff_with_itself_is_empty(structure: SnapshotStructure) -> None:
    assert diff_structures(structure, structure) == ()


@given(structures(), structures())
def test_diff_is_symmetric(old: SnapshotStructure, new: SnapshotStructure) -> None:
    forward, backward = diff_structures(old, new), diff_structures(new, old)
    assert len(forward) == len(backward)
    assert sum(line[0] == "+" for line in forward) == sum(line[0] == "-" for line in backward)
    if old.content_hash() == new.content_hash():
        assert forward == ()


def _asset(name: str, *columns: tuple[str, str, bool], kind: str = "table") -> AssetStructure:
    return AssetStructure.model_validate(
        {
            "qualified_name": name,
            "kind": kind,
            "columns": [
                {"name": n, "ordinal": i, "data_type": t, "nullable": null}
                for i, (n, t, null) in enumerate(columns)
            ],
        }
    )


def test_diff_reports_each_kind_of_change() -> None:
    old = SnapshotStructure(
        assets=(
            _asset("public.film", ("film_id", "INTEGER", False), ("title", "TEXT", True)),
            _asset("public.old_name", ("id", "INTEGER", False)),
        ),
        keys=(DeclaredKey(asset="public.film", columns=("film_id",), kind="primary"),),
    )
    new = SnapshotStructure(
        assets=(
            _asset(
                "public.film",
                ("film_id", "BIGINT", False),
                ("title", "TEXT", False),
                ("rating", "TEXT", True),
            ),
            _asset("public.new_name", ("id", "INTEGER", False), kind="view"),
        ),
        relationships=(
            DeclaredRelationship(
                from_asset="public.new_name",
                from_columns=("id",),
                to_asset="public.film",
                to_columns=("film_id",),
            ),
        ),
    )

    assert diff_structures(old, new) == (
        "~ column public.film.film_id: type INTEGER -> BIGINT",
        "+ column public.film.rating TEXT NULL",
        "~ column public.film.title: NULL -> NOT NULL",
        "+ asset public.new_name (view)",
        "- asset public.old_name",
        "- key primary public.film (film_id)",
        "+ relationship public.new_name (id) -> public.film (film_id)",
    )


def test_duplicate_asset_names_are_rejected() -> None:
    asset = _asset("public.film", ("film_id", "INTEGER", False))
    with pytest.raises(ValidationError, match="unique"):
        SnapshotStructure(assets=(asset, asset))
