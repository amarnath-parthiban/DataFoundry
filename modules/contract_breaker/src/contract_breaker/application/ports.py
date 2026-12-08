"""The port the engine plugs into (ADR 0017) and the records a run produces."""

from collections.abc import Sequence
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from contract_breaker.domain.violation import Violation


class RunSettings(BaseModel):
    """What the engine is allowed to do (ticket 310)."""

    model_config = ConfigDict(frozen=True)

    seed: int
    destructive: bool  # POST, PUT, PATCH and DELETE are sent; only to the sample service
    max_requests: int | None  # enforced as max_time_s at rate_per_s
    max_time_s: float | None
    rate_per_s: float | None
    auth_header_env: str | None  # the environment variable holding the Authorization header
    filtered_headers: tuple[str, ...] = ()  # removed from records, besides the credential ones


class EngineReport(BaseModel):
    """What one engine run found, credentials already removed; Violations not yet deduplicated."""

    model_config = ConfigDict(frozen=True)

    engine_version: str
    stop_reason: str
    requests: int
    elapsed_s: float
    violations: tuple[Violation, ...]


class ContractEngine(Protocol):
    def run(self, spec: str, base_url: str, settings: RunSettings) -> EngineReport:
        """Test the service at `base_url` against the OpenAPI document at `spec` (a path or
        a URL already checked by the caller)."""
        ...


class Resolver(Protocol):
    def __call__(self, host: str) -> Sequence[str]:
        """Every address `host` resolves to."""
        ...


class ContractRun(BaseModel):
    """One test of a service against its contract (ticket 309)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    trace_id: str
    started_at: datetime
    spec: str
    target: Literal["sample", "local"]
    base_url: str
    defects: tuple[str, ...]  # the sample's switches turned on; empty for a local target
    settings: RunSettings
    engine_version: str
    cut_short: bool  # stopped by a budget before every phase finished
    requests: int
    elapsed_s: float
    violations: tuple[Violation, ...]
