"""Named features of candidate Keys and Relationships, each a float the scoring model weighs.

Every value is bounded (mostly [0, 1]) so that coefficients stay comparable and each feature's
contribution to the logit can be shown as Evidence.
"""

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from schema_archaeologist.domain.candidates import KeyCandidate, Profiles
from schema_archaeologist.domain.names import NameIndex, table_prefix, tokens
from schema_archaeologist.domain.profiles import ColumnProfile, Containment, InclusionCandidate
from schema_archaeologist.domain.structure import ColumnStructure, SnapshotStructure
from schema_archaeologist.domain.types import type_family

RELATIONSHIP_FEATURES = (
    "containment",
    "name_similarity",
    "names_referenced_table",
    "key_coverage",
    "range_fit",
    "length_difference",
    "table_size_ratio",
    "dependent_uniqueness",
    "exact_type_match",
    "dependent_is_key",
    "self_reference",
    "most_specific",
    "subtype_chain",
    "peer_parent",
)
KEY_FEATURES = (
    "width",
    "key_name",
    "first_position",
    "leading",
    "redundant",
    "integer_type",
    "short_values",
    "references",
    "association",
    "inside_association",
    "temporal",
)
_KEY_WORDS = {"id", "key", "code", "no", "num", "pk"}
# A column whose best contained candidate to another table is named at least this alike
# looks like a reference.
_REFERENCE = 0.5


def _ordinal(column: ColumnStructure) -> int:
    return column.ordinal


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
    prefixes: Mapping[str, str]
    # The contained candidates, by dependent column set: the Keys each one could reference.
    rivals: Mapping[tuple[str, tuple[str, ...]], tuple[Containment, ...]]
    _similarities: dict[InclusionCandidate, float] = field(default_factory=dict, compare=False)
    _associations: dict[str, frozenset[str]] = field(default_factory=dict, compare=False)
    _named: dict[tuple[str, tuple[str, ...]], set[str]] = field(default_factory=dict, compare=False)

    @classmethod
    def build(
        cls,
        structure: SnapshotStructure,
        profiles: Profiles,
        row_counts: Mapping[str, int],
        keys: Iterable[KeyCandidate],
        containments: Iterable[Containment] = (),
    ) -> "FeatureContext":
        rivals: defaultdict[tuple[str, tuple[str, ...]], list[Containment]]
        rivals = defaultdict(list)
        for containment in containments:
            c = containment.candidate
            rivals[(c.dependent_asset, c.dependent_columns)].append(containment)
        prefixes = {
            a.qualified_name: table_prefix([c.name for c in a.columns]) for a in structure.assets
        }
        tables = [a.qualified_name.partition(".")[2] for a in structure.assets]
        names = list(tables)
        names += [
            c.name.removeprefix(prefixes[a.qualified_name])
            for a in structure.assets
            for c in a.columns
        ]
        return cls(
            structure=structure,
            profiles=profiles,
            row_counts=row_counts,
            keys=frozenset((k.asset, k.columns) for k in keys),
            names=NameIndex(names, entities=tables),
            columns={(a.qualified_name, c.name): c for a in structure.assets for c in a.columns},
            prefixes=prefixes,
            rivals={dependent: tuple(options) for dependent, options in rivals.items()},
        )

    def column(self, asset: str, name: str) -> ColumnStructure:
        return self.columns[(asset, name)]

    def spellings(self, asset: str, name: str) -> set[str]:
        """A column's name as written and without its table's prefix (`table_prefix`)."""
        return {name, name.removeprefix(self.prefixes.get(asset, ""))}

    def name_similarity(self, candidate: InclusionCandidate) -> float:
        """The better of: dependent column against referenced column, and dependent column
        against the referenced table's name followed by the referenced column, each with and
        without the tables' column prefixes; averaged over the column pairs."""
        if candidate not in self._similarities:
            table = candidate.referenced_asset.partition(".")[2]
            scores = []
            for dependent, referenced in zip(
                candidate.dependent_columns, candidate.referenced_columns, strict=True
            ):
                targets = self.spellings(candidate.referenced_asset, referenced)
                scores.append(
                    max(
                        self.names.similarity(left, right)
                        for left in self.spellings(candidate.dependent_asset, dependent)
                        for right in targets | {f"{table}_{t}" for t in targets}
                    )
                )
            self._similarities[candidate] = sum(scores) / len(scores)
        return self._similarities[candidate]

    def refers_out(self, asset: str, column: str) -> float:
        """The name similarity of the best contained candidate from this one column to a Key
        of another table: how much the column looks like a reference. 0 for a column named
        after its own table (`InvoiceId` in `Invoice`): that is the table's own identity."""
        own = self.names.tokens(asset.partition(".")[2])
        if any(
            [t for t in self.names.tokens(spelling) if t not in _KEY_WORDS] == own
            for spelling in self.spellings(asset, column)
        ):
            return 0.0
        return max(
            (
                self.name_similarity(other.candidate)
                for other in self.rivals.get((asset, (column,)), ())
                if other.candidate.referenced_asset != asset
            ),
            default=0.0,
        )

    def association(self, asset: str) -> frozenset[str]:
        """The table's leading columns, while each has no nulls and looks like a reference
        (`refers_out` of at least one half), when there are two or more of them: the Key of an
        association table such as `film_category (film_id, category_id)`. Empty otherwise."""
        if asset not in self._associations:
            run = []
            ordered = sorted((c for (a, _), c in self.columns.items() if a == asset), key=_ordinal)
            for column in ordered:
                profile = self.profiles[(asset, column.name)]
                if profile.null_count or self.refers_out(asset, column.name) < _REFERENCE:
                    break
                run.append(column.name)
            self._associations[asset] = frozenset(run) if len(run) >= 2 else frozenset()
        return self._associations[asset]


