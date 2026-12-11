"""Each table's role (ticket 016): lookup, junction, fact, history or entity.

Rules read the run's own Keys and Relationships, its row counts and the column types, so they
stay blind to declared constraints like the rest of inference. Nothing is fit to data, but the
rules and their thresholds were written with the benchmarks and their labels in view, so their
benchmark score is in-sample. Every feature is Evidence on the role; none holds a source value.
"""

import math
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from uuid import UUID, uuid4

from schema_archaeologist.domain.candidates import tables
from schema_archaeologist.domain.claims import (
    AssetRole,
    Evidence,
    InferredKey,
    InferredRelationship,
    InferredRole,
)
from schema_archaeologist.domain.profiles import AssetProfile
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.domain.types import type_family

ROLE_FEATURES = (
    "key_width",
    "key_reference_share",
    "key_referenced_assets",
    "date_in_key",
    "out_degree",
    "in_degree",
    "larger_than_references",
    "relative_size",
    "column_count",
    "measure_columns",
    "event_dates",
)
# A lookup has at most this many columns and at most 1% of the largest table's rows.
_LOOKUP_COLUMNS = 5
_LOOKUP_SIZE = -2.0
_NUMBERS = {"integer", "decimal", "float"}


def _audit(name: str) -> bool:
    """A timestamp of when the row was written (`last_update`, `ModifiedDate`), not of an event."""
    plain = "".join(c for c in name.lower() if c.isalnum())
    return "update" in plain or "modified" in plain


def _main_keys(keys: Sequence[InferredKey]) -> dict[str, InferredKey]:
    """Each asset's most confident Key, the narrower one on a tie."""
    main: dict[str, InferredKey] = {}
    for key in sorted(keys, key=lambda k: (k.asset, -k.confidence, len(k.columns), k.columns)):
        main.setdefault(key.asset, key)
    return main


def _references(
    relationships: Sequence[InferredRelationship],
) -> tuple[dict[str, set[str]], dict[str, set[str]], dict[tuple[str, str], set[str]]]:
    """The assets each asset references, the assets referencing it, and what each column
    references. A self-reference is left out: it says nothing about the role."""
    out: defaultdict[str, set[str]] = defaultdict(set)
    into: defaultdict[str, set[str]] = defaultdict(set)
    columns: defaultdict[tuple[str, str], set[str]] = defaultdict(set)
    for r in relationships:
        if r.dependent_asset == r.referenced_asset:
            continue
        out[r.dependent_asset].add(r.referenced_asset)
        into[r.referenced_asset].add(r.dependent_asset)
        for column in r.dependent_columns:
            columns[(r.dependent_asset, column)].add(r.referenced_asset)
    return dict(out), dict(into), dict(columns)


def role_features(
    structure: SnapshotStructure,
    row_counts: Mapping[str, int],
    keys: Sequence[InferredKey],
    relationships: Sequence[InferredRelationship],
) -> dict[str, dict[str, float]]:
    """Each table's role features, from the run's Keys and Relationships."""
    assets = tables(structure)
    largest = max((row_counts.get(a.qualified_name, 0) for a in assets), default=0)
    main = _main_keys(keys)
    out, into, refers = _references(relationships)
    features = {}
    for asset in assets:
        name = asset.qualified_name
        rows = row_counts.get(name, 0)
        key = main.get(name)
        key_columns = key.columns if key else ()
        families = {c.name: type_family(c.data_type) for c in asset.columns}
        referenced = out.get(name, set())
        in_key = [refers.get((name, c), set()) for c in key_columns]
        features[name] = {
            "key_width": float(len(key_columns)),
            "key_reference_share": sum(map(bool, in_key)) / len(in_key) if in_key else 0.0,
            "key_referenced_assets": float(len(set().union(*in_key))),
            "date_in_key": float(any(families[c] == "temporal" for c in key_columns)),
            "out_degree": float(len(referenced)),
            "in_degree": float(len(into.get(name, ()))),
            "larger_than_references": float(
                bool(referenced) and all(rows > row_counts.get(r, 0) for r in referenced)
            ),
            # log10 of the share of the largest table's rows, at least -6.
            "relative_size": max(math.log10(max(rows, 1) / max(largest, 1)), -6.0),
            "column_count": float(len(asset.columns)),
            "measure_columns": float(
                sum(
                    families[c.name] in _NUMBERS
                    and c.name not in key_columns
                    and (name, c.name) not in refers
                    for c in asset.columns
                )
            ),
            "event_dates": float(
                sum(families[c.name] == "temporal" and not _audit(c.name) for c in asset.columns)
            ),
        }
    return features


