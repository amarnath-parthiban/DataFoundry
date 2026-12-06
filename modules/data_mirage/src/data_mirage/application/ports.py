"""The ports the use cases orchestrate through."""

from collections.abc import Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Protocol
from uuid import UUID

from data_mirage.domain.generation import Generated
from data_mirage.domain.model import (
    Blueprint,
    GeneratedTable,
    GenerationConfig,
    Key,
    Relationship,
    SourceRef,
    SourceTable,
    SyntheticDataset,
    Table,
    TableSummary,
)


class Generator(Protocol):
    """Makes the synthetic rows from the blueprint and the source's values (ticket 105).

    The built-in one is `data_mirage.domain.generation.generate`, which `config.generator`
    switches between the Gaussian copula and the independent-marginals baseline. The optional
    SDV adapter (ADR 0011) implements this call without touching the domain. Whatever it
    returns is checked for integrity, measured and audited like the built-in output. The
    baseline it is compared with is always the built-in independent-marginals generator.
    """

    def __call__(
        self, blueprint: Blueprint, source: Mapping[str, SourceTable], config: GenerationConfig
    ) -> Generated: ...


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
    """Writes the data to a new SQLite file, Parquet folder or PostgreSQL database (issue 58)."""

    def check(self, target: str, source: SourceRef) -> None:
        """Raise `GenerationError` if `target` exists or is the source (rules 9 and 10)."""
        ...

    def write_data(
        self,
        target: str,
        tables: tuple[GeneratedTable, ...],
        summaries: tuple[TableSummary, ...],
        blueprint: Blueprint,
        keys: tuple[Key, ...],
        relationships: tuple[Relationship, ...],
    ) -> str:
        """Write new output at `target` and return its SHA-256. Never overwrites."""
        ...

    def write_record(self, path: Path, dataset: SyntheticDataset) -> None:
        """Write the dataset's JSON record. Never overwrites."""
        ...


class DatasetRepository(Protocol):
    """SyntheticDataset records. No update or delete (rule 10)."""

    def add(self, dataset: SyntheticDataset) -> None: ...

    def get(self, dataset_id: UUID) -> SyntheticDataset | None: ...

    def list(self, run_id: UUID | None = None, series: str | None = None) -> list[SyntheticDataset]:
        """Every SyntheticDataset, or every one from an AnalysisRun or in a series, newest
        first."""
        ...
