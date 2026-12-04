"""Finding derivation (ticket 007): what deserves a human's attention after selection.

- Orphaned values under a selected inferred Relationship (containment below 1).
- A declared Key or Relationship the data violates.
- A table with no Key, declared or inferred.
- A dead column (issue #39): always null, or one value in every row.

An inferred Relationship that matches a declared one gets no orphan Finding of its own: the
declared violation already reports those orphans.
"""

from collections.abc import Callable, Sequence
from uuid import UUID, uuid4

from schema_archaeologist.domain.candidates import tables
from schema_archaeologist.domain.claims import Evidence, Finding
from schema_archaeologist.domain.profiles import AssetProfile, Containment, KeyCheck
from schema_archaeologist.domain.selection import Selection
from schema_archaeologist.domain.structure import SnapshotStructure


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
    new_id: Callable[[], UUID] = uuid4,
) -> list[Finding]:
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
    return findings + dead_columns(asset_profiles, new_id)
