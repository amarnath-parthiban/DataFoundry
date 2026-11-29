"""The ports the use cases orchestrate through. Repositories offer no update or delete (rule 10)."""

from typing import Protocol
from uuid import UUID

from schema_archaeologist.domain.sources import DataSource
from schema_archaeologist.domain.structure import SchemaSnapshot, SnapshotStructure


class SchemaReader(Protocol):
    def read(self, source: DataSource, password: str | None) -> SnapshotStructure:
        """Read the source's whole structure over a read-only connection."""
        ...


class DataSourceRepository(Protocol):
    def add(self, source: DataSource) -> None: ...

    def get_by_name(self, name: str) -> DataSource | None: ...

    def get(self, source_id: UUID) -> DataSource | None: ...


class SnapshotRepository(Protocol):
    def add(self, snapshot: SchemaSnapshot) -> None: ...

    def get(self, snapshot_id: UUID) -> SchemaSnapshot | None: ...

    def latest(self, source_id: UUID) -> SchemaSnapshot | None: ...
