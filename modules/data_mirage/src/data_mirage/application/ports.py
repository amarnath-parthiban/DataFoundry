"""The ports the use cases orchestrate through."""

from contextlib import AbstractContextManager
from pathlib import Path
from typing import Protocol
from uuid import UUID

from data_mirage.domain.model import (
    Blueprint,
    GeneratedTable,
    Key,
    Relationship,
    SourceRef,
    SourceTable,
    SyntheticDataset,
    Table,
    TableSummary,
)


class Catalog(Protocol):
    def load(self, run_id: UUID) -> tuple[SourceRef, Blueprint]:
        """The run's source and blueprint, read through Schema Archaeologist's `api`."""
        ...


class ValueSession(Protocol):
    def read(self, table: Table) -> SourceTable:
        """The row count and every supported column's values, in a stable row order."""
        ...


class ValueReader(Protocol):
    def open(self, source: SourceRef, password: str | None) -> AbstractContextManager[ValueSession]:
        """Attach the source read-only for the length of the `with` block."""
        ...


class DatasetWriter(Protocol):
    def write_data(
        self,
        path: Path,
        tables: tuple[GeneratedTable, ...],
        summaries: tuple[TableSummary, ...],
        blueprint: Blueprint,
        keys: tuple[Key, ...],
        relationships: tuple[Relationship, ...],
    ) -> str:
        """Write a new SQLite file and return its SHA-256. Never overwrites."""
        ...

    def write_record(self, path: Path, dataset: SyntheticDataset) -> None:
        """Write the dataset's JSON record. Never overwrites."""
        ...


class DatasetRepository(Protocol):
    """SyntheticDataset records. No update or delete (rule 10)."""

    def add(self, dataset: SyntheticDataset) -> None: ...

    def get(self, dataset_id: UUID) -> SyntheticDataset | None: ...
