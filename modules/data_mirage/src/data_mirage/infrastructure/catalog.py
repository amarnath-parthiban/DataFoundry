"""The run's source and blueprint, read through `schema_archaeologist.api` only (ticket 102).
Keys, Relationships and roles come from the run's SchemaGraph (ADR 0020)."""

import logging
from collections import Counter
from uuid import UUID

from data_mirage.application import events
from data_mirage.domain.generation import GenerationError
from data_mirage.domain.model import (
    Blueprint,
    Column,
    Key,
    Relationship,
    SourceRef,
    Table,
)
from schema_archaeologist import api as sa

logger = logging.getLogger(__name__)


class SchemaArchaeologistCatalog:
    def __init__(self, adapters: sa.Adapters) -> None:
        self._adapters = adapters

    def load(self, run_id: UUID) -> tuple[SourceRef, Blueprint]:
        if sa.get_run(self._adapters, run_id).status != "completed":
            raise GenerationError(
                f"AnalysisRun {run_id} did not complete; analyze the source again."
            )
        graph = sa.schema_graph(self._adapters, run_id)
        structure = sa.get_snapshot(self._adapters, graph.snapshot_id).structure
        name = next(s.name for s in sa.list_sources(self._adapters) if s.id == graph.source_id)
        source = sa.readable_source(self._adapters, name)
        keys = [k for k in graph.keys if k.use]
        relationships = [r for r in graph.relationships if r.use]
        used = {
            "keys_by_use": dict(Counter(k.use for k in keys)),
            "relationships_by_use": dict(Counter(r.use for r in relationships)),
        }
        logger.info(
            "Using Keys %s and Relationships %s of run %s",
            *used.values(),
            run_id,
            extra={"event": events.GRAPH_READ, "run_id": str(run_id), **used},
        )
        # The graph does not say which declared Key is the primary one; the snapshot does.
        primary = {(k.asset, frozenset(k.columns)) for k in structure.keys if k.kind == "primary"}
        return (
            source_ref(source),
            Blueprint(
                tables=blueprint_tables(structure),
                keys=tuple(
                    Key(
                        table=k.asset,
                        columns=k.columns,
                        primary=(k.asset, frozenset(k.columns)) in primary,
                    )
                    for k in keys
                ),
                relationships=tuple(
                    Relationship(
                        child=r.child_asset,
                        child_columns=r.child_columns,
                        parent=r.parent_asset,
                        parent_columns=r.parent_columns,
                    )
                    for r in relationships
                ),
                roles={a.name: a.role for a in graph.assets if a.role},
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
