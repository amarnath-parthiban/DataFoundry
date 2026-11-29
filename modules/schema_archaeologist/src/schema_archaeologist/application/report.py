"""A run's report: one document built from app state with the same models (ticket 010)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from schema_archaeologist.application.analysis import get_run
from schema_archaeologist.application.catalog import Adapters, get_snapshot
from schema_archaeologist.domain.claims import Claim
from schema_archaeologist.domain.profiles import ColumnProfile
from schema_archaeologist.domain.runs import AnalysisRun

REPORT_SCHEMA_VERSION: Literal[1] = 1


class RunReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = REPORT_SCHEMA_VERSION
    source_name: str
    run: AnalysisRun
    profiles: list[ColumnProfile]
    claims: list[Claim]


def build_report(adapters: Adapters, run_id: UUID) -> RunReport:
    run = get_run(adapters, run_id)
    snapshot = get_snapshot(adapters, run.snapshot_id)
    source = adapters.sources.get(snapshot.data_source_id)
    return RunReport(
        source_name=source.name if source else "unknown",
        run=run,
        profiles=adapters.runs.profiles(run_id),
        claims=adapters.runs.claims(run_id),
    )
