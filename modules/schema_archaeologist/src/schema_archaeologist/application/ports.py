"""The ports the use cases orchestrate through. Repositories offer no update or delete (rule 10)."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from typing import Protocol
from uuid import UUID

from schema_archaeologist.domain.claims import Claim
from schema_archaeologist.domain.profiles import (
    AssetProfile,
    ColumnProfile,
    Containment,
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


class DataProbe(Protocol):
    def open(
        self, source: DataSource, password: str | None
    ) -> AbstractContextManager[ProbeSession]:
        """Attach the source read-only for the length of the `with` block."""
        ...


class DataSourceRepository(Protocol):
    def add(self, source: DataSource) -> None: ...

    def get_by_name(self, name: str) -> DataSource | None: ...

    def get(self, source_id: UUID) -> DataSource | None: ...


class SnapshotRepository(Protocol):
    def add(self, snapshot: SchemaSnapshot) -> None: ...

    def get(self, snapshot_id: UUID) -> SchemaSnapshot | None: ...

    def latest(self, source_id: UUID) -> SchemaSnapshot | None: ...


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

    def claims(self, run_id: UUID) -> list[Claim]: ...

    def get(self, run_id: UUID) -> AnalysisRun | None: ...

    def profiles(self, run_id: UUID) -> list[ColumnProfile]: ...
