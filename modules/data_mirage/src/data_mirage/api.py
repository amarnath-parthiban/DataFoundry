"""Data Mirage's public interface. Nothing outside the module imports anything else."""

from collections.abc import Callable
from pathlib import Path
from uuid import UUID, uuid4

from data_mirage.application.generation import Generation, generate_dataset
from data_mirage.domain.generation import GenerationError
from data_mirage.domain.model import GenerationConfig, SyntheticDataset
from data_mirage.infrastructure.catalog import SchemaArchaeologistCatalog
from data_mirage.infrastructure.reader import DuckDbValueReader
from data_mirage.infrastructure.writer import SqliteDatasetWriter
from schema_archaeologist import api as sa


def generate(
    adapters: sa.Adapters,
    run_id: UUID,
    *,
    password_of: Callable[[str | None], str | None],
    trace_id: str,
    seed: int = 0,
    out: Path | None = None,
) -> Generation:
    """Generate a synthetic SQLite copy of the run's source. `out` defaults to
    `~/.datafoundry/datasets/<dataset-id>.sqlite`; the JSON record goes beside it."""
    dataset_id = uuid4()
    return generate_dataset(
        catalog=SchemaArchaeologistCatalog(adapters),
        reader=DuckDbValueReader(),
        writer=SqliteDatasetWriter(),
        dataset_id=dataset_id,
        run_id=run_id,
        password_of=password_of,
        config=GenerationConfig(seed=seed),
        data_path=out or Path.home() / ".datafoundry" / "datasets" / f"{dataset_id}.sqlite",
        trace_id=trace_id,
    )


__all__ = [
    "Generation",
    "GenerationConfig",
    "GenerationError",
    "SyntheticDataset",
    "generate",
]
