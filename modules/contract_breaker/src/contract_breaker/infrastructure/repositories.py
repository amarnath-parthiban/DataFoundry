"""PostgreSQL and in-memory ContractRun repositories. Neither offers update or delete (rule 10)."""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, func, select
from sqlalchemy.dialects.postgresql import insert

from contract_breaker.application.ports import (
    ContractRun,
    ContractRunSummary,
    ContractVerdict,
)
from contract_breaker.domain.violation import (
    JournalEntry,
    RecordedRequest,
    Violation,
    violation_id,
)
from contract_breaker.infrastructure.tables import (
    contract,
    contract_run,
    contract_run_report,
    contract_run_request,
    contract_verdict,
    contract_violation,
)


class PostgresContractRunRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, run: ContractRun, document: str, journal: Sequence[JournalEntry] = ()) -> None:
        rows = [
            _violation_row(run.id, position, violation)
            for position, violation in enumerate(run.violations)
        ]
        with self._engine.begin() as connection:
            connection.execute(
                insert(contract)
                .values(sha256=run.contract_sha256, document=document, stored_at=datetime.now(UTC))
                .on_conflict_do_nothing(index_elements=["sha256"])
            )
            connection.execute(contract_run.insert().values(**_run_row(run)))
            if rows:
                connection.execute(contract_violation.insert(), rows)
            if journal:
                connection.execute(
                    contract_run_request.insert(),
                    [_request_row(run.id, at, entry) for at, entry in enumerate(journal, 1)],
                )
            if run.reports:
                connection.execute(
                    contract_run_report.insert(),
                    [
                        {"contract_run_id": run.id, "format": kind, "content": content}
                        for kind, content in run.reports.items()
                    ],
                )

    def journal(self, run_id: UUID) -> tuple[JournalEntry, ...]:
        query = (
            select(contract_run_request)
            .where(contract_run_request.c.contract_run_id == run_id)
            .order_by(contract_run_request.c.position)
        )
        with self._engine.connect() as connection:
            rows = connection.execute(query).mappings().all()
        return tuple(
            JournalEntry(
                sent_by=row["sent_by"],
                request=RecordedRequest(
                    method=row["method"], url=row["url"], headers=row["headers"], body=row["body"]
                ),
                status_code=row["status_code"],
                response_sha256=row["response_sha256"],
            )
            for row in rows
        )

    def get(self, run_id: UUID) -> ContractRun | None:
        with self._engine.connect() as connection:
            row = (
                connection.execute(select(contract_run).where(contract_run.c.id == run_id))
                .mappings()
                .first()
            )
            if row is None:
                return None
            violations = connection.execute(
                select(contract_violation)
                .where(contract_violation.c.contract_run_id == run_id)
                .order_by(contract_violation.c.position)
            ).mappings()
            reports = connection.execute(
                select(contract_run_report.c.format, contract_run_report.c.content).where(
                    contract_run_report.c.contract_run_id == run_id
                )
            )
            return ContractRun.model_validate(
                {
                    **row,
                    "code_commit": row["settings"].get("code_commit"),
                    "violations": [_violation(dict(found)) for found in violations],
                    "reports": {kind: content for kind, content in reports},
                }
            )

    def list(self) -> tuple[ContractRunSummary, ...]:
        violations = (
            select(func.count())
            .select_from(contract_violation)
            .where(contract_violation.c.contract_run_id == contract_run.c.id)
            .scalar_subquery()
        )
        query = select(contract_run, violations.label("violations")).order_by(
            contract_run.c.started_at.desc(), contract_run.c.id
        )
        with self._engine.connect() as connection:
            rows = connection.execute(query).mappings().all()
        return tuple(
            ContractRunSummary.model_validate(
                {**row, "code_commit": row["settings"].get("code_commit")}
            )
            for row in rows
        )

    def run_of(self, violation_id_: UUID) -> ContractRun | None:
        with self._engine.connect() as connection:
            run_id = connection.scalar(
                select(contract_violation.c.contract_run_id).where(
                    contract_violation.c.id == violation_id_
                )
            )
        return None if run_id is None else self.get(run_id)

    def document(self, sha256: str) -> str | None:
        with self._engine.connect() as connection:
            found: str | None = connection.scalar(
                select(contract.c.document).where(contract.c.sha256 == sha256)
            )
        return found

    def add_verdict(self, verdict: ContractVerdict) -> None:
        with self._engine.begin() as connection:
            connection.execute(contract_verdict.insert().values(**verdict.model_dump()))

    def verdicts(self, run_id: UUID) -> tuple[ContractVerdict, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(contract_verdict)
                .join(contract_violation)
                .where(contract_violation.c.contract_run_id == run_id)
                .order_by(contract_verdict.c.decided_at, contract_verdict.c.id)
            ).mappings()
            return tuple(ContractVerdict.model_validate(dict(row)) for row in rows)


