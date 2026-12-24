"""The port the engine plugs into (ADR 0017) and the records a run produces."""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from contract_breaker.domain.violation import JournalEntry, Violation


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
    # Ticket 303's declared invariant, `<collection path> <field> <resource path>`, checked
    # after each DELETE; None declares none.
    invariant: str | None = None
    # False runs plain Schemathesis, without ContractBreaker's own checks: ticket 308's baseline.
    own_checks: bool = True


# Ticket 303's regression test and CI report, as the engine wrote them.
ReportFormat = Literal["junit", "pytest"]


class EngineReport(BaseModel):
    """What one engine run found, credentials already removed; Violations not yet deduplicated."""

    model_config = ConfigDict(frozen=True)

    engine_version: str
    stop_reason: str
    requests: int
    elapsed_s: float
    violations: tuple[Violation, ...]
    # Every request sent, in order, up to the journal's size limits; `journal_truncated`
    # when a limit cut it, so what is kept can still be replayed from the start.
    journal: tuple[JournalEntry, ...] = ()
    journal_truncated: bool = False
    dropped: int = 0  # failures reported without the request or response behind them
    # The credential blanked; response bodies kept, the one place they are (ticket 309).
    reports: dict[ReportFormat, str] = {}


# reproduced: the check failed again; not_reproduced: it passed; inconclusive: the replay
# could not decide, such as a value it could not take from an earlier response.
ReplayResult = Literal["reproduced", "not_reproduced", "inconclusive"]


class ContractEngine(Protocol):
    def run(self, document: str, base_url: str, settings: RunSettings) -> EngineReport:
        """Test the service at `base_url` against `document`, the OpenAPI text, so the
        Contract stored is the one tested."""
        ...

    def replay(
        self,
        document: str,
        base_url: str,
        settings: RunSettings,
        engine_replay: str,
        history: Sequence[JournalEntry] = (),
        *,
        exact: bool = True,
    ) -> ReplayResult:
        """Send a Violation's reproduction to `base_url` once more and run its check again.
        `history` is sent first; inconclusive when an answer to it is not the recorded one,
        since the service is then not in the state the run had made. Not `exact` lets the
        answers differ, as they do when `history` is only a part of the run's."""
        ...


# Starts the tested service anew, with none of the run's state, for the block; yields its URL.
FreshService = Callable[[], AbstractContextManager[str]]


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
    # The Git commit of the code that made this, with "-dirty" after it when that code had
    # uncommitted changes. None outside a checkout, and in records from before it was kept.
    code_commit: str | None = None
    cut_short: bool  # stopped by a budget before every phase finished
    requests: int
    elapsed_s: float
    violations: tuple[Violation, ...]
    # As in EngineReport; None in runs from before the journal. The journal itself is read
    # with `ContractRunRepository.journal`.
    dropped: int | None = None
    journal_truncated: bool | None = None
    reports: dict[ReportFormat, str] = {}  # as in EngineReport


class ContractRunSummary(BaseModel):
    """A ContractRun as a list shows it: its Violations only counted, its reports not read."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    started_at: datetime
    spec: str
    target: Literal["sample", "local"]
    base_url: str
    engine_version: str
    code_commit: str | None = None
    cut_short: bool
    requests: int
    violations: int


Decision = Literal["accept", "reject"]


class ContractVerdict(BaseModel):
    """A person's decision on a Violation: accept says the service is wrong, so it is a defect;
    reject says the Contract or the check is. It never changes the Violation (rule 10), and the
    latest Verdict on a Violation counts."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)  # a note stays out of logs

    id: UUID
    contract_violation_id: UUID
    decision: Decision
    note: str | None
    decided_by: str
    decided_at: datetime


class ContractRunRepository(Protocol):
    """Stored ContractRuns and the Contracts they tested; no update or delete (rule 10)."""

    def add(self, run: ContractRun, document: str, journal: Sequence[JournalEntry] = ()) -> None:
        """Store `run`, its Violations and journal, and `document` unless its Contract is
        stored."""
        ...

    def journal(self, run_id: UUID) -> tuple[JournalEntry, ...]:
        """The run's requests in order; empty for a run from before the journal."""
        ...

    def get(self, run_id: UUID) -> ContractRun | None: ...

    def list(self) -> tuple[ContractRunSummary, ...]:
        """Every run, newest first."""
        ...

    def run_of(self, violation_id: UUID) -> ContractRun | None:
        """The run that holds the Violation with this ID."""
        ...

    def document(self, sha256: str) -> str | None:
        """The Contract's text."""
        ...

    def add_verdict(self, verdict: ContractVerdict) -> None: ...

    def verdicts(self, run_id: UUID) -> tuple[ContractVerdict, ...]:
        """The Verdicts on the run's Violations, oldest first."""
        ...
