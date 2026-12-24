"""Use case: a run's SchemaGraph, for other modules (ADR 0020)."""

from uuid import UUID

from schema_archaeologist.application.analysis import get_run
from schema_archaeologist.application.catalog import Adapters, get_snapshot
from schema_archaeologist.application.verdicts import judged_claims
from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.graph import SchemaGraph, build_graph
from schema_archaeologist.domain.verdicts import latest_by_identity


def schema_graph(adapters: Adapters, run_id: UUID) -> SchemaGraph:
    """The run's Keys and Relationships, declared and claimed, each with the Verdict that counts
    now, whichever run it was made in."""
    run = get_run(adapters, run_id)
    if run.status != "completed":
        raise CatalogError(f"Run {run_id} failed; it has no claims to build a graph from.")
    snapshot = get_snapshot(adapters, run.snapshot_id)
    # Every judged subject, not only this run's claims: a reject keeps a declared Key or
    # Relationship out of later runs' claims (ticket 017), and the graph still shows it.
    verdicts = adapters.verdicts.for_source(snapshot.data_source_id)
    judged = judged_claims(adapters, verdicts, {v.subject_key for v in verdicts})
    decisions = {subject: v.decision for subject, v in latest_by_identity(judged).items()}
    claims = [*adapters.runs.claims(run_id), *adapters.runs.claims(run_id, "undecided")]
    return build_graph(snapshot, run, claims, decisions)
