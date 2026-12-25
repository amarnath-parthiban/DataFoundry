"""An AnalysisRun: one traceable execution of analysis against one SchemaSnapshot."""

from collections import Counter
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from schema_archaeologist.domain.narration import RunNarration
from schema_archaeologist.domain.profiles import CheckCounts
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


class UndecidedCounts(_Frozen):
    """What became of the candidates that selection left with nothing for their columns."""

    min_confidence: float  # the least an undecided claim scores
    kept: int
    below: int  # every candidate that scored less; counted, not stored


class RunMetadata(_Frozen):
    """What the run saw and how long it took. The persist phase is not in `phases`: it is
    timed after this document is written, and only emitted as an event."""

    schema_version: Literal[1] = RUN_SCHEMA_VERSION
    trace_id: str
    # The Git commit of the code that made this, with "-dirty" after it when that code had
    # uncommitted changes. None outside a checkout, and in records from before it was kept.
    code_commit: str | None = None
    phases: tuple[PhaseTiming, ...] = ()
    row_counts: dict[str, int] = Field(default_factory=dict)
    # Only with `analyze --narrate` and a reachable model (ticket 018); it never changes a claim.
    narration: RunNarration | None = None
    # By kind of check. None on a failed run, and on a run stored before this was counted.
    checks: dict[str, CheckCounts] | None = None
    # None on a failed run, and on a run stored before undecided claims were kept.
    undecided: UndecidedCounts | None = None
    # False with `analyze --no-values`: every profile's minimum and maximum was dropped, so
    # None there does not mean that the column is empty.
    values_stored: bool = True

    def values_line(self) -> str:
        """What real data the run holds, for the CLI and the report."""
        if self.values_stored:
            return "Real values: the minimum and maximum of each column are stored."
        return "Real values: none are stored (--no-values)."

    def undecided_line(self) -> str:
        """How many claims wait for a person, for the CLI and the report."""
        if self.undecided is None:
            return "Undecided claims: not recorded for this run."
        return (
            f"Undecided claims: {self.undecided.kept:,}, which the run nearly selected. "
            f"{self.undecided.below:,} candidates scored under "
            f"{self.undecided.min_confidence:.2f} and are not among them."
        )

    def checks_line(self) -> str:
        """The counts over every kind, for the CLI and the report."""
        if self.checks is None:
            return "Checks: not recorded for this run."
        failed: Counter[str] = Counter()
        for counts in self.checks.values():
            failed.update(counts.failed)
        classes = ", ".join(f"{name} {n:,}" for name, n in sorted(failed.items()))
        return (
            f"Checks: {sum(c.checked for c in self.checks.values()):,} done, "
            f"{sum(c.capped for c in self.checks.values()):,} left out by a search cap, "
            f"{failed.total():,} failed{f' ({classes})' if classes else ''}."
        )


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
