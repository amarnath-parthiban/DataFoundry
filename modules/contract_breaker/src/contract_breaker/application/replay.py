"""Send a stored Violation's reproduction again and run its check (tickets 303 and 309)."""

import logging
import time
from collections.abc import Callable, Sequence
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from contract_breaker.application import events
from contract_breaker.application.ports import (
    ContractEngine,
    ContractRun,
    ContractRunRepository,
    FreshService,
    ReplayResult,
    Resolver,
    RunSettings,
)
from contract_breaker.domain.target import TargetError, pinned_loopback
from contract_breaker.domain.violation import (
    REPLAYS,
    SAFE_METHODS,
    JournalEntry,
    Violation,
    history,
    violation_id,
)

logger = logging.getLogger(__name__)

# The search for one Violation's shortest history starts no replay after this. The slowest
# of the 18 development cases took 73 s (2026-12-24).
SHORTEN_LIMIT_S = 90.0


class ReplayError(LookupError):
    """The Violation cannot be replayed."""


class ReplayReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    contract_violation_id: UUID
    contract_run_id: UUID
    results: tuple[ReplayResult, ...]
    # Replayed again with the run's history; None when not tried.
    history_results: tuple[ReplayResult, ...] | None = None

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


def history_results(
    engine: ContractEngine,
    document: str,
    settings: RunSettings,
    violation: Violation,
    journal: Sequence[JournalEntry],
    fresh: FreshService,
) -> tuple[ReplayResult, ...] | None:
    """REPLAYS replays, each on a fresh service that first gets what the run had sent before the
    reproduction. None when the journal does not hold that."""
    before = history(violation, journal)
    if violation.engine_replay is None or before is None:
        return None
    results: list[ReplayResult] = []
    for _ in range(REPLAYS):
        with fresh() as base_url:
            results.append(
                engine.replay(document, base_url, settings, violation.engine_replay, before)
            )
    return tuple(results)


def shortest_history(
    engine: ContractEngine,
    document: str,
    settings: RunSettings,
    violation: Violation,
    journal: Sequence[JournalEntry],
    fresh: FreshService,
    *,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[int, ...] | None:
    """The positions of the earlier requests `violation` needs, for one whose whole history
    reproduces it (roadmap item S2.3). Unless the time limit ends the search, leaving out any
    one more of them loses the failure; another, shorter set may still exist. None when the
    set found does not reproduce it REPLAYS times more."""
    before = history(violation, journal)
    replay_file = violation.engine_replay
    if replay_file is None or before is None:
        return None

    def fails(positions: Sequence[int]) -> bool:
        sent = [journal[position - 1] for position in positions]
        with fresh() as base_url:
            result = engine.replay(document, base_url, settings, replay_file, sent, exact=False)
        return result == "reproduced"

    deadline = clock() + SHORTEN_LIMIT_S
    kept = list(range(1, len(before) + 1))
    unsafe = [at for at in kept if journal[at - 1].request.method not in SAFE_METHODS]
    accepted = [at for at in unsafe if (journal[at - 1].status_code or 500) < 400]
    # Most of a history is reads and refused requests: try without them first.
    kept = next((some for some in (accepted, unsafe) if fails(some)), kept)
    # Then leave out ever smaller runs of requests, down to one at a time.
    size = max(len(kept) // 2, 1)
    while kept and clock() < deadline:
        at, shorter = 0, False
        while at < len(kept) and clock() < deadline:
            rest = kept[:at] + kept[at + size :]
            if fails(rest):
                kept, shorter = rest, True
            else:
                at += size
        if size == 1 and not shorter:
            break
        size = max(size // 2, 1)
    return tuple(kept) if all(fails(kept) for _ in range(REPLAYS)) else None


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
    fresh: FreshService | None = None,
) -> ReplayReport:
    """Replay a stored Violation against `base_url`: the sample service, started afresh with
    the run's defects, or the run's own service, which must still be on this machine. With
    `fresh`, one that does not reproduce every time alone is replayed with its history too."""
    run, violation = find(runs, contract_violation_id)
    if (run.target == "sample") != sample:
        raise TargetError(f"The run tested the {run.target} target; replay it there.")
    pinned = pinned_loopback(base_url, resolve(urlsplit(base_url).hostname or ""))
    document = runs.document(run.contract_sha256)
    if document is None:  # the foreign key makes this unreachable on PostgreSQL
        raise ReplayError(f"The Contract {run.contract_sha256} is not stored.")
    results = replay_results(engine, document, pinned, run.settings, violation)
    with_history = None
    if fresh is not None and results.count("reproduced") < REPLAYS:
        with_history = history_results(
            engine, document, run.settings, violation, runs.journal(run.id), fresh
        )
    report = ReplayReport(
        contract_violation_id=contract_violation_id,
        contract_run_id=run.id,
        results=results,
        history_results=with_history,
    )
    logger.info(
        "Violation %s replayed",
        contract_violation_id,
        extra={
            "event": events.CONTRACT_VIOLATION_REPLAYED,
            "contract_violation_id": str(contract_violation_id),
            "contract_run_id": str(run.id),
            "reproduced": report.reproduced,
            "reproduced_with_history": None
            if with_history is None
            else with_history.count("reproduced"),
            "replays": len(results),
        },
    )
    return report
