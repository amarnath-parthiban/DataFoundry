"""Data Mirage's public interface. Nothing outside the module imports anything else."""

from collections.abc import Callable
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import create_engine

from data_mirage.application.generation import Generation, generate_dataset
from data_mirage.application.ports import DatasetRepository
from data_mirage.domain.generation import GenerationError
from data_mirage.domain.model import GenerationConfig, GeneratorName, SyntheticDataset
from data_mirage.evaluation.harness import (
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
from data_mirage.infrastructure.writer import SqliteDatasetWriter
from schema_archaeologist import api as sa


def connect(database_url: str) -> DatasetRepository:
    """SyntheticDataset records in the PostgreSQL app database at `database_url`."""
    return PostgresDatasetRepository(create_engine(database_url))


def in_memory() -> DatasetRepository:
    """SyntheticDataset records in memory, for evaluation and tests."""
    return InMemoryDatasetRepository()


def generate(
    adapters: sa.Adapters,
    run_id: UUID,
    *,
    datasets: DatasetRepository,
    password_of: Callable[[str | None], str | None],
    trace_id: str,
    seed: int = 0,
    generator: GeneratorName = "gaussian_copula",
    out: Path | None = None,
) -> Generation:
    """Generate a synthetic SQLite copy of the run's source and store its record. `out`
    defaults to `~/.datafoundry/datasets/<dataset-id>.sqlite`; a JSON record goes beside it."""
    dataset_id = uuid4()
    return generate_dataset(
        catalog=SchemaArchaeologistCatalog(adapters),
        reader=DuckDbValueReader(),
        generator=generator_for(generator),
        writer=SqliteDatasetWriter(),
        datasets=datasets,
        dataset_id=dataset_id,
        run_id=run_id,
        password_of=password_of,
        config=GenerationConfig(seed=seed, generator=generator),
        data_path=out or Path.home() / ".datafoundry" / "datasets" / f"{dataset_id}.sqlite",
        trace_id=trace_id,
    )


def get_dataset(datasets: DatasetRepository, dataset_id: UUID) -> SyntheticDataset:
    dataset = datasets.get(dataset_id)
    if dataset is None:
        raise LookupError(f"No SyntheticDataset {dataset_id}.")
    return dataset


__all__ = [
    "DatasetRepository",
    "Generation",
    "GenerationConfig",
    "GenerationError",
    "GeneratorName",
    "MirageEvaluation",
    "PassBar",
    "SyntheticDataset",
    "connect",
    "evaluate_benchmarks",
    "generate",
    "get_dataset",
    "in_memory",
    "metadata",
    "write_html_report",
    "write_json_report",
    "write_mirage_evaluation",
]
