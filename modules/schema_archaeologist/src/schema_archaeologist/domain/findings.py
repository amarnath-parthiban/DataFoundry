"""Finding derivation (ticket 007): what deserves a human's attention after selection.

- Orphaned values under a selected inferred Relationship (containment below 1).
- A declared Key or Relationship the data violates.
- A table with no Key, declared or inferred.
- A dead column (issue #39): always null, or one value in every row.
- A suspicious declared link (issue #39): a declared Relationship with low containment, a type
  mismatch, or a parent side that holds duplicates.
- A duplicated attribute (issue #39): a child column that always equals a parent column through
  a selected Relationship.
- A history with overlaps or gaps (issue #39): a `(entity, start, end)` table.
- Denormalized columns (issue #39): columns that an approximate functional dependency fixes.

An inferred Relationship that matches a declared one gets no orphan Finding of its own: the
declared violation already reports those orphans. Evidence of the issue #39 kinds holds counts
only, never a source value.
"""

import re
from collections.abc import Callable, Sequence
from uuid import UUID, uuid4

from schema_archaeologist.domain.candidates import tables
from schema_archaeologist.domain.claims import Evidence, Finding, InferredRelationship
from schema_archaeologist.domain.profiles import (
    AssetProfile,
    Containment,
    DataChecks,
    InclusionCandidate,
    KeyCheck,
)
from schema_archaeologist.domain.selection import Selection
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.domain.types import type_family

MIN_ROWS = 20  # fewer rows say too little for a duplicate, a history or a dependency
LOW_CONTAINMENT = 0.5  # a declared link below this holds for fewer than half its values
MAX_AGREEMENT_PAIRS = 50  # column pairs checked per Relationship
MAX_DEPENDENCY_CHECKS = (
    400  # shortcut: a cap per run, not a search; each check samples large tables
)
MAX_DEPENDENCY_ERROR = 0.01  # share of rows outside each group's most common dependent value

_START_WORDS = frozenset({"start", "begin", "from", "effective", "since"})
_END_WORDS = frozenset({"end", "to", "thru", "through", "until", "expiry", "expiration"})
_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


def _key_columns(selection: Selection, structure: SnapshotStructure) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for asset, columns in [(k.asset, k.columns) for k in selection.keys] + [
        (k.asset, k.columns) for k in structure.keys
    ]:
        found.setdefault(asset, set()).update(columns)
    return found


def _families(structure: SnapshotStructure) -> dict[tuple[str, str], str]:
    return {
        (a.qualified_name, c.name): type_family(c.data_type)
        for a in tables(structure)
        for c in a.columns
    }


def agreement_pairs(
    selection: Selection, structure: SnapshotStructure, asset_profiles: Sequence[AssetProfile]
) -> list[tuple[InferredRelationship, list[tuple[str, str]]]]:
    """Per selected Relationship, the (child column, parent column) pairs of one type family
    worth comparing: outside every Key and Relationship column, and holding two values. The
    caller checks the first `MAX_AGREEMENT_PAIRS`."""
    families = _families(structure)
    keys = _key_columns(selection, structure)
    linked: dict[str, set[str]] = {}
    for r in selection.relationships:
        linked.setdefault(r.dependent_asset, set()).update(r.dependent_columns)
        linked.setdefault(r.referenced_asset, set()).update(r.referenced_columns)
    varied = {
        (a.asset, c.column) for a in asset_profiles for c in a.columns if c.distinct_count > 1
    }

    def usable(asset: str, column: str) -> bool:
        return (
            (asset, column) in varied
            and column not in keys.get(asset, set())
            and column not in linked.get(asset, set())
            and families.get((asset, column), "other") not in {"other", "binary", "float"}
        )

    found = []
    for r in selection.relationships:
        if r.dependent_asset == r.referenced_asset or r.dependent_asset not in {
            a for a, _ in families
        }:
            continue
        pairs = [
            (child, parent)
            for (child_asset, child), family in sorted(families.items())
            if child_asset == r.dependent_asset and usable(child_asset, child)
            for (parent_asset, parent), parent_family in sorted(families.items())
            if parent_asset == r.referenced_asset
            and parent_family == family
            and usable(parent_asset, parent)
        ]
        if pairs:
            found.append((r, pairs))
    return found


