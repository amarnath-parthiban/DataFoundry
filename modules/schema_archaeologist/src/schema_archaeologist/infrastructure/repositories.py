"""PostgreSQL and in-memory repositories. Neither offers update or delete (rule 10)."""

from collections.abc import Collection, Sequence
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import Engine, select

from schema_archaeologist.application.ports import StoredClaim
from schema_archaeologist.domain.claims import Claim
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


class PostgresRunRepository:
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
        if row is None:
            return None
        values = dict(row)
        values["metadata"] = values.pop("run_metadata")
        return AnalysisRun.model_validate(values)

    def profiles(self, run_id: UUID) -> list[ColumnProfile]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(column_profile.c.statistics)
                .where(column_profile.c.run_id == run_id)
                .order_by(column_profile.c.asset, column_profile.c.column_name)
            ).scalars()
            return [ColumnProfile.model_validate(row) for row in rows]

    def claims(self, run_id: UUID) -> list[Claim]:
        with self._engine.connect() as connection:
            rows = (
                connection.execute(
                    select(claim).where(claim.c.run_id == run_id).order_by(claim.c.subject_key)
                )
                .mappings()
                .all()
            )
        return [_claim_from_row(dict(row)) for row in rows]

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

    def claims(self, run_id: UUID) -> list[Claim]:
        return list(self._claims.get(run_id, []))

    def claim(self, claim_id: UUID) -> StoredClaim | None:
        for run_id, claims in self._claims.items():
            for item in claims:
                if item.id == claim_id:
                    return StoredClaim(item, run_id, self._sources[run_id])
        return None


class PostgresVerdictRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, item: Verdict) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                verdict.insert().values(**item.model_dump(exclude={"schema_version"}))
            )

    def for_subjects(self, data_source_id: UUID, subject_keys: Collection[str]) -> list[Verdict]:
        if not subject_keys:
            return []
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(verdict).where(
                    verdict.c.data_source_id == data_source_id,
                    verdict.c.subject_key.in_(list(subject_keys)),
                )
            ).mappings()
            return [Verdict.model_validate(dict(row)) for row in rows]


class InMemoryVerdictRepository:
    def __init__(self) -> None:
        self._rows: list[Verdict] = []

    def add(self, item: Verdict) -> None:
        self._rows.append(item)

    def for_subjects(self, data_source_id: UUID, subject_keys: Collection[str]) -> list[Verdict]:
        return [
            v
            for v in self._rows
            if v.data_source_id == data_source_id and v.subject_key in subject_keys
        ]
