"""Candidate generation and the pruning that profiles alone can decide (ticket 007, 012).

Inference is blind to declared constraints and considers tables only: views repeat their base
tables' data and would only add spurious candidates. Cheapest rejects come first: type family
at generation, then range overlap and distinct counts, then (in the probe) containment.
"""

import itertools
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence

from pydantic import BaseModel, ConfigDict

from schema_archaeologist.domain.profiles import (
    ColumnProfile,
    Containment,
    InclusionCandidate,
    Scalar,
)
from schema_archaeologist.domain.structure import AssetStructure, SnapshotStructure
from schema_archaeologist.domain.types import TypeFamily, type_family

Profiles = Mapping[tuple[str, str], ColumnProfile]

# Families that can identify rows or reference a Key. Floats, binaries, booleans and anything
# unrecognised (arrays, JSON, geometry) are never Key or Relationship columns.
KEYABLE: frozenset[TypeFamily] = frozenset({"integer", "decimal", "text", "temporal", "uuid"})


class KeyCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    asset: str
    columns: tuple[str, ...]


def tables(structure: SnapshotStructure) -> list[AssetStructure]:
    return [asset for asset in structure.assets if asset.kind == "table"]


def _families(asset: AssetStructure) -> dict[str, TypeFamily]:
    return {column.name: type_family(column.data_type) for column in asset.columns}


def single_column_keys(
    structure: SnapshotStructure, profiles: Profiles, row_counts: Mapping[str, int]
) -> list[KeyCandidate]:
    """Columns the profile alone proves unique: no nulls, one distinct value per row.
    Tables with fewer than two rows prove nothing and get no Keys."""
    keys = []
    for asset in tables(structure):
        rows = row_counts.get(asset.qualified_name, 0)
        if rows < 2:
            continue
        for name, family in _families(asset).items():
            profile = profiles[(asset.qualified_name, name)]
            if family in KEYABLE and profile.null_count == 0 and profile.distinct_count == rows:
                keys.append(KeyCandidate(asset=asset.qualified_name, columns=(name,)))
    return keys


def composite_key_candidates(
    structure: SnapshotStructure,
    profiles: Profiles,
    row_counts: Mapping[str, int],
    known_keys: Sequence[KeyCandidate],
    width: int,
    max_checks: int,
) -> tuple[list[KeyCandidate], int]:
    """Column sets of `width` worth a uniqueness check: non-null keyable columns only, no
    superset of a known Key, and enough distinct combinations to be unique. Tables with a
    single-column Key are searched too: a unique `rowguid` or serial says nothing about
    whether another set of columns is a Key. At most `max_checks` per table, in column
    order; also returns how many column sets that cap left unseen."""
    known = {(key.asset, frozenset(key.columns)) for key in known_keys}
    candidates = []
    capped = 0
    for asset in tables(structure):
        name = asset.qualified_name
        rows = row_counts.get(name, 0)
        if rows < 2:
            continue
        usable = [
            column
            for column, family in _families(asset).items()
            if family in KEYABLE
            and profiles[(name, column)].null_count == 0
            and profiles[(name, column)].distinct_count > 1
        ]
        found = 0
        for seen, combination in enumerate(itertools.combinations(usable, width), start=1):
            if any(
                (name, frozenset(subset)) in known
                for size in range(1, width)
                for subset in itertools.combinations(combination, size)
            ):
                continue
            distinct_product = 1
            for column in combination:
                distinct_product *= profiles[(name, column)].distinct_count
            if distinct_product < rows:
                continue
            candidates.append(KeyCandidate(asset=name, columns=combination))
            found += 1
            if found >= max_checks:
                capped += math.comb(len(usable), width) - seen
                break
    return candidates, capped


def leading_key_candidates(
    structure: SnapshotStructure,
    profiles: Profiles,
    known_keys: Sequence[KeyCandidate],
    max_width: int,
) -> list[KeyCandidate]:
    """Each table's first two, three, ... `max_width` columns, when they hold a known Key
    without being one. A declared composite Key usually leads its table, and is often wider
    than the data needs: `film_category (film_id, category_id)` stays the Key even when every
    film has one category. As supersets of a Key they are unique, so they need no check."""
    known = {(key.asset, frozenset(key.columns)) for key in known_keys}
    candidates = []
    for asset in tables(structure):
        name = asset.qualified_name
        families = _families(asset)
        ordered = sorted(asset.columns, key=lambda column: column.ordinal)
        for width in range(2, max_width + 1):
            prefix = tuple(column.name for column in ordered[:width])
            if len(prefix) < width or (name, frozenset(prefix)) in known:
                break
            if any(
                families[column] not in KEYABLE or profiles[(name, column)].null_count
                for column in prefix
            ):
                break
            if any(asset_ == name and columns < frozenset(prefix) for asset_, columns in known):
                candidates.append(KeyCandidate(asset=name, columns=prefix))
    return candidates