def _split(name: str) -> tuple[str | None, tuple[str, ...], tuple[str, ...]]:
    """The start or end word of a column name, if any, and the rest of its words."""
    words = tuple(w.lower() for w in _WORDS.findall(name))
    for i, word in enumerate(words):
        if word in _START_WORDS:
            return "start", words[:i] + words[i + 1 :], words
        if word in _END_WORDS:
            return "end", words[:i] + words[i + 1 :], words
    return None, (), words


def history_candidates(
    structure: SnapshotStructure, asset_profiles: Sequence[AssetProfile]
) -> list[tuple[str, str, str, str]]:
    """`(asset, entity, start, end)`: a table with a start and an end date column whose names
    differ only by that word, and an entity column that repeats."""
    profiles = {a.asset: a for a in asset_profiles}
    found = []
    for asset in tables(structure):
        profile = profiles.get(asset.qualified_name)
        if profile is None or profile.row_count < MIN_ROWS:
            continue
        temporal = [c.name for c in asset.columns if type_family(c.data_type) == "temporal"]
        starts = {_split(n)[1]: n for n in temporal if _split(n)[0] == "start"}
        distinct = {c.column: c.distinct_count for c in profile.columns}
        for end in (n for n in temporal if _split(n)[0] == "end"):
            start = starts.get(_split(end)[1])
            entity = next(
                (
                    c.name
                    for c in asset.columns
                    if c.name not in (start, end)
                    and type_family(c.data_type) in {"integer", "text"}
                    and 2 <= distinct.get(c.name, 0) < profile.row_count
                ),
                None,
            )
            if start and entity:
                found.append((asset.qualified_name, entity, start, end))
    return found


def dependency_candidates(
    selection: Selection, structure: SnapshotStructure, asset_profiles: Sequence[AssetProfile]
) -> list[tuple[str, str, str]]:
    """`(asset, determinant, dependent)`: non-key column pairs where the dependent has fewer
    distinct values than a determinant that repeats, in a stable order. The caller checks the
    first `MAX_DEPENDENCY_CHECKS`."""
    keys = _key_columns(selection, structure)
    found = []
    for profile in sorted(asset_profiles, key=lambda p: p.asset):
        if profile.row_count < MIN_ROWS:
            continue
        columns = [
            c
            for c in profile.columns
            if c.column not in keys.get(profile.asset, set()) and c.distinct_count > 1
        ]
        for d in columns:
            if not 3 <= d.distinct_count <= profile.row_count // 2:
                continue
            found += [
                (profile.asset, d.column, b.column)
                for b in columns
                if b.distinct_count < d.distinct_count
            ]
    return found


def suspicious_links(
    structure: SnapshotStructure,
    declared_containments: Sequence[Containment],
    checks: DataChecks,
    new_id: Callable[[], UUID] = uuid4,
) -> list[Finding]:
    """Declared Relationships that look wrong though they may hold: barely contained, between
    columns of different type families, or onto columns that repeat."""
    families = _families(structure)
    parents = {(k.asset, k.columns): k for k in checks.parent_key_checks}
    contained = {c.candidate: c for c in declared_containments}
    findings = []
    for r in structure.relationships:
        candidate = InclusionCandidate(
            dependent_asset=r.from_asset,
            dependent_columns=r.from_columns,
            referenced_asset=r.to_asset,
            referenced_columns=r.to_columns,
        )
        reasons = []
        result = contained.get(candidate)
        ratio = result.ratio if result else None
        if result and ratio is not None and ratio < LOW_CONTAINMENT:
            reasons.append(f"only {ratio:.0%} of its distinct values have a match")
        mismatched = any(
            families.get((r.from_asset, d)) != families.get((r.to_asset, p))
            for d, p in zip(r.from_columns, r.to_columns, strict=True)
        )
        if mismatched:
            reasons.append("its columns are of different type families")
        parent = parents.get((r.to_asset, r.to_columns))
        repeated = parent.row_count - parent.rows_with_null - parent.distinct_count if parent else 0
        if repeated > 0:
            reasons.append(f"{repeated} rows of its parent side repeat a value")
        if not reasons:
            continue
        findings.append(
            Finding(
                id=new_id(),
                finding="suspicious_declared_link",
                asset=r.from_asset,
                columns=r.from_columns,
                referenced_asset=r.to_asset,
                referenced_columns=r.to_columns,
                confidence=1.0,
                matches_declared=True,
                evidence=Evidence(
                    observations={
                        "dependent_distinct": result.dependent_distinct if result else 0,
                        "missing_distinct": result.missing_distinct if result else 0,
                        "low_containment": float(ratio is not None and ratio < LOW_CONTAINMENT),
                        "type_mismatch": float(mismatched),
                        "parent_repeated_rows": repeated,
                    }
                ),
                message=f"The declared Relationship {r.describe()} looks wrong: "
                + "; ".join(reasons)
                + ".",
            )
        )
    return findings


