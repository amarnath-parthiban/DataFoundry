"""PostgreSQL and in-memory repositories. Neither offers update or delete (rule 10)."""

from typing import Any
from uuid import UUID

from sqlalchemy import Engine, select

from schema_archaeologist.domain.sources import DataSource
from schema_archaeologist.domain.structure import SchemaSnapshot, SnapshotStructure
from schema_archaeologist.infrastructure.tables import data_source, schema_snapshot


class PostgresDataSourceRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, source: DataSource) -> None:
        with self._engine.begin() as connection:
            connection.execute(data_source.insert().values(**source.model_dump()))

    def get_by_name(self, name: str) -> DataSource | None:
        return self._one(data_source.c.name == name)

    def get(self, source_id: UUID) -> DataSource | None:
        return self._one(data_source.c.id == source_id)

    def _one(self, condition: Any) -> DataSource | None:
        with self._engine.connect() as connection:
            row = connection.execute(select(data_source).where(condition)).mappings().first()
        return None if row is None else DataSource.model_validate(dict(row))


class PostgresSnapshotRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, snapshot: SchemaSnapshot) -> None:
        values = snapshot.model_dump(exclude={"structure"})
        values["structure"] = snapshot.structure.model_dump(mode="json")
        with self._engine.begin() as connection:
            connection.execute(schema_snapshot.insert().values(**values))

    def get(self, snapshot_id: UUID) -> SchemaSnapshot | None:
        return self._first(select(schema_snapshot).where(schema_snapshot.c.id == snapshot_id))

    def latest(self, source_id: UUID) -> SchemaSnapshot | None:
        return self._first(
            select(schema_snapshot)
            .where(schema_snapshot.c.data_source_id == source_id)
            .order_by(schema_snapshot.c.taken_at.desc())
            .limit(1)
        )

    def _first(self, query: Any) -> SchemaSnapshot | None:
        with self._engine.connect() as connection:
            row = connection.execute(query).mappings().first()
        if row is None:
            return None
        values = dict(row)
        values["structure"] = SnapshotStructure.model_validate(values["structure"])
        return SchemaSnapshot.model_validate(values)


class InMemoryDataSourceRepository:
    def __init__(self) -> None:
        self._rows: dict[UUID, DataSource] = {}

    def add(self, source: DataSource) -> None:
        self._rows[source.id] = source

    def get_by_name(self, name: str) -> DataSource | None:
        return next((s for s in self._rows.values() if s.name == name), None)

    def get(self, source_id: UUID) -> DataSource | None:
        return self._rows.get(source_id)


class InMemorySnapshotRepository:
    def __init__(self) -> None:
        self._rows: list[SchemaSnapshot] = []

    def add(self, snapshot: SchemaSnapshot) -> None:
        self._rows.append(snapshot)

    def get(self, snapshot_id: UUID) -> SchemaSnapshot | None:
        return next((s for s in self._rows if s.id == snapshot_id), None)

    def latest(self, source_id: UUID) -> SchemaSnapshot | None:
        mine = [s for s in self._rows if s.data_source_id == source_id]
        return max(mine, key=lambda s: s.taken_at, default=None)
