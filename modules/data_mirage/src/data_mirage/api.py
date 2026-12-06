"""Data Mirage's public interface. Nothing outside the module imports anything else."""

from collections.abc import Callable
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import create_engine

from data_mirage.application.generation import Generation, generate_dataset
from data_mirage.application.ports import DatasetRepository, DatasetWriter
from data_mirage.domain.diff import diff_datasets as _diff
from data_mirage.domain.generation import GenerationError
from data_mirage.domain.model import GenerationConfig, GeneratorName, SyntheticDataset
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
    return PostgresDatasetRepository(create_engine(database_url))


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
    seed: int = 0,
    generator: GeneratorName = "gaussian_copula",
    out: Path | str | None = None,
    out_format: str = "sqlite",
    series: str | None = None,
) -> Generation:
    """Generate a synthetic copy of the run's source and store its record.

    With `series`, the copy is that series' next DatasetVersion: its parent is the series'
    latest, and a series holds one source's datasets. `out_format` is `sqlite` (a new file),
    `parquet` (a new folder) or `postgresql` (a new database: `out` is its URL, without a
    password). A file or folder defaults to
    `~/.datafoundry/datasets/<dataset-id>[.sqlite]`, with its JSON record beside it; a database's
    record goes to `~/.datafoundry/datasets/<dataset-id>.json`."""
    if out_format not in _WRITERS:
        raise GenerationError(f"{out_format!r} is not sqlite, parquet or postgresql.")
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
        config=GenerationConfig(seed=seed, generator=generator),
        target=target,
        record_path=record_path,
        trace_id=trace_id,
        series=series,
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
    row counts, and the Fidelity and Privacy-risk deltas, one line each (ticket 109)."""
    old, new = get_dataset(datasets, old_id), get_dataset(datasets, new_id)
    snapshots = {
        d.analysis_run_id: sa.get_run(adapters, d.analysis_run_id).snapshot_id for d in (old, new)
    }
    return _diff(old, new, snapshots)


__all__ = [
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
