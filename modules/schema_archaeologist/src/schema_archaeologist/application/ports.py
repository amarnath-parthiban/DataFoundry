"""The ports the use cases orchestrate through. Repositories offer no update or delete (rule 10),
except of a DataSource's production flag, which is a setting and not a record."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from ai import ModelReply
from schema_archaeologist.domain.claims import Claim, Tier
from schema_archaeologist.domain.narration import NarrationPrompt
from schema_archaeologist.domain.profiles import (
    AssetProfile,
    AttributeAgreement,
    ColumnProfile,
    Containment,
    Dependency,
    HistoryCheck,
    InclusionCandidate,
    KeyCheck,
)
from schema_archaeologist.domain.runs import AnalysisRun
from schema_archaeologist.domain.sources import DataSource
from schema_archaeologist.domain.structure import (
    AssetStructure,
    SchemaSnapshot,
    SnapshotStructure,
)
from schema_archaeologist.domain.verdicts import Verdict


class SchemaReader(Protocol):
    def read(self, source: DataSource, password: str | None) -> SnapshotStructure:
        """Read the source's whole structure over a read-only connection."""
        ...


class ProbeSession(Protocol):
    """Queries over one source's data. Full scans; statistics only, never values."""

    def profile(self, assets: Sequence[AssetStructure]) -> list[AssetProfile]: ...

    def containment(self, candidates: Sequence[InclusionCandidate]) -> list[Containment]:
        """One result per candidate, in order. A candidate whose columns cannot be compared
        gets a result with `error` set rather than failing the batch."""
        ...

    def key_check(self, asset: str, columns: tuple[str, ...]) -> KeyCheck: ...

    def is_key(self, asset: str, columns: tuple[str, ...]) -> bool:
        """`key_check(...).is_unique`, exactly, but free to reject from part of the rows."""
        ...

    def attribute_agreement(
        self, candidate: InclusionCandidate, pairs: Sequence[tuple[str, str]]
    ) -> list[AttributeAgreement]:
        """Counts of joined rows where each (child, parent) column pair is present and equal.
        One result per pair, in order; one pair that cannot be compared fails them all."""
        ...

    def history_check(self, asset: str, entity: str, start: str, end: str) -> HistoryCheck:
        """Counts only; `error` is set when the columns cannot be compared."""
        ...

    def dependencies(self, pairs: Sequence[tuple[str, str, str]]) -> list[Dependency]:
        """The approximate-dependency counts of each `(asset, determinant, dependent)`; a pair
        that cannot be checked has `error` set."""
        ...


class DataProbe(Protocol):
    def open(
        self, source: DataSource, password: str | None
    ) -> AbstractContextManager[ProbeSession]:
        """Attach the source read-only for the length of the `with` block."""
        ...


class NarrationModel(Protocol):
    """A language model that answers a NarrationPrompt with JSON, at temperature 0."""

    temperature: float

    def answer(self, prompt: NarrationPrompt) -> ModelReply:
        """Raises ModelUnavailableError when the model cannot be asked at all; a timeout is
        a reply with no text."""
        ...


class DataSourceRepository(Protocol):
    def add(self, source: DataSource) -> None: ...

    def get_by_name(self, name: str) -> DataSource | None: ...

    def get(self, source_id: UUID) -> DataSource | None: ...

    def list(self) -> list[DataSource]:
        """Every DataSource, newest first."""
        ...

    def set_production(self, source_id: UUID, production: bool) -> None: ...


class SnapshotRepository(Protocol):
    def add(self, snapshot: SchemaSnapshot) -> None: ...

    def get(self, snapshot_id: UUID) -> SchemaSnapshot | None: ...

    def latest(self, source_id: UUID) -> SchemaSnapshot | None: ...

    def list(self, source_id: UUID | None = None) -> list[SchemaSnapshot]:
        """Every snapshot, or every one of a DataSource, newest first."""
        ...


@dataclass(frozen=True)
class StoredClaim:
    """A claim with the run and DataSource it belongs to."""

    claim: Claim
    run_id: UUID
    data_source_id: UUID


class RunRepository(Protocol):
    def add(
        self,
        run: AnalysisRun,
        profiles: Sequence[ColumnProfile],
        claims: Sequence[Claim] = (),
        data_source_id: UUID | None = None,
    ) -> None:
        """Insert the run and all its results in one transaction."""
        ...

    def claims(self, run_id: UUID, tier: Tier = "selected") -> list[Claim]:
        """The run's claims of one tier. Findings and roles are always "selected"."""
        ...

    def claim(self, claim_id: UUID) -> StoredClaim | None: ...

    def get(self, run_id: UUID) -> AnalysisRun | None: ...

    def profiles(self, run_id: UUID) -> list[ColumnProfile]: ...

    def list(self) -> list[AnalysisRun]:
        """Every run, newest first."""
        ...


class VerdictRepository(Protocol):
    def add(self, verdict: Verdict) -> None: ...

    def for_source(self, data_source_id: UUID) -> list[Verdict]:
        """Every Verdict in the DataSource, in no particular order. Callers filter by subject
        in memory: an `IN` list of every subject could pass PostgreSQL's bind limit."""
        ...
