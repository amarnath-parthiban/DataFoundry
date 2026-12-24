"""Run a contract test against an allowed target (tickets 303, 309, 310)."""

import hashlib
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import uuid4

from contract_breaker.application import events
from contract_breaker.application.ports import (
    ContractEngine,
    ContractRun,
    ContractRunRepository,
    FreshService,
    Resolver,
    RunSettings,
    SpecReader,
)
from contract_breaker.application.replay import (
    history_results,
    replay_results,
    shortest_history,
)
from contract_breaker.domain.target import TargetError, pinned_loopback
from contract_breaker.domain.violation import (
    REPLAYS,
    JournalEntry,
    Violation,
    distinct,
    violation_id,
)

logger = logging.getLogger(__name__)

# Ticket 310's defaults for a user's service: 1,000 requests or 5 minutes, 10 requests a second.
MAX_REQUESTS = 1_000
MAX_TIME_S = 300.0
RATE_PER_S = 10.0
# The sample service's invariant (ticket 303, class 6): every book's author can be fetched.
SAMPLE_INVARIANT = "/books author_id /authors/{author_id}"


def local_settings(
    *,
    seed: int,
    max_requests: int = MAX_REQUESTS,
    max_time_s: float = MAX_TIME_S,
    rate_per_s: float = RATE_PER_S,
    auth_header_env: str | None = None,
    filtered_headers: tuple[str, ...] = (),
) -> RunSettings:
    """Safe methods only, inside the budget. At `rate_per_s`, stopping at
    `max_requests / rate_per_s` seconds sends at most `max_requests` requests."""
    if min(max_requests, max_time_s, rate_per_s) <= 0:
        raise ValueError("Budgets and the rate must be positive.")
    return RunSettings(
        seed=seed,
        destructive=False,
        max_requests=max_requests,
        max_time_s=min(max_time_s, max_requests / rate_per_s),
        rate_per_s=rate_per_s,
        auth_header_env=auth_header_env,
        filtered_headers=filtered_headers,
    )


def sample_settings(*, seed: int) -> RunSettings:
    """Every method and no budget: the sample's state is its own (ticket 308). It declares the
    sample's invariant: a book's author exists."""
    return RunSettings(
        seed=seed,
        destructive=True,
        max_requests=None,
        max_time_s=None,
        rate_per_s=None,
        auth_header_env=None,
        invariant=SAMPLE_INVARIANT,
    )


def run_contract(
    engine: ContractEngine,
    spec: str,
    base_url: str,
    settings: RunSettings,
    *,
    resolve: Resolver,
    read_spec: SpecReader,
    runs: ContractRunRepository,
    trace_id: str,
    code_commit: str | None = None,
    defects: tuple[str, ...] = (),
    sample: bool = False,
    fresh: FreshService | None = None,
    shorten: bool = True,
) -> ContractRun:
    """Test the service at `base_url`, which must be on this machine, and store the run.
    Destructive methods go only to the sample service (rule 9). With `fresh`, a Violation that
    does not reproduce every time alone is replayed with its history too, and its shortest
    history is searched for unless `shorten` is off."""
    if fresh is not None and not sample:
        raise ValueError("Only the sample service can be started afresh.")
    if settings.destructive and not sample:
        raise TargetError("POST, PUT, PATCH and DELETE are sent only to the sample service.")
    pinned = _pinned(base_url, resolve)
    if urlsplit(spec).scheme in ("http", "https"):  # else a file, C:\ included
        spec = _pinned(spec, resolve)
    document = read_spec(spec)
    run_id = uuid4()
    started_at = datetime.now(UTC)
    log = {"contract_run_id": str(run_id)}
    logger.info(
        "Contract run %s started",
        run_id,
        extra={"event": events.CONTRACT_RUN_STARTED, **log},
    )
    report = engine.run(document, pinned, settings)
    run = ContractRun(
        id=run_id,
        trace_id=trace_id,
        started_at=started_at,
        spec=spec,
        contract_sha256=hashlib.sha256(document.encode()).hexdigest(),
        target="sample" if sample else "local",
        base_url=pinned,
        defects=defects,
        settings=settings,
        engine_version=report.engine_version,
        code_commit=code_commit,
        cut_short=report.stop_reason != "completed",
        requests=report.requests,
        elapsed_s=report.elapsed_s,
        violations=tuple(
            _replayed(engine, document, pinned, settings, violation, report.journal, fresh, shorten)
            for violation in distinct(report.violations)
        ),
        dropped=report.dropped,
        journal_truncated=report.journal_truncated,
        reports=report.reports,
    )
    runs.add(run, document, report.journal)
    for violation in run.violations:
        recorded = violation_id(run_id, violation)
        logger.info(
            "Violation %s recorded",
            recorded,
            extra={
                "event": events.CONTRACT_VIOLATION_RECORDED,
                "contract_violation_id": str(recorded),
                "replays_failed": violation.replays_failed,
                "replays_failed_with_history": violation.replays_failed_with_history,
                "shortest_history": None
                if violation.shortest_history is None
                else len(violation.shortest_history),
                **log,
            },
        )
    logger.info(
        "Contract run %s completed",
        run_id,
        extra={
            "event": events.CONTRACT_RUN_COMPLETED,
            "violations": len(run.violations),
            "requests": run.requests,
            "cut_short": run.cut_short,
            "dropped": run.dropped,
            "duration_ms": round(run.elapsed_s * 1000),
            **log,
        },
    )
    return run


def _replayed(
    engine: ContractEngine,
    document: str,
    base_url: str,
    settings: RunSettings,
    violation: Violation,
    journal: Sequence[JournalEntry],
    fresh: FreshService | None,
    shorten: bool,
) -> Violation:
    """Replayed against the same service right after the run (ticket 303). A reproduction
    that needed state other scenarios made and later removed shows as not reproduced, so with
    `fresh` it is tried again with that state (roadmap item S2.2), and when that works
    every time, the earlier requests it needs are searched for (S2.3)."""
    if violation.engine_replay is None:
        return violation
    results = replay_results(engine, document, base_url, settings, violation)
    failed = results.count("reproduced")
    with_history = shortest = None
    if fresh is not None and failed < REPLAYS:
        with_history = history_results(engine, document, settings, violation, journal, fresh)
        if shorten and with_history == ("reproduced",) * REPLAYS:
            shortest = shortest_history(engine, document, settings, violation, journal, fresh)
    return violation.model_copy(
        update={
            "replays_failed": failed,
            "replays_failed_with_history": None
            if with_history is None
            else with_history.count("reproduced"),
            "shortest_history": shortest,
        }
    )


def _pinned(url: str, resolve: Resolver) -> str:
    host = urlsplit(url).hostname
    if not host:
        raise TargetError(f"Not an http(s) URL: {url!r}")
    return pinned_loopback(url, resolve(host))
