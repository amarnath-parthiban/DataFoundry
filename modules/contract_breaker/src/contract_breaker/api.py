"""ContractBreaker's public interface. Nothing outside the module imports anything else."""

from collections.abc import Sequence

from contract_breaker.application.ports import ContractRun, RunSettings
from contract_breaker.application.run import (
    MAX_REQUESTS,
    MAX_TIME_S,
    RATE_PER_S,
    local_settings,
    run_contract,
    sample_settings,
)
from contract_breaker.domain.target import TargetError
from contract_breaker.domain.violation import RecordedRequest, ResponseSummary, Violation
from contract_breaker.evaluation.sample_service import DEFECTS, SPEC_PATH, create_app, serve
from contract_breaker.infrastructure.network import resolve
from contract_breaker.infrastructure.schemathesis_cli import EngineError, SchemathesisCli

__all__ = [
    "DEFECTS",
    "MAX_REQUESTS",
    "MAX_TIME_S",
    "RATE_PER_S",
    "ContractRun",
    "EngineError",
    "RecordedRequest",
    "ResponseSummary",
    "RunSettings",
    "TargetError",
    "Violation",
    "run",
]


def run(
    target: str,
    *,
    trace_id: str,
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
    """Test `target` against its OpenAPI document. `sample` starts the shipped sample service
    with `defects` on and sends every method; any other target is a URL on this machine, needs
    `allow_local`, gets safe methods only and the budgets of ticket 310."""
    if target == "sample":
        with serve(create_app(frozenset(defects))) as base_url:
            return run_contract(
                SchemathesisCli(),
                spec or str(SPEC_PATH),
                base_url,
                sample_settings(seed=seed),
                resolve=resolve,
                trace_id=trace_id,
                defects=tuple(sorted(set(defects))),
                sample=True,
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
        trace_id=trace_id,
    )
