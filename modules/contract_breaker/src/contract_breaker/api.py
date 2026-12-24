"""ContractBreaker's public interface. Nothing outside the module imports anything else."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import create_engine

from contract_breaker.application.ports import (
    ContractRun,
    ContractRunRepository,
    ContractRunSummary,
    ContractVerdict,
    Decision,
    FreshService,
    RunSettings,
)
from contract_breaker.application.replay import ReplayError, ReplayReport, find, replay_violation
from contract_breaker.application.report import ContractRunReport, build_report
from contract_breaker.application.run import (
    MAX_REQUESTS,
    MAX_TIME_S,
    RATE_PER_S,
    local_settings,
    run_contract,
    sample_settings,
)
from contract_breaker.application.verdict import record_verdict
from contract_breaker.domain.target import TargetError
from contract_breaker.domain.violation import (
    REPLAYS,
    JournalEntry,
    RecordedRequest,
    ResponseSummary,
    Violation,
    counts,
    outcome,
    violation_id,
)
from contract_breaker.evaluation.benchmark import Evaluation, evaluate, write_evaluation
from contract_breaker.evaluation.sample_service import DEFECTS, SPEC_PATH, create_app, serve
from contract_breaker.infrastructure.network import resolve
from contract_breaker.infrastructure.report import write_run_report
from contract_breaker.infrastructure.repositories import (
    InMemoryContractRunRepository,
    PostgresContractRunRepository,
)
from contract_breaker.infrastructure.schemathesis_cli import EngineError, SchemathesisCli
from contract_breaker.infrastructure.spec import SpecError, read_spec
from contract_breaker.infrastructure.tables import metadata

__all__ = [
    "DEFECTS",
    "MAX_REQUESTS",
    "MAX_TIME_S",
    "RATE_PER_S",
    "REPLAYS",
    "ContractRun",
    "ContractRunReport",
    "ContractRunRepository",
    "ContractRunSummary",
    "ContractVerdict",
    "Decision",
    "EngineError",
    "Evaluation",
    "JournalEntry",
    "RecordedRequest",
    "ReplayError",
    "ReplayReport",
    "ResponseSummary",
    "RunSettings",
    "SpecError",
    "TargetError",
    "Violation",
    "build_report",
    "connect",
    "counts",
    "evaluate",
    "get_run",
    "in_memory",
    "list_runs",
    "metadata",
    "outcome",
    "record_verdict",
    "replay",
    "run",
    "violation_id",
    "write_evaluation",
    "write_run_report",
]


def connect(database_url: str) -> ContractRunRepository:
    """ContractBreaker's state in the PostgreSQL app database at `database_url`."""
    # A failed statement's error, which the CLI logs, must not quote a Verdict's note or name.
    return PostgresContractRunRepository(create_engine(database_url, hide_parameters=True))


def in_memory() -> ContractRunRepository:
    """ContractBreaker's state in memory, for evaluation and tests."""
    return InMemoryContractRunRepository()


def list_runs(runs: ContractRunRepository) -> tuple[ContractRunSummary, ...]:
    """Every stored ContractRun, newest first."""
    return runs.list()


def get_run(runs: ContractRunRepository, run_id: UUID) -> ContractRun:
    found = runs.get(run_id)
    if found is None:
        raise LookupError(f"No ContractRun {run_id}.")
    return found


def _fresh_sample(defects: Sequence[str]) -> FreshService:
    return lambda: serve(create_app(frozenset(defects)))


def replay(
    runs: ContractRunRepository, contract_violation_id: UUID, *, allow_local: bool = False
) -> ReplayReport:
    """Send a stored Violation's reproduction REPLAYS times and run its check again. A sample
    run's Violation goes to a fresh sample service with the run's defects on, and again after
    the run's earlier requests if it does not reproduce every time alone; a local run's to
    its service, which needs `allow_local` and gets safe methods only (ticket 310)."""
    run_, _ = find(runs, contract_violation_id)
    if run_.target == "sample":
        fresh = _fresh_sample(run_.defects)
        with fresh() as base_url:
            return replay_violation(
                SchemathesisCli(),
                runs,
                contract_violation_id,
                base_url,
                resolve=resolve,
                sample=True,
                fresh=fresh,
            )
    if not allow_local:
        raise TargetError("Replaying to a service by URL needs --allow-local.")
    return replay_violation(
        SchemathesisCli(), runs, contract_violation_id, run_.base_url, resolve=resolve, sample=False
    )


def run(
    runs: ContractRunRepository,
    target: str,
    *,
    trace_id: str,
    code_commit: str | None = None,
    spec: str | None = None,
    allow_local: bool = False,
    defects: Sequence[str] = (),
    seed: int = 0,
    max_requests: int = MAX_REQUESTS,
    max_time_s: float = MAX_TIME_S,
    rate_per_s: float = RATE_PER_S,
    auth_header_env: str | None = None,
    filtered_headers: Sequence[str] = (),
) -> ContractRun:
    """Test `target` against its OpenAPI document and store the run in `runs`. `sample`
    starts the shipped sample service with `defects` on and sends every method; any other
    target is a URL on this machine, needs `allow_local`, gets safe methods only and the
    budgets of ticket 310."""
    if target == "sample":
        fresh = _fresh_sample(defects)
        with fresh() as base_url:
            return run_contract(
                SchemathesisCli(),
                spec or str(SPEC_PATH),
                base_url,
                sample_settings(seed=seed),
                resolve=resolve,
                read_spec=read_spec,
                runs=runs,
                trace_id=trace_id,
                code_commit=code_commit,
                defects=tuple(sorted(set(defects))),
                sample=True,
                fresh=fresh,
            )
    if defects:
        raise ValueError("Defects are switches of the sample service only.")
    if not allow_local:
        raise TargetError(
            "Testing a service by URL needs --allow-local; it must run on this machine."
        )
    if spec is None:
        raise ValueError("A service by URL needs --spec, its OpenAPI document.")
    return run_contract(
        SchemathesisCli(),
        spec,
        target,
        local_settings(
            seed=seed,
            max_requests=max_requests,
            max_time_s=max_time_s,
            rate_per_s=rate_per_s,
            auth_header_env=auth_header_env,
            filtered_headers=tuple(filtered_headers),
        ),
        resolve=resolve,
        read_spec=read_spec,
        runs=runs,
        trace_id=trace_id,
        code_commit=code_commit,
    )
