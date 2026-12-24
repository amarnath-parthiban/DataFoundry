"""A ContractRun's report: what `contract_run.json` and the offline page are drawn from (ticket
309). It holds what the run stored: no credential (ticket 310), and response bodies only in the
engine's reports kept for ticket 303."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from contract_breaker.application.ports import ContractRun, ContractRunRepository, ContractVerdict
from contract_breaker.application.verdict import latest
from contract_breaker.domain.violation import RecordedRequest, Violation, violation_id


class ContractRunReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    run: ContractRun
    # In the order of run.violations, as `contract replay` and `contract verdict` take them.
    violation_ids: tuple[UUID, ...]
    verdicts: dict[UUID, ContractVerdict]  # each judged Violation's latest Verdict, by its ID
    # The requests of each shortest history found, in order, by its Violation's ID.
    histories: dict[UUID, tuple[RecordedRequest, ...]] = {}

    def violations(self) -> tuple[tuple[UUID, Violation, ContractVerdict | None], ...]:
        return tuple(
            (id_, violation, self.verdicts.get(id_))
            for id_, violation in zip(self.violation_ids, self.run.violations, strict=True)
        )


def build_report(runs: ContractRunRepository, run_id: UUID) -> ContractRunReport:
    run = runs.get(run_id)
    if run is None:
        raise LookupError(f"No ContractRun {run_id}.")
    needed = {
        violation_id(run.id, v): v.shortest_history
        for v in run.violations
        if v.shortest_history is not None
    }
    journal = runs.journal(run.id) if needed else ()
    return ContractRunReport(
        run=run,
        violation_ids=tuple(violation_id(run.id, v) for v in run.violations),
        verdicts=latest(runs.verdicts(run.id)),
        histories={
            id_: tuple(journal[at - 1].request for at in positions)
            for id_, positions in needed.items()
        },
    )