def duplicated_attributes(checks: DataChecks, new_id: Callable[[], UUID] = uuid4) -> list[Finding]:
    """Child columns equal to a parent column on every joined row of a selected Relationship."""
    findings = []
    for a in checks.agreements:
        if a.joined_rows < MIN_ROWS or a.equal_rows != a.joined_rows:
            continue
        findings.append(
            Finding(
                id=new_id(),
                finding="duplicated_attribute",
                asset=a.dependent_asset,
                columns=(a.dependent_column,),
                referenced_asset=a.referenced_asset,
                referenced_columns=(a.referenced_column,),
                confidence=1.0,
                evidence=Evidence(
                    observations={"joined_rows": a.joined_rows, "equal_rows": a.equal_rows}
                ),
                message=(
                    f"{a.dependent_asset} ({a.dependent_column}) equals {a.referenced_asset} "
                    f"({a.referenced_column}) on all {a.joined_rows} joined rows."
                ),
            )
        )
    return findings


def history_irregularities(checks: DataChecks, new_id: Callable[[], UUID] = uuid4) -> list[Finding]:
    return [
        Finding(
            id=new_id(),
            finding="history_gap_or_overlap",
            asset=h.asset,
            columns=(h.entity, h.start, h.end),
            confidence=1.0,
            evidence=Evidence(
                observations={
                    "interval_count": h.interval_count,
                    "entity_count": h.entity_count,
                    "overlap_count": h.overlap_count,
                    "gap_count": h.gap_count,
                }
            ),
            message=(
                f"{h.asset} history per {h.entity} ({h.start} to {h.end}) has "
                f"{h.overlap_count} overlapping and {h.gap_count} gapped intervals out of "
                f"{h.interval_count}."
            ),
        )
        for h in checks.histories
        if h.overlap_count or h.gap_count
    ]


def denormalized_columns(checks: DataChecks, new_id: Callable[[], UUID] = uuid4) -> list[Finding]:
    """One Finding per determinant column: it and the columns it fixes, within the error."""
    groups: dict[tuple[str, str], list[tuple[str, int, int, int]]] = {}
    for d in checks.dependencies:
        if d.row_count == 0:  # the check failed, or no row it read has a determinant
            continue
        # A determinant that barely repeats in the rows checked (a sample of a large table can
        # make a repeating column nearly unique) fixes anything, so it says nothing.
        if d.determinant_distinct > d.row_count // 2:
            continue
        if d.violating_rows <= MAX_DEPENDENCY_ERROR * d.row_count:
            groups.setdefault((d.asset, d.determinant), []).append(
                (d.dependent, d.row_count, d.determinant_distinct, d.violating_rows)
            )
    findings = []
    for (asset, determinant), found in sorted(groups.items()):
        dependents = tuple(sorted(f[0] for f in found))
        findings.append(
            Finding(
                id=new_id(),
                finding="denormalized_columns",
                asset=asset,
                columns=(determinant, *dependents),
                confidence=1.0 - max(f[3] for f in found) / found[0][1],
                evidence=Evidence(
                    observations={
                        "row_count": found[0][1],
                        "determinant_distinct": found[0][2],
                        "dependent_count": len(found),
                        "violating_rows": max(f[3] for f in found),
                    }
                ),
                message=(
                    f"{asset} ({determinant}) fixes {len(found)} other columns "
                    f"({', '.join(dependents)}) in all but {max(f[3] for f in found)} of "
                    f"{found[0][1]} rows: they may belong in a table of their own."
                ),
            )
        )
    return findings


