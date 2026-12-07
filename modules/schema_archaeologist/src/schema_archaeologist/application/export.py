"""Use case: export a run's accepted claims (issue #45)."""

from uuid import UUID

from schema_archaeologist.application.analysis import get_run
from schema_archaeologist.application.catalog import Adapters, get_snapshot
from schema_archaeologist.application.verdicts import verdicts_for
from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.export import Export, plan_export


def export_run(adapters: Adapters, run_id: UUID, *, min_confidence: float | None = None) -> Export:
    run = get_run(adapters, run_id)
    snapshot = get_snapshot(adapters, run.snapshot_id)
    source = adapters.sources.get(snapshot.data_source_id)
    if source is None:
        raise CatalogError(f"The DataSource of run {run_id} is missing.")
    claims = adapters.runs.claims(run_id)
    verdicts = verdicts_for(adapters, adapters.verdicts.for_source(source.id), claims)
    decisions = {claim_id: verdict.decision for claim_id, verdict in verdicts.items()}
    return plan_export(source.kind, snapshot.structure, claims, decisions, min_confidence)