def _most_specific(context: FeatureContext, containment: Containment) -> float:
    """1 unless another candidate for the same dependent columns references a smaller table
    that holds at least as many of their values, under a name at least as similar.

    In a subtype hierarchy keyed the same all the way down (`employee` inside `person` inside
    `businessentity`, each keyed by `businessentityid`), a column references the most specific
    table that holds its values. When the dependent columns are a Key themselves, a table
    holding no more values than they have is a one-to-one peer, not a more specific parent."""
    candidate = containment.candidate
    dependent = (candidate.dependent_asset, candidate.dependent_columns)
    rows = context.row_counts.get(candidate.referenced_asset, 0)
    similarity = context.name_similarity(candidate)
    floor = containment.dependent_distinct if dependent in context.keys else 0
    for other in context.rivals.get(dependent, ()):
        other_rows = context.row_counts.get(other.candidate.referenced_asset, 0)
        if (
            floor < other_rows < rows
            and (other.ratio or 0.0) >= (containment.ratio or 0.0)
            and context.name_similarity(other.candidate) >= similarity
        ):
            return 0.0
    return 1.0


def _subtype_chain(context: FeatureContext, containment: Containment) -> float:
    """1 when the referenced columns are themselves a contained reference, under the same
    names, to a Key of a third table: the referenced table is a subtype (`employee` keyed by
    the `businessentityid` it inherits from `person`)."""
    c = containment.candidate
    return float(
        any(
            o.candidate.referenced_asset not in (c.referenced_asset, c.dependent_asset)
            and o.candidate.referenced_columns == c.referenced_columns
            for o in context.rivals.get((c.referenced_asset, c.referenced_columns), ())
        )
    )


