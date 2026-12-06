"""The run's source and blueprint, read through `schema_archaeologist.api` only (ticket 102)."""

from uuid import UUID

from data_mirage.domain.generation import GenerationError
from data_mirage.domain.model import (
    Blueprint,
    Column,
    Key,
    Relationship,
    Role,
    SourceRef,
    Table,
)
from schema_archaeologist import api as sa


class SchemaArchaeologistCatalog:
    def __init__(self, adapters: sa.Adapters) -> None:
        self._adapters = adapters

    def load(self, run_id: UUID) -> tuple[SourceRef, Blueprint]:
        report = sa.build_report(self._adapters, run_id)
        if report.run.status != "completed":
            raise GenerationError(
                f"AnalysisRun {run_id} did not complete; analyze the source again."
            )
        structure = sa.get_snapshot(self._adapters, report.run.snapshot_id).structure
        source = sa.get_source(self._adapters, report.source_name)
        rejected = {
            claim_id
            for claim_id, verdict in report.verdicts.items()
            if verdict.decision == "reject"
        }
        tables = blueprint_tables(structure)
        keys = [
            Key(table=k.asset, columns=k.columns, primary=k.kind == "primary")
            for k in structure.keys
        ]
        relationships = [
            Relationship(
                child=r.from_asset,
                child_columns=r.from_columns,
                parent=r.to_asset,
                parent_columns=r.to_columns,
            )
            for r in structure.relationships
        ]
        roles: dict[str, Role] = {}
        for claim in report.claims:
            if claim.id in rejected:
                continue
            if isinstance(claim, sa.InferredKey):
                keys.append(Key(table=claim.asset, columns=claim.columns))
            elif isinstance(claim, sa.InferredRelationship):
                relationships.append(
                    Relationship(
                        child=claim.dependent_asset,
                        child_columns=claim.dependent_columns,
                        parent=claim.referenced_asset,
                        parent_columns=claim.referenced_columns,
                    )
                )
            elif isinstance(claim, sa.InferredRole):
                roles[claim.asset] = claim.role
        return (
            source_ref(source),
            Blueprint(
                tables=tables, keys=tuple(keys), relationships=tuple(relationships), roles=roles
            ),
        )


def source_ref(source: sa.DataSource) -> SourceRef:
    return SourceRef(
        name=source.name, kind=source.kind.value, url=source.url, password_env=source.password_env
    )


def blueprint_tables(structure: sa.SnapshotStructure) -> tuple[Table, ...]:
    """The snapshot's tables, views left out, with each column's type family."""
    return tuple(
        Table(
            name=asset.qualified_name,
            columns=tuple(
                Column(
                    name=c.name,
                    data_type=c.data_type,
                    family=sa.type_family(c.data_type),
                    nullable=c.nullable,
                )
                for c in asset.columns
            ),
        )
        for asset in structure.assets
        if asset.kind == "table"
    )
