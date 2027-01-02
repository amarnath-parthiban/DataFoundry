"""SQL (PostgreSQL or the local SQLite file) and in-memory repositories. Neither offers update
or delete (rule 10), except of a DataSource's production flag."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import Engine, select

from schema_archaeologist.application.ports import StoredClaim
from schema_archaeologist.domain.claims import Claim, Tier
from schema_archaeologist.domain.profiles import ColumnProfile
from schema_archaeologist.domain.runs import AnalysisRun
from schema_archaeologist.domain.sources import DataSource
from schema_archaeologist.domain.structure import SchemaSnapshot, SnapshotStructure
from schema_archaeologist.domain.verdicts import Verdict
from schema_archaeologist.infrastructure.tables import (
    analysis_run,
    claim,
    column_profile,
    data_source,
    schema_snapshot,
    verdict,
)


class SqlDataSourceRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, source: DataSource) -> None:
        with self._engine.begin() as connection:
            connection.execute(data_source.insert().values(**source.model_dump()))

    def get_by_name(self, name: str) -> DataSource | None:
        return self._one(data_source.c.name == name)

    def get(self, source_id: UUID) -> DataSource | None:
        return self._one(data_source.c.id == source_id)

    def list(self) -> list[DataSource]:
        with self._engine.connect() as connection:
            rows = connection.execute(select(data_source).order_by(data_source.c.added_at.desc()))
            return [DataSource.model_validate(dict(row)) for row in rows.mappings()]

    def set_production(self, source_id: UUID, production: bool) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                data_source.update()
                .where(data_source.c.id == source_id)
                .values(production=production)
            )

    def _one(self, condition: Any) -> DataSource | None:
        with self._engine.connect() as connection:
            row = connection.execute(select(data_source).where(condition)).mappings().first()
        return None if row is None else DataSource.model_validate(dict(row))


class SqlSnapshotRepository:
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

    def list(self, source_id: UUID | None = None) -> list[SchemaSnapshot]:
        query = select(schema_snapshot).order_by(schema_snapshot.c.taken_at.desc())
        if source_id is not None:
            query = query.where(schema_snapshot.c.data_source_id == source_id)
        with self._engine.connect() as connection:
            return [_snapshot(dict(row)) for row in connection.execute(query).mappings()]

    def _first(self, query: Any) -> SchemaSnapshot | None:
        with self._engine.connect() as connection:
            row = connection.execute(query).mappings().first()
        return None if row is None else _snapshot(dict(row))


def _snapshot(values: dict[str, Any]) -> SchemaSnapshot:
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

    def list(self) -> list[DataSource]:
        return sorted(self._rows.values(), key=lambda s: s.added_at, reverse=True)

    def set_production(self, source_id: UUID, production: bool) -> None:
        self._rows[source_id] = self._rows[source_id].model_copy(update={"production": production})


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

    def list(self, source_id: UUID | None = None) -> list[SchemaSnapshot]:
        mine = [s for s in self._rows if source_id in (None, s.data_source_id)]
        return sorted(mine, key=lambda s: s.taken_at, reverse=True)


class SqlRunRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(
        self,
        run: AnalysisRun,
        profiles: Sequence[ColumnProfile],
        claims: Sequence[Claim] = (),
        data_source_id: UUID | None = None,
    ) -> None:
        if claims and data_source_id is None:
            raise ValueError("claims need their data source")
        values = run.model_dump(exclude={"config", "metadata"})
        values["config"] = run.config.model_dump(mode="json")
        values["run_metadata"] = run.metadata.model_dump(mode="json")
        with self._engine.begin() as connection:
            connection.execute(analysis_run.insert().values(**values))
            if profiles:
                connection.execute(
                    column_profile.insert(),
                    [
                        {
                            "run_id": run.id,
                            "asset": p.asset,
                            "column_name": p.column,
                            "statistics": p.model_dump(mode="json"),
                        }
                        for p in profiles
                    ],
                )
            if claims:
                connection.execute(
                    claim.insert(), [_claim_row(c, run.id, data_source_id) for c in claims]
                )

    def get(self, run_id: UUID) -> AnalysisRun | None:
        with self._engine.connect() as connection:
            row = (
                connection.execute(select(analysis_run).where(analysis_run.c.id == run_id))
                .mappings()
                .first()
            )
        return None if row is None else _run(dict(row))

    def profiles(self, run_id: UUID) -> list[ColumnProfile]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(column_profile.c.statistics)
                .where(column_profile.c.run_id == run_id)
                .order_by(column_profile.c.asset, column_profile.c.column_name)
            ).scalars()
            return [ColumnProfile.model_validate(row) for row in rows]

    def claims(self, run_id: UUID, tier: Tier = "selected") -> list[Claim]:
        with self._engine.connect() as connection:
            rows = (
                connection.execute(
                    select(claim).where(claim.c.run_id == run_id).order_by(claim.c.subject_key)
                )
                .mappings()
                .all()
            )
        return [c for row in rows if (c := _claim_from_row(dict(row))).tier == tier]

    def claim(self, claim_id: UUID) -> StoredClaim | None:
        with self._engine.connect() as connection:
            row = connection.execute(select(claim).where(claim.c.id == claim_id)).mappings().first()
        if row is None:
            return None
        values = dict(row)
        return StoredClaim(
            claim=_claim_from_row(values),
            run_id=values["run_id"],
            data_source_id=values["data_source_id"],
        )

    def list(self) -> list[AnalysisRun]:
        query = select(analysis_run).order_by(analysis_run.c.started_at.desc())
        with self._engine.connect() as connection:
            return [_run(dict(row)) for row in connection.execute(query).mappings()]


def _run(values: dict[str, Any]) -> AnalysisRun:
    values["metadata"] = values.pop("run_metadata")
    return AnalysisRun.model_validate(values)


_CLAIM: TypeAdapter[Claim] = TypeAdapter(Claim)
_ROW_FIELDS = {"id", "kind", "confidence", "matches_declared", "evidence"}


def _claim_row(item: Claim, run_id: UUID, data_source_id: UUID | None) -> dict[str, Any]:
    document = item.model_dump(mode="json")
    return {
        "id": item.id,
        "run_id": run_id,
        "data_source_id": data_source_id,
        "kind": item.kind,
        "subject": {k: v for k, v in document.items() if k not in _ROW_FIELDS},
        "subject_key": item.subject_key,
        "confidence": item.confidence,
        "matches_declared": item.matches_declared,
        "evidence": document["evidence"],
    }


def _claim_from_row(row: dict[str, Any]) -> Claim:
    return _CLAIM.validate_python({**row["subject"], **{k: row[k] for k in _ROW_FIELDS}})


class InMemoryRunRepository:
    def __init__(self) -> None:
        self._runs: dict[UUID, AnalysisRun] = {}
        self._profiles: dict[UUID, list[ColumnProfile]] = {}
        self._claims: dict[UUID, list[Claim]] = {}
        self._sources: dict[UUID, UUID] = {}

    def add(
        self,
        run: AnalysisRun,
        profiles: Sequence[ColumnProfile],
        claims: Sequence[Claim] = (),
        data_source_id: UUID | None = None,
    ) -> None:
        self._runs[run.id] = run
        if claims and data_source_id is None:
            raise ValueError("claims need their data source")
        self._claims[run.id] = sorted(claims, key=lambda c: c.subject_key)
        if data_source_id is not None:
            self._sources[run.id] = data_source_id
        self._profiles[run.id] = sorted(profiles, key=lambda p: (p.asset, p.column))

    def get(self, run_id: UUID) -> AnalysisRun | None:
        return self._runs.get(run_id)

    def profiles(self, run_id: UUID) -> list[ColumnProfile]:
        return list(self._profiles.get(run_id, []))

    def claims(self, run_id: UUID, tier: Tier = "selected") -> list[Claim]:
        return [c for c in self._claims.get(run_id, []) if c.tier == tier]

    def claim(self, claim_id: UUID) -> StoredClaim | None:
        for run_id, claims in self._claims.items():
            for item in claims:
                if item.id == claim_id:
                    return StoredClaim(item, run_id, self._sources[run_id])
        return None

    def list(self) -> list[AnalysisRun]:
        return sorted(self._runs.values(), key=lambda r: r.started_at, reverse=True)


class SqlVerdictRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, item: Verdict) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                verdict.insert().values(**item.model_dump(exclude={"schema_version"}))
            )

    def for_source(self, data_source_id: UUID) -> list[Verdict]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(verdict).where(verdict.c.data_source_id == data_source_id)
            ).mappings()
            return [Verdict.model_validate(dict(row)) for row in rows]


class InMemoryVerdictRepository:
    def __init__(self) -> None:
        self._rows: list[Verdict] = []

    def add(self, item: Verdict) -> None:
        self._rows.append(item)

    def for_source(self, data_source_id: UUID) -> list[Verdict]:
        return [v for v in self._rows if v.data_source_id == data_source_id]