def relationship_candidates(
    structure: SnapshotStructure, keys: Iterable[KeyCandidate], max_pairings: int
) -> tuple[list[InclusionCandidate], int]:
    """Every type-compatible column set that could reference a Key. Single-column Keys pair
    with any table column, including on their own table; composite Keys pair column by
    column with other tables only, at most `max_pairings` per table; also returns how many
    pairings that cap left out."""
    assets = tables(structure)
    families = {asset.qualified_name: _families(asset) for asset in assets}
    candidates = []
    capped = 0
    for key in keys:
        key_families = [families[key.asset][column] for column in key.columns]
        for asset in assets:
            name = asset.qualified_name
            if len(key.columns) > 1 and name == key.asset:
                continue
            options = [
                [column for column, family in families[name].items() if family == wanted]
                for wanted in key_families
            ]
            pairings = (
                combination
                for combination in itertools.product(*options)
                if len(set(combination)) == len(combination)
                and (name, combination) != (key.asset, key.columns)
            )
            limit = None if len(key.columns) == 1 else max_pairings
            if limit is not None:
                # Counted, not listed: a wide table has too many pairings to walk through.
                columns = Counter(families[name].values())
                total = math.prod(
                    math.perm(columns[family], n) for family, n in Counter(key_families).items()
                )
                capped += max(0, total - limit)
            candidates += [
                InclusionCandidate(
                    dependent_asset=name,
                    dependent_columns=combination,
                    referenced_asset=key.asset,
                    referenced_columns=key.columns,
                )
                for combination in itertools.islice(pairings, limit)
            ]
    return candidates, capped


def _comparable(a: Scalar, b: Scalar) -> bool:
    numbers = (int, float)
    if isinstance(a, bool) or isinstance(b, bool):
        return False
    return (isinstance(a, numbers) and isinstance(b, numbers)) or (
        isinstance(a, str) and isinstance(b, str)
    )


def _overlaps(dependent: ColumnProfile, referenced: ColumnProfile) -> bool:
    """False only when the two value ranges are comparable and disjoint."""
    low, high = dependent.min_value, dependent.max_value
    ref_low, ref_high = referenced.min_value, referenced.max_value
    if not (_comparable(low, ref_high) and _comparable(high, ref_low)):
        return True
    return not (high < ref_low or low > ref_high)  # type: ignore[operator]


def prune(
    candidates: Iterable[InclusionCandidate],
    profiles: Profiles,
    row_counts: Mapping[str, int],
    min_containment: float,
) -> list[InclusionCandidate]:
    """Drop candidates that the profiles prove cannot hold (`Containment.holds`):
    an all-null dependent column, disjoint value ranges (containment 0), or more distinct
    dependent values than the referenced Key could hold at that ratio."""
    kept = []
    for candidate in candidates:
        pairs = [
            (
                profiles[(candidate.dependent_asset, dependent)],
                profiles[(candidate.referenced_asset, referenced)],
            )
            for dependent, referenced in zip(
                candidate.dependent_columns, candidate.referenced_columns, strict=True
            )
        ]
        if any(dep.distinct_count == 0 for dep, _ in pairs):
            continue
        if not all(_overlaps(dep, ref) for dep, ref in pairs):
            continue
        # A Key's distinct value count is its row count; tuples have at least as many
        # distinct values as their most distinct column.
        most_distinct = max(dep.distinct_count for dep, _ in pairs)
        referenced_rows = row_counts.get(candidate.referenced_asset, 0)
        # `Containment.holds` also takes a single missing value, whatever the ratio.
        if (
            most_distinct * min_containment > referenced_rows
            and most_distinct - 1 > referenced_rows
        ):
            continue
        kept.append(candidate)
    return kept


def column_pairs(candidate: InclusionCandidate) -> list[InclusionCandidate]:
    """A composite candidate's single-column pairs, in column order."""
    return [
        InclusionCandidate(
            dependent_asset=candidate.dependent_asset,
            dependent_columns=(dependent,),
            referenced_asset=candidate.referenced_asset,
            referenced_columns=(referenced,),
        )
        for dependent, referenced in zip(
            candidate.dependent_columns, candidate.referenced_columns, strict=True
        )
    ]


def fails_by_pairs(
    candidate: InclusionCandidate,
    pairs: Mapping[InclusionCandidate, Containment],
    profiles: Profiles,
    row_counts: Mapping[str, int],
    min_containment: float,
) -> bool:
    """True when the column pairs' exact containments prove that the composite candidate
    cannot hold (`Containment.holds`), so its tuples need not be probed (issue #42).

    A tuple is contained only if each of its values is, so every value a pair misses leaves
    at least one tuple missing, and contained tuples number at most one column's contained
    values times the other columns' distinct counts. Distinct tuples number at most the row
    count and the product of the columns' distinct counts, and at least the largest column's
    distinct count. Sound only when no dependent column has a null: a value may otherwise
    sit only in rows that drop out of the tuples."""
    if len(candidate.dependent_columns) < 2:
        return False
    columns = [profiles[(candidate.dependent_asset, c)] for c in candidate.dependent_columns]
    if any(c.null_count for c in columns):
        return False
    results = [pairs.get(pair) for pair in column_pairs(candidate)]
    if any(r is None or r.error is not None for r in results):
        return False
    probed = [r for r in results if r is not None]
    missing = max(r.missing_distinct for r in probed)
    # The probe's own distinct counts, under the same equality as the composite's join.
    distincts = [r.dependent_distinct for r in probed]
    tuples = min(row_counts.get(candidate.dependent_asset, 0), math.prod(distincts))
    if tuples == 0:
        return False
    contained = min(
        (d - r.missing_distinct) * math.prod(distincts) // d
        for d, r in zip(distincts, probed, strict=True)
    )
    best_ratio = min(1 - missing / tuples, contained / max(distincts))
    return best_ratio < min_containment and (missing > 1 or best_ratio < 0.5)
