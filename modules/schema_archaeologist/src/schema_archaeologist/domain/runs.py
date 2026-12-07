"""An AnalysisRun: one traceable execution of analysis against one SchemaSnapshot."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from schema_archaeologist.domain.narration import RunNarration
from schema_archaeologist.domain.scoring import ScoringModel

RUN_SCHEMA_VERSION: Literal[1] = 1


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RunConfig(_Frozen):
    """Everything that changes a run's results, recorded on the run."""

    schema_version: Literal[1] = RUN_SCHEMA_VERSION
    max_key_width: int = Field(default=3, ge=1, le=3)
    # Caps that keep wide tables from exploding: composite Key checks per table and width,
    # and column pairings per composite Key and table.
    max_composite_key_checks: int = Field(default=200, ge=1)
    max_composite_pairings: int = Field(default=50, ge=1)
    min_containment: float = Field(default=0.9, gt=0, le=1)
    min_key_confidence: float = Field(default=0.5, ge=0, le=1)
    min_relationship_confidence: float = Field(default=0.5, ge=0, le=1)
    # The whole model (version, training provenance, coefficients) and its file's sha256.
    model: ScoringModel
    model_sha256: str
    # The reject Verdicts that lowered a candidate below its selection threshold (ticket 017).
    verdict_ids: tuple[UUID, ...] = ()


class PhaseTiming(_Frozen):
    name: str
    duration_ms: int
    count_in: int
    count_out: int


class RunMetadata(_Frozen):
    """What the run saw and how long it took. The persist phase is not in `phases`: it is
    timed after this document is written, and only emitted as an event."""

    schema_version: Literal[1] = RUN_SCHEMA_VERSION
    trace_id: str
    phases: tuple[PhaseTiming, ...] = ()
    row_counts: dict[str, int] = Field(default_factory=dict)
    # Only with `analyze --narrate` and a reachable model (ticket 018); it never changes a claim.
    narration: RunNarration | None = None


class AnalysisRun(_Frozen):
    id: UUID
    snapshot_id: UUID
    status: Literal["completed", "failed"]
    started_at: datetime
    finished_at: datetime
    algorithm_version: str
    config: RunConfig
    metadata: RunMetadata
    error_class: str | None = None
    error_message: str | None = None
