"""A ContractRun's report: what `contract_run.json` and the offline page are drawn from (ticket
309). It holds what the run stored, so no response body and no credential (ticket 310)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from contract_breaker.application.ports import ContractRun, ContractRunRepository
from contract_breaker.domain.violation import Violation, violation_id


class ContractRunReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    run: ContractRun
    violation_ids: tuple[
        UUID, ...
    ]  # in the order of run.violations, as `contract replay` takes them

    def violations(self) -> tuple[tuple[UUID, Violation], ...]:
        return tuple(zip(self.violation_ids, self.run.violations, strict=True))


def build_report(runs: ContractRunRepository, run_id: UUID) -> ContractRunReport:
    run = runs.get(run_id)
    if run is None:
        raise LookupError(f"No ContractRun {run_id}.")
    return ContractRunReport(
        run=run, violation_ids=tuple(violation_id(run.id, v) for v in run.violations)
    )
