"""PostgreSQL and in-memory SyntheticDataset repositories. Neither offers update or delete
(rule 10)."""

from typing import Any
from uuid import UUID

from sqlalchemy import Engine, select

from data_mirage.domain.model import SyntheticDataset
from data_mirage.infrastructure.tables import synthetic_dataset

# Fields with a column of their own; `config` and the rest go to JSONB.
_SCALARS = {
    "id",
    "analysis_run_id",
    "data_source",
    "created_at",
    "trace_id",
    "data_mirage_version",
    "sha256",
    "series",
    "parent_id",
}


class PostgresDatasetRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, dataset: SyntheticDataset) -> None:
        values = dataset.model_dump(include=_SCALARS)
        values["config"] = dataset.config.model_dump(mode="json")
        values["results"] = dataset.model_dump(mode="json", exclude=_SCALARS | {"config"})
        with self._engine.begin() as connection:
            connection.execute(synthetic_dataset.insert().values(**values))

    def get(self, dataset_id: UUID) -> SyntheticDataset | None:
        with self._engine.connect() as connection:
            row = (
                connection.execute(
                    select(synthetic_dataset).where(synthetic_dataset.c.id == dataset_id)
                )
                .mappings()
                .first()
            )
        return None if row is None else _dataset(dict(row))

    def list(self, run_id: UUID | None = None, series: str | None = None) -> list[SyntheticDataset]:
        query = select(synthetic_dataset).order_by(synthetic_dataset.c.created_at.desc())
        if run_id is not None:
            query = query.where(synthetic_dataset.c.analysis_run_id == run_id)
        if series is not None:
            query = query.where(synthetic_dataset.c.series == series)
        with self._engine.connect() as connection:
            return [_dataset(dict(row)) for row in connection.execute(query).mappings()]


def _dataset(values: dict[str, Any]) -> SyntheticDataset:
    results = values.pop("results")
    return SyntheticDataset.model_validate(values | results)


class InMemoryDatasetRepository:
    def __init__(self) -> None:
        self._rows: dict[UUID, SyntheticDataset] = {}

    def add(self, dataset: SyntheticDataset) -> None:
        if dataset.id in self._rows:
            raise ValueError(f"SyntheticDataset {dataset.id} already exists.")
        self._rows[dataset.id] = dataset

    def get(self, dataset_id: UUID) -> SyntheticDataset | None:
        return self._rows.get(dataset_id)

    def list(self, run_id: UUID | None = None, series: str | None = None) -> list[SyntheticDataset]:
        mine = [
            d
            for d in self._rows.values()
            if run_id in (None, d.analysis_run_id) and series in (None, d.series)
        ]
        return sorted(mine, key=lambda d: d.created_at, reverse=True)