def dead_columns(
    asset_profiles: Sequence[AssetProfile], new_id: Callable[[], UUID] = uuid4
) -> list[Finding]:
    """Columns that are null in every row, or hold one value in every row of at least two."""
    findings = []
    for asset in asset_profiles:
        for c in asset.columns:
            all_null = asset.row_count > 0 and c.null_count == asset.row_count
            constant = asset.row_count > 1 and c.null_count == 0 and c.distinct_count == 1
            if not (all_null or constant):
                continue
            findings.append(
                Finding(
                    id=new_id(),
                    finding="dead_column",
                    asset=asset.asset,
                    columns=(c.column,),
                    confidence=1.0,
                    evidence=Evidence(
                        observations={
                            "row_count": asset.row_count,
                            "null_count": c.null_count,
                            "distinct_count": c.distinct_count,
                        }
                    ),
                    message=(
                        f"{asset.asset} ({c.column}) is null in all {asset.row_count} rows."
                        if all_null
                        else f"{asset.asset} ({c.column}) holds one value in all "
                        f"{asset.row_count} rows."
                    ),
                )
            )
    return findings


def derive_findings(
    selection: Selection,
    structure: SnapshotStructure,
    declared_key_checks: Sequence[KeyCheck],
    declared_containments: Sequence[Containment],
    asset_profiles: Sequence[AssetProfile],
    checks: DataChecks | None = None,
    new_id: Callable[[], UUID] = uuid4,
) -> list[Finding]:
    checks = checks or DataChecks()
    findings: list[Finding] = []
    row_counts = {a.asset: a.row_count for a in asset_profiles}

    for link in selection.relationships:
        missing = link.evidence.observations.get("missing_distinct", 0)
        if missing and not link.matches_declared:
            findings.append(
                Finding(
                    id=new_id(),
                    finding="orphaned_values",
                    asset=link.dependent_asset,
                    columns=link.dependent_columns,
                    referenced_asset=link.referenced_asset,
                    referenced_columns=link.referenced_columns,
                    confidence=link.confidence,
                    matches_declared=False,
                    evidence=Evidence(observations=dict(link.evidence.observations)),
                    message=(
                        f"{int(missing)} distinct values of {link.describe()} have no match "
                        "in the referenced Key."
                    ),
                )
            )

    for check in declared_key_checks:
        if not check.is_unique:
            findings.append(
                Finding(
                    id=new_id(),
                    finding="declared_key_violated",
                    asset=check.asset,
                    columns=check.columns,
                    confidence=1.0,
                    matches_declared=True,
                    evidence=Evidence(
                        observations={
                            "row_count": check.row_count,
                            "rows_with_null": check.rows_with_null,
                            "distinct_count": check.distinct_count,
                        }
                    ),
                    message=(
                        f"The declared Key {check.asset} ({', '.join(check.columns)}) has "
                        f"{check.row_count - check.distinct_count - check.rows_with_null} "
                        f"duplicate and {check.rows_with_null} null rows."
                    ),
                )
            )

    for result in declared_containments:
        if result.error is None and result.missing_distinct == 0:
            continue
        c = result.candidate
        detail = (
            f"its columns could not be compared ({result.error})"
            if result.error
            else f"{result.missing_distinct} distinct values have no match"
        )
        findings.append(
            Finding(
                id=new_id(),
                finding="declared_relationship_violated",
                asset=c.dependent_asset,
                columns=c.dependent_columns,
                referenced_asset=c.referenced_asset,
                referenced_columns=c.referenced_columns,
                confidence=1.0,
                matches_declared=True,
                evidence=Evidence(
                    observations={
                        "dependent_distinct": result.dependent_distinct,
                        "missing_distinct": result.missing_distinct,
                    }
                ),
                message=(
                    f"The declared Relationship {c.dependent_asset} "
                    f"({', '.join(c.dependent_columns)}) -> {c.referenced_asset} "
                    f"({', '.join(c.referenced_columns)}) is violated: {detail}."
                ),
            )
        )

    keyed = {k.asset for k in selection.keys} | {k.asset for k in structure.keys}
    for asset in tables(structure):
        name = asset.qualified_name
        if name not in keyed:
            findings.append(
                Finding(
                    id=new_id(),
                    finding="asset_without_key",
                    asset=name,
                    confidence=1.0,
                    evidence=Evidence(observations={"row_count": row_counts.get(name, 0)}),
                    message=f"{name} has no Key, declared or inferred.",
                )
            )
    return [
        *findings,
        *dead_columns(asset_profiles, new_id),
        *suspicious_links(structure, declared_containments, checks, new_id),
        *duplicated_attributes(checks, new_id),
        *history_irregularities(checks, new_id),
        *denormalized_columns(checks, new_id),
    ]