def _rule(f: Mapping[str, float]) -> tuple[AssetRole, str] | None:
    """The first rule that names a role, before any asset is known to be a fact."""
    # The column beside the date need not be a found reference: a missed Relationship to the
    # entity (AdventureWorks' `businessentityid`) must not turn a history into a lookup (#38).
    if f["date_in_key"] and f["key_width"] >= 2:
        return "history", "Its Key holds a date beside another column: each row is a version."
    if f["key_width"] >= 2 and f["key_reference_share"] == 1 and f["key_referenced_assets"] >= 2:
        return (
            "junction",
            f"Its Key is {int(f['key_width'])} references to "
            f"{int(f['key_referenced_assets'])} tables: each row pairs them.",
        )
    if (
        f["column_count"] <= _LOOKUP_COLUMNS
        and f["relative_size"] <= _LOOKUP_SIZE
        and (not f["out_degree"] or f["larger_than_references"])
    ):
        return (
            "lookup",
            f"It has {int(f['column_count'])} columns and at most 1% of the largest table's "
            "rows, and references nothing larger: a list of codes.",
        )
    if f["larger_than_references"] and f["event_dates"]:
        return (
            "fact",
            "It has more rows than every table it references, and "
            f"{int(f['event_dates'])} date columns that are not audit timestamps: each row "
            "is an event.",
        )
    return None


def label_roles(
    structure: SnapshotStructure,
    asset_profiles: Sequence[AssetProfile],
    keys: Sequence[InferredKey],
    relationships: Sequence[InferredRelationship],
    new_id: Callable[[], UUID] = uuid4,
) -> list[InferredRole]:
    """One role per table. A table no rule names that references a fact holds that fact's
    lines, and so does a junction with measure columns; otherwise it is an entity."""
    row_counts = {a.asset: a.row_count for a in asset_profiles}
    features = role_features(structure, row_counts, keys, relationships)
    out = _references(relationships)[0]
    labels = {asset: _rule(f) for asset, f in features.items()}
    changed = True
    while changed:
        changed = False
        facts = {a for a, label in labels.items() if label and label[0] == "fact"}
        for asset, label in list(labels.items()):
            fact = min(out.get(asset, set()) & facts, default=None)
            if fact is None or (label and label[0] != "junction"):
                continue
            if label is None:
                labels[asset] = ("fact", f"It references the fact {fact}: its rows are lines.")
            elif features[asset]["measure_columns"]:
                labels[asset] = (
                    "fact",
                    f"Its Key pairs references, one to the fact {fact}, and it has "
                    f"{int(features[asset]['measure_columns'])} measure columns: its rows "
                    "are lines.",
                )
            else:
                continue
            changed = True

    facts = {a for a, label in labels.items() if label and label[0] == "fact"}
    roles = []
    for asset, label in sorted(labels.items()):
        role, message = label or ("entity", "No rule for another role matched: an entity.")
        evidence = {
            **features[asset],
            "references_fact": float(bool(out.get(asset, set()) & facts)),
        }
        roles.append(
            InferredRole(
                id=new_id(),
                asset=asset,
                role=role,
                # Rules are not calibrated: 1 when one names the role, 0.5 for the default.
                confidence=1.0 if label else 0.5,
                evidence=Evidence(
                    features=evidence,
                    observations={"row_count": row_counts.get(asset, 0)},
                ),
                message=message,
            )
        )
    return roles
