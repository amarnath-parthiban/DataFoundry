"""Send a stored Violation's reproduction again and run its check (tickets 303 and 309)."""

import logging
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from contract_breaker.application import events
from contract_breaker.application.ports import (
    ContractEngine,
    ContractRun,
    ContractRunRepository,
    ReplayResult,
    Resolver,
    RunSettings,
)
from contract_breaker.domain.target import TargetError, pinned_loopback
from contract_breaker.domain.violation import (
    REPLAYS,
    SAFE_METHODS,
    Violation,
    violation_id,
)

logger = logging.getLogger(__name__)


class ReplayError(LookupError):
    """The Violation cannot be replayed."""


class ReplayReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    contract_violation_id: UUID
    contract_run_id: UUID
    results: tuple[ReplayResult, ...]

    @property
    def reproduced(self) -> int:
        return self.results.count("reproduced")


def replay_results(
    engine: ContractEngine,
    document: str,
    base_url: str,
    settings: RunSettings,
    violation: Violation,
) -> tuple[ReplayResult, ...]:
    """REPLAYS replays of `violation`, one after the other. `base_url` is already checked."""
    if violation.engine_replay is None:
        raise ReplayError("This Violation has no replay file: the engine wrote none for it.")
    if not settings.destructive and any(
        step.method not in SAFE_METHODS for step in violation.reproduction
    ):
        raise TargetError("Only GET, HEAD and OPTIONS are replayed to a user's service.")
    return tuple(
        engine.replay(document, base_url, settings, violation.engine_replay) for _ in range(REPLAYS)
    )


def find(runs: ContractRunRepository, contract_violation_id: UUID) -> tuple[ContractRun, Violation]:
    run = runs.run_of(contract_violation_id)
    found = (
        None
        if run is None
        else next(
            (v for v in run.violations if violation_id(run.id, v) == contract_violation_id), None
        )
    )
    if run is None or found is None:
        raise ReplayError(f"No Violation {contract_violation_id}.")
    return run, found


def replay_violation(
    engine: ContractEngine,
    runs: ContractRunRepository,
    contract_violation_id: UUID,
    base_url: str,
    *,
    resolve: Resolver,
    sample: bool,
) -> ReplayReport:
    """Replay a stored Violation against `base_url`: the sample service, started afresh with
    the run's defects, or the run's own service, which must still be on this machine."""
    run, violation = find(runs, contract_violation_id)
    if (run.target == "sample") != sample:
        raise TargetError(f"The run tested the {run.target} target; replay it there.")
    pinned = pinned_loopback(base_url, resolve(urlsplit(base_url).hostname or ""))
    document = runs.document(run.contract_sha256)
    if document is None:  # the foreign key makes this unreachable on PostgreSQL
        raise ReplayError(f"The Contract {run.contract_sha256} is not stored.")
    results = replay_results(engine, document, pinned, run.settings, violation)
    report = ReplayReport(
        contract_violation_id=contract_violation_id, contract_run_id=run.id, results=results
    )
    logger.info(
        "Violation %s replayed",
        contract_violation_id,
        extra={
            "event": events.CONTRACT_VIOLATION_REPLAYED,
            "contract_violation_id": str(contract_violation_id),
            "contract_run_id": str(run.id),
            "reproduced": report.reproduced,
            "replays": len(results),
        },
    )
    return report
