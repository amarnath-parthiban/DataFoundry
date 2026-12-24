"""Data Mirage's public interface. Nothing outside the module imports anything else."""

import math
from collections.abc import Callable, Collection
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import create_engine

from data_mirage.application.generation import Generation, generate_dataset
from data_mirage.application.ports import DatasetRepository, DatasetWriter
from data_mirage.domain.diff import diff_datasets as _diff
from data_mirage.domain.generation import GenerationError
from data_mirage.domain.model import MAX_ROWS, GenerationConfig, GeneratorName, SyntheticDataset
from data_mirage.evaluation.harness import (
    PASS_BAR_V2,
    MirageEvaluation,
    PassBar,
    generator_for,
    write_mirage_evaluation,
)
from data_mirage.evaluation.harness import evaluate as evaluate_benchmarks
from data_mirage.infrastructure.catalog import SchemaArchaeologistCatalog
from data_mirage.infrastructure.reader import DuckDbValueReader
from data_mirage.infrastructure.report import write_html_report, write_json_report
from data_mirage.infrastructure.repositories import (
    InMemoryDatasetRepository,
    PostgresDatasetRepository,
)
from data_mirage.infrastructure.tables import metadata
from data_mirage.infrastructure.writer import (
    ParquetDatasetWriter,
    PostgresDatasetWriter,
    SqliteDatasetWriter,
)
from schema_archaeologist import api as sa


def connect(database_url: str) -> DatasetRepository:
    """SyntheticDataset records in the PostgreSQL app database at `database_url`."""
    # A failed statement's error, which the CLI logs, must not quote the values it stores.
    return PostgresDatasetRepository(create_engine(database_url, hide_parameters=True))


def in_memory() -> DatasetRepository:
    """SyntheticDataset records in memory, for evaluation and tests."""
    return InMemoryDatasetRepository()


_WRITERS: dict[str, Callable[[], DatasetWriter]] = {
    "sqlite": SqliteDatasetWriter,
    "parquet": ParquetDatasetWriter,
    "postgresql": PostgresDatasetWriter,
}


def generate(
    adapters: sa.Adapters,
    run_id: UUID,
    *,
    datasets: DatasetRepository,
    password_of: Callable[[str | None], str | None],
    trace_id: str,
    code_commit: str | None = None,
    seed: int = 0,
    generator: GeneratorName = "gaussian_copula",
    out: Path | str | None = None,
    out_format: str = "sqlite",
    scale: float = 1,
    keep: Collection[str] = (),
    max_rows: int = MAX_ROWS,
    epsilon: float | None = None,
    series: str | None = None,
    with_baseline: bool = True,
) -> Generation:
    """Generate a synthetic copy of the run's source and store its record.

    `out_format` is `sqlite` (a new file), `parquet` (a new folder) or `postgresql` (a new
    database: `out` is its URL, without a password). A file or folder defaults to
    `~/.datafoundry/datasets/<dataset-id>[.sqlite]`, with its JSON record beside it; a database's
    record goes to `~/.datafoundry/datasets/<dataset-id>.json`.

    `scale` multiplies the row counts of entity and fact tables, of tables without a role, and of
    junction and history tables that reference a scaled table; lookup tables and the tables
    `keep` names keep the source's (issue 57). Generation is refused when the scaled row counts
    add up to more than `max_rows`. `epsilon` is the experimental `dp` generator's budget
    per table, and only it takes one (ADR 0013).

    With `series`, the copy is that series' next DatasetVersion: its parent is the series'
    latest, and a series holds one source's datasets (ticket 110).

    Without `with_baseline`, the independent-marginals baseline is not made or measured:
    the rows are the same and the run is shorter."""
    if out_format not in _WRITERS:
        raise GenerationError(f"{out_format!r} is not sqlite, parquet or postgresql.")
    if not 0 < scale < math.inf:
        raise GenerationError(f"The scale must be a positive number, not {scale}.")
    if max_rows < 1:
        raise GenerationError(f"The row limit must be at least 1, not {max_rows}.")
    config = GenerationConfig(
        seed=seed, generator=generator, scale=scale, max_rows=max_rows, epsilon=epsilon
    )
    dataset_id = uuid4()
    home = Path.home() / ".datafoundry" / "datasets"
    if out_format == "postgresql":
        if out is None:
            raise GenerationError("PostgreSQL output needs the new database's URL as --out.")
        target, record_path = str(out), home / f"{dataset_id}.json"
    else:
        suffix = ".sqlite" if out_format == "sqlite" else ""
        path = Path(out) if out else home / f"{dataset_id}{suffix}"
        target, record_path = str(path), path.with_suffix(".json")
    return generate_dataset(
        catalog=SchemaArchaeologistCatalog(adapters),
        reader=DuckDbValueReader(),
        generator=generator_for(generator),
        writer=_WRITERS[out_format](),
        datasets=datasets,
        dataset_id=dataset_id,
        run_id=run_id,
        password_of=password_of,
        config=config,
        target=target,
        record_path=record_path,
        trace_id=trace_id,
        code_commit=code_commit,
        keep=keep,
        series=series,
        with_baseline=with_baseline,
    )


def get_dataset(datasets: DatasetRepository, dataset_id: UUID) -> SyntheticDataset:
    dataset = datasets.get(dataset_id)
    if dataset is None:
        raise LookupError(f"No SyntheticDataset {dataset_id}.")
    return dataset


def diff_datasets(
    adapters: sa.Adapters, datasets: DatasetRepository, old_id: UUID, new_id: UUID
) -> tuple[str, ...]:
    """What changed between two SyntheticDatasets: series, parent, run and snapshot, config,
    row counts, and the Fidelity and Privacy-risk deltas, one line each (ticket 110)."""
    old, new = get_dataset(datasets, old_id), get_dataset(datasets, new_id)
    snapshots = {
        d.analysis_run_id: sa.get_run(adapters, d.analysis_run_id).snapshot_id for d in (old, new)
    }
    return _diff(old, new, snapshots)


__all__ = [
    "MAX_ROWS",
    "PASS_BAR_V2",
    "DatasetRepository",
    "Generation",
    "GenerationConfig",
    "GenerationError",
    "GeneratorName",
    "MirageEvaluation",
    "PassBar",
    "SyntheticDataset",
    "connect",
    "diff_datasets",
    "evaluate_benchmarks",
    "generate",
    "get_dataset",
    "in_memory",
    "metadata",
    "write_html_report",
    "write_json_report",
    "write_mirage_evaluation",
]