class InMemoryContractRunRepository:
    def __init__(self) -> None:
        self._runs: dict[UUID, str] = {}
        self._journals: dict[UUID, tuple[JournalEntry, ...]] = {}
        self._documents: dict[str, str] = {}
        self._verdicts: list[ContractVerdict] = []

    def add(self, run: ContractRun, document: str, journal: Sequence[JournalEntry] = ()) -> None:
        if run.id in self._runs:
            raise ValueError(f"ContractRun {run.id} already exists.")
        self._documents.setdefault(run.contract_sha256, document)
        # As JSON, so what comes back is rebuilt like the PostgreSQL repository's.
        self._runs[run.id] = run.model_dump_json()
        self._journals[run.id] = tuple(journal)

    def journal(self, run_id: UUID) -> tuple[JournalEntry, ...]:
        return self._journals.get(run_id, ())

    def get(self, run_id: UUID) -> ContractRun | None:
        stored = self._runs.get(run_id)
        return None if stored is None else ContractRun.model_validate_json(stored)

    def list(self) -> tuple[ContractRunSummary, ...]:
        found = [ContractRun.model_validate_json(self._runs[id_]) for id_ in sorted(self._runs)]
        found.sort(key=lambda run: run.started_at, reverse=True)  # stable: ties by id
        return tuple(
            ContractRunSummary.model_validate(
                {**run.model_dump(), "violations": len(run.violations)}
            )
            for run in found
        )

    def run_of(self, violation_id_: UUID) -> ContractRun | None:
        for run_id in self._runs:
            run = self.get(run_id)
            if run is not None and any(
                violation_id(run.id, v) == violation_id_ for v in run.violations
            ):
                return run
        return None

    def document(self, sha256: str) -> str | None:
        return self._documents.get(sha256)

    def add_verdict(self, verdict: ContractVerdict) -> None:
        if self.run_of(verdict.contract_violation_id) is None:  # as the foreign key would
            raise ValueError(f"No Violation {verdict.contract_violation_id}.")
        self._verdicts.append(verdict)

    def verdicts(self, run_id: UUID) -> tuple[ContractVerdict, ...]:
        run = self.get(run_id)
        ids = set() if run is None else {violation_id(run.id, v) for v in run.violations}
        return tuple(
            sorted(
                (v for v in self._verdicts if v.contract_violation_id in ids),
                key=lambda v: (v.decided_at, v.id),
            )
        )


def _run_row(run: ContractRun) -> dict[str, Any]:
    return {
        **run.model_dump(exclude={"violations", "settings", "defects", "reports", "code_commit"}),
        "defects": list(run.defects),
        # The commit has no column of its own; `settings` is the run's JSON document.
        "settings": run.settings.model_dump(mode="json") | {"code_commit": run.code_commit},
    }


def _request_row(run_id: UUID, position: int, entry: JournalEntry) -> dict[str, Any]:
    return {
        "contract_run_id": run_id,
        "position": position,
        **entry.request.model_dump(),  # the body as bytes
        **entry.model_dump(exclude={"request"}),
    }


def _violation_row(run_id: UUID, position: int, violation: Violation) -> dict[str, Any]:
    dumped = json.loads(violation.model_dump_json())  # each body as base64
    response = dumped.pop("response")
    return {
        **dumped,
        "id": violation_id(run_id, violation),
        "contract_run_id": run_id,
        "position": position,
        "status_code": response["status_code"],
        "content_type": response["content_type"],
    }


def _violation(row: dict[str, Any]) -> Violation:
    names = (
        "check",
        "code",
        "method",
        "path",
        "message",
        "engine_replay",
        "replays_failed",
        "failed_at",
        "replays_failed_with_history",
        "shortest_history",
    )
    fields = {name: row[name] for name in names}
    response = {"status_code": row["status_code"], "content_type": row["content_type"]}
    # From JSON, so each body is read back from base64.
    return Violation.model_validate_json(
        json.dumps({**fields, "reproduction": row["reproduction"], "response": response})
    )
