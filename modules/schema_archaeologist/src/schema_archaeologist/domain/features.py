"""Named features of candidate Keys and Relationships, each a float the scoring model weighs.

Every value is bounded (mostly [0, 1]) so that coefficients stay comparable and each feature's
contribution to the logit can be shown as Evidence.
"""

import math
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from schema_archaeologist.domain.candidates import KeyCandidate, Profiles
from schema_archaeologist.domain.names import NameIndex, tokens
from schema_archaeologist.domain.profiles import ColumnProfile, Containment
from schema_archaeologist.domain.structure import ColumnStructure, SnapshotStructure
from schema_archaeologist.domain.types import type_family

RELATIONSHIP_FEATURES = (
    "containment",
    "name_similarity",
    "key_coverage",
    "range_fit",
    "length_difference",
    "table_size_ratio",
    "dependent_uniqueness",
    "exact_type_match",
    "dependent_is_key",
    "self_reference",
)
KEY_FEATURES = (
    "width",
    "key_name",
    "first_position",
    "integer_type",
    "short_values",
    "references",
)
_KEY_WORDS = {"id", "key", "code", "no", "num", "pk"}


def _bounded(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return min(max(value, low), high)


@dataclass(frozen=True)
class FeatureContext:
    """What features are computed from: one snapshot's structure and one run's profiles."""

    structure: SnapshotStructure
    profiles: Profiles
    row_counts: Mapping[str, int]
    keys: frozenset[tuple[str, tuple[str, ...]]]
    names: NameIndex
    columns: Mapping[tuple[str, str], ColumnStructure]

    @classmethod
    def build(
        cls,
        structure: SnapshotStructure,
        profiles: Profiles,
        row_counts: Mapping[str, int],
        keys: Iterable[KeyCandidate],
    ) -> "FeatureContext":
        names = [a.qualified_name.partition(".")[2] for a in structure.assets]
        names += [c.name for a in structure.assets for c in a.columns]
        return cls(
            structure=structure,
            profiles=profiles,
            row_counts=row_counts,
            keys=frozenset((k.asset, k.columns) for k in keys),
            names=NameIndex(names),
            columns={(a.qualified_name, c.name): c for a in structure.assets for c in a.columns},
        )

    def column(self, asset: str, name: str) -> ColumnStructure:
        return self.columns[(asset, name)]


def _name_similarity(context: FeatureContext, containment: Containment) -> float:
    """The better of: dependent column against referenced column, and dependent column
    against the referenced table's name followed by the referenced column."""
    candidate = containment.candidate
    table = candidate.referenced_asset.partition(".")[2]
    scores = []
    for dependent, referenced in zip(
        candidate.dependent_columns, candidate.referenced_columns, strict=True
    ):
        scores.append(
            max(
                context.names.similarity(dependent, referenced),
                context.names.similarity(dependent, f"{table}_{referenced}"),
            )
        )
    return sum(scores) / len(scores)


def _range_fit(dependent: ColumnProfile, referenced: ColumnProfile) -> float:
    """1 when the dependent range lies inside the referenced one, 0 when it does not,
    0.5 when the ranges cannot be compared."""
    values = (dependent.min_value, dependent.max_value, referenced.min_value, referenced.max_value)
    if any(v is None or isinstance(v, bool) for v in values):
        return 0.5
    if not (
        all(isinstance(v, int | float) for v in values) or all(isinstance(v, str) for v in values)
    ):
        return 0.5
    low, high, ref_low, ref_high = values
    return 1.0 if ref_low <= low and high <= ref_high else 0.0  # type: ignore[operator]


def _length_difference(dependent: ColumnProfile, referenced: ColumnProfile) -> float:
    if dependent.mean_length is None or referenced.mean_length is None:
        return 1.0
    longest = max(dependent.mean_length, referenced.mean_length, 1.0)
    return _bounded(abs(dependent.mean_length - referenced.mean_length) / longest)


def relationship_features(context: FeatureContext, containment: Containment) -> dict[str, float]:
    candidate = containment.candidate
    pairs = [
        (
            context.profiles[(candidate.dependent_asset, d)],
            context.profiles[(candidate.referenced_asset, r)],
            context.column(candidate.dependent_asset, d),
            context.column(candidate.referenced_asset, r),
        )
        for d, r in zip(candidate.dependent_columns, candidate.referenced_columns, strict=True)
    ]
    dependent_rows = max(context.row_counts.get(candidate.dependent_asset, 0), 1)
    referenced_rows = max(context.row_counts.get(candidate.referenced_asset, 0), 1)
    return {
        "containment": containment.ratio or 0.0,
        "name_similarity": _name_similarity(context, containment),
        "key_coverage": _bounded(containment.dependent_distinct / referenced_rows),
        "range_fit": min(_range_fit(dep, ref) for dep, ref, _, _ in pairs),
        "length_difference": max(_length_difference(dep, ref) for dep, ref, _, _ in pairs),
        # log10 of the size ratio, clipped to [-1, 1]: a dependent table is usually larger.
        "table_size_ratio": _bounded(math.log10(dependent_rows / referenced_rows) / 3, -1.0),
        "dependent_uniqueness": _bounded(
            max(dep.distinct_count for dep, _, _, _ in pairs) / dependent_rows
        ),
        "exact_type_match": float(all(dc.data_type == rc.data_type for _, _, dc, rc in pairs)),
        "dependent_is_key": float(
            (candidate.dependent_asset, candidate.dependent_columns) in context.keys
        ),
        "self_reference": float(candidate.dependent_asset == candidate.referenced_asset),
    }


def key_features(
    context: FeatureContext, key: KeyCandidate, references: Counter[tuple[str, tuple[str, ...]]]
) -> dict[str, float]:
    """`references` counts the contained Relationship candidates that point at each Key."""
    table = key.asset.partition(".")[2]
    table_tokens = set(tokens(table))
    columns = [context.column(key.asset, name) for name in key.columns]
    profiles = [context.profiles[(key.asset, name)] for name in key.columns]

    def named_like_key(name: str) -> float:
        words = set(tokens(name))
        if words & _KEY_WORDS and (len(words) == 1 or words & table_tokens):
            return 1.0
        return 0.5 if words & _KEY_WORDS else 0.0

    return {
        "width": float(len(key.columns)),
        "key_name": sum(named_like_key(c.name) for c in columns) / len(columns),
        "first_position": float(min(c.ordinal for c in columns) == 0),
        "integer_type": float(all(type_family(c.data_type) == "integer" for c in columns)),
        "short_values": float(all((p.max_length or 0) <= 20 for p in profiles)),
        "references": _bounded(math.log1p(references[(key.asset, key.columns)]) / 3),
    }
