"""A run's report, and the diff of two runs' claims: documents built from app state with the
same models (ticket 010). And the document about the run's database to send to a colleague."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from schema_archaeologist.application.analysis import get_run
from schema_archaeologist.application.catalog import Adapters, get_snapshot
from schema_archaeologist.application.graph import schema_graph
from schema_archaeologist.application.verdicts import verdicts_for
from schema_archaeologist.domain.claims import (
    Claim,
    ClaimDiff,
    InferredKey,
    InferredRelationship,
    diff_claims,
)
from schema_archaeologist.domain.document import Document, build_document
from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.profiles import ColumnProfile
from schema_archaeologist.domain.runs import AnalysisRun
from schema_archaeologist.domain.verdicts import Verdict

REPORT_SCHEMA_VERSION: Literal[1] = 1


class AppliedVerdict(BaseModel):
    """Who made a reject that shaped a run, and when. Its note stays with the judged claim."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    decided_by: str
    decided_at: datetime


class RunReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = REPORT_SCHEMA_VERSION
    source_name: str
    run: AnalysisRun
    profiles: list[ColumnProfile]
    claims: list[Claim]
    # Candidates the run nearly selected, for a person to review. Never part of `claims`.
    undecided: list[InferredKey | InferredRelationship] = Field(default_factory=list)
    # For each claim with one, the Verdict that counts, from this run or an earlier one.
    verdicts: dict[UUID, Verdict] = Field(default_factory=dict)
    # For each ID in `run.config.verdict_ids` (ticket 017).
    applied_verdicts: dict[UUID, AppliedVerdict] = Field(default_factory=dict)


class RunDiff(BaseModel):
    """What inference found differently between two runs of one DataSource (issue #50)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = REPORT_SCHEMA_VERSION
    source_name: str
    # Each run carries its model's version in `config.model.version`.
    old_run: AnalysisRun
    new_run: AnalysisRun
    threshold: float
    claims: ClaimDiff
    # For each claim shown with one, the Verdict that counts (see RunReport).
    verdicts: dict[UUID, Verdict] = Field(default_factory=dict)


def diff_runs(
    adapters: Adapters, old_id: UUID, new_id: UUID, *, threshold: float = 0.05
) -> RunDiff:
    runs = get_run(adapters, old_id), get_run(adapters, new_id)
    for run in runs:
        if run.status != "completed":
            raise CatalogError(f"Run {run.id} failed; it has no claims to compare.")
    old, new = runs
    source_id = get_snapshot(adapters, old.snapshot_id).data_source_id
    if get_snapshot(adapters, new.snapshot_id).data_source_id != source_id:
        raise CatalogError("The runs analyzed different sources; compare runs of one source.")
    diff = diff_claims(adapters.runs.claims(old_id), adapters.runs.claims(new_id), threshold)
    source = adapters.sources.get(source_id)
    return RunDiff(
        source_name=source.name if source else "unknown",
        old_run=old,
        new_run=new,
        threshold=threshold,
        claims=diff,
        verdicts=verdicts_for(
            adapters,
            adapters.verdicts.for_source(source_id),
            [*diff.added, *diff.removed, *(c.new for c in diff.changed)],
        ),
    )


def build_report(adapters: Adapters, run_id: UUID) -> RunReport:
    run = get_run(adapters, run_id)
    snapshot = get_snapshot(adapters, run.snapshot_id)
    source = adapters.sources.get(snapshot.data_source_id)
    claims = adapters.runs.claims(run_id)
    undecided = [
        c
        for c in adapters.runs.claims(run_id, "undecided")
        if isinstance(c, InferredKey | InferredRelationship)
    ]
    applied = set(run.config.verdict_ids)
    stored = adapters.verdicts.for_source(snapshot.data_source_id)
    return RunReport(
        source_name=source.name if source else "unknown",
        run=run,
        profiles=adapters.runs.profiles(run_id),
        claims=claims,
        undecided=undecided,
        verdicts=verdicts_for(adapters, stored, [*claims, *undecided]),
        applied_verdicts={
            v.id: AppliedVerdict(decided_by=v.decided_by, decided_at=v.decided_at)
            for v in stored
            if v.id in applied
        },
    )


def run_document(adapters: Adapters, run_id: UUID) -> Document:
    graph = schema_graph(adapters, run_id)
    report = build_report(adapters, run_id)
    return build_document(
        report.source_name,
        get_snapshot(adapters, graph.snapshot_id).structure,
        graph,
        report.run,
        [*report.claims, *report.undecided],
        {claim_id: v.decision for claim_id, v in report.verdicts.items()},
    )