def _peer_parent(context: FeatureContext, containment: Containment) -> float:
    """1 when the referenced table holds exactly the dependent Key's values (a one-to-one
    peer) and a column of some third table that spells the referenced table's name is a
    contained reference to the same Key: of peers, the one others name is the parent
    (`personid` names `person`, nothing names `password`)."""
    c = containment.candidate
    dependent = (c.dependent_asset, c.dependent_columns)
    rows = context.row_counts.get(c.referenced_asset, 0)
    if dependent not in context.keys or rows != containment.dependent_distinct:
        return 0.0
    if not context._named:
        for options in context.rivals.values():
            for o in options:
                x = o.candidate
                spellings = [
                    s
                    for column in x.dependent_columns
                    for s in context.spellings(x.dependent_asset, column)
                ]
                table = x.referenced_asset.partition(".")[2]
                if context.names.coverage(spellings, table, ignore=_KEY_WORDS) >= 1.0:
                    named = (x.referenced_asset, x.referenced_columns)
                    context._named.setdefault(named, set()).add(x.dependent_asset)
    namers = context._named.get((c.referenced_asset, c.referenced_columns), set())
    return float(bool(namers - {c.dependent_asset, c.referenced_asset}))


def _names_referenced_table(context: FeatureContext, containment: Containment) -> float:
    """How much of the referenced table's name the dependent columns spell out, key words
    aside: `vendorid` names `vendor`, `o_custkey` names `customer`, `employeeid` does not
    name `person`."""
    candidate = containment.candidate
    spellings = [
        spelling
        for column in candidate.dependent_columns
        for spelling in context.spellings(candidate.dependent_asset, column)
    ]
    table = candidate.referenced_asset.partition(".")[2]
    return context.names.coverage(spellings, table, ignore=_KEY_WORDS)


def _range_fit(dependent: ColumnProfile, referenced: ColumnProfile) -> float:
    """1 when the dependent range lies inside the referenced one, 0.5 when the ranges cannot
    be compared. Otherwise, for numbers, the share of the dependent range that lies inside, so
    that a few stray values past the end (orphans of rows not loaded yet, say) cost little; for
    text, 0."""
    values = (dependent.min_value, dependent.max_value, referenced.min_value, referenced.max_value)
    if any(v is None or isinstance(v, bool) for v in values):
        return 0.5
    numbers = all(isinstance(v, int | float) for v in values)
    if not (numbers or all(isinstance(v, str) for v in values)):
        return 0.5
    low, high, ref_low, ref_high = values
    if ref_low <= low and high <= ref_high:  # type: ignore[operator]
        return 1.0
    if not numbers or high == low:
        return 0.0
    inside = min(high, ref_high) - max(low, ref_low)  # type: ignore[type-var, operator]
    return _bounded(inside / (high - low))  # type: ignore[operator]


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
    specific = _most_specific(context, containment)
    dependent_rows = max(context.row_counts.get(candidate.dependent_asset, 0), 1)
    referenced_rows = max(context.row_counts.get(candidate.referenced_asset, 0), 1)
    return {
        "containment": containment.ratio or 0.0,
        "name_similarity": context.name_similarity(candidate),
        # A name inherited down a hierarchy names its root: credit it to the most specific table.
        "names_referenced_table": _names_referenced_table(context, containment) * specific,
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
        "most_specific": specific,
        "subtype_chain": _subtype_chain(context, containment),
        "peer_parent": _peer_parent(context, containment),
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

    subsets = {columns for asset, columns in context.keys if asset == key.asset}
    association = context.association(key.asset)
    families = {type_family(c.data_type) for c in columns}
    return {
        "width": float(len(key.columns)),
        "key_name": sum(named_like_key(c.name) for c in columns) / len(columns),
        "first_position": float(min(c.ordinal for c in columns) == 0),
        "leading": float({c.ordinal for c in columns} == set(range(len(columns)))),
        # Wider than the data needs, and not explained as an association table's Key.
        "redundant": float(
            any(set(s) < set(key.columns) for s in subsets)
            and association != frozenset(key.columns)
        ),
        "integer_type": sum(type_family(c.data_type) == "integer" for c in columns) / len(columns),
        "short_values": float(all((p.max_length or 0) <= 20 for p in profiles)),
        "references": _bounded(math.log1p(references[(key.asset, key.columns)]) / 3),
        "association": float(association == frozenset(key.columns)),
        "inside_association": float(frozenset(key.columns) < association),
        # An entity and a date: the Key of a history table such as `(productid, startdate)`.
        "temporal": float("temporal" in families and len(families) > 1),
    }
