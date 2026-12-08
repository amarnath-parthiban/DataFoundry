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


# reproduced: the check failed again; not_reproduced: it passed; inconclusive: the replay
# could not decide, such as a value it could not take from an earlier response.
ReplayResult = Literal["reproduced", "not_reproduced", "inconclusive"]


class ContractEngine(Protocol):
    def run(self, document: str, base_url: str, settings: RunSettings) -> EngineReport:
        """Test the service at `base_url` against `document`, the OpenAPI text, so the
        Contract stored is the one tested."""
        ...

    def replay(
        self, document: str, base_url: str, settings: RunSettings, engine_replay: str
    ) -> ReplayResult:
        """Send a Violation's reproduction to `base_url` once more and run its check again."""
        ...


class Resolver(Protocol):
    def __call__(self, host: str) -> Sequence[str]:
        """Every address `host` resolves to."""
        ...


class SpecReader(Protocol):
    def __call__(self, location: str) -> str:
        """The OpenAPI text at `location`: a file, or a URL already pinned to loopback."""
        ...


class ContractRun(BaseModel):
    """One test of a service against its contract (ticket 309)."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    trace_id: str
    started_at: datetime
    spec: str  # where the Contract was read from
    contract_sha256: str  # the Contract tested: the SHA-256 of its text
    target: Literal["sample", "local"]
    base_url: str
    defects: tuple[str, ...]  # the sample's switches turned on; empty for a local target
    settings: RunSettings
    engine_version: str
    cut_short: bool  # stopped by a budget before every phase finished
    requests: int
    elapsed_s: float
    violations: tuple[Violation, ...]


class ContractRunRepository(Protocol):
    """Stored ContractRuns and the Contracts they tested; no update or delete (rule 10)."""

    def add(self, run: ContractRun, document: str) -> None:
        """Store `run`, its Violations, and `document` unless its Contract is stored."""
        ...

    def get(self, run_id: UUID) -> ContractRun | None: ...

    def run_of(self, violation_id: UUID) -> ContractRun | None:
        """The run that holds the Violation with this ID."""
        ...

    def document(self, sha256: str) -> str | None:
        """The Contract's text."""
        ...
