"""The use cases' ports: storage, and the sources Schema Archaeologist has registered."""

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from intent_compiler.application.records import (
    Approval,
    IntentRecord,
    ModelInvocation,
    PlanAttempt,
    PlanRun,
    PlanRunEvent,
)
from intent_compiler.runtime.outcome import Source
from intent_compiler.validation.catalog import Catalog


class IntentStore(Protocol):
    """Append-only: nothing stored is ever changed (rule 10)."""

    def add_intent(self, record: IntentRecord) -> None: ...

    def intent(self, intent_id: UUID) -> IntentRecord | None: ...

    def add_attempt(self, attempt: PlanAttempt) -> None: ...

    def attempt(self, plan_id: UUID) -> PlanAttempt | None: ...

    def attempts(self) -> tuple[PlanAttempt, ...]:
        """Newest first (issue #189)."""
        ...

    def add_approval(self, approval: Approval) -> None: ...

    def approvals(self, plan_id: UUID) -> tuple[Approval, ...]:
        """Oldest first."""
        ...

    def add_invocation(self, invocation: ModelInvocation) -> None: ...

    def add_run(self, run: PlanRun, events: Sequence[PlanRunEvent]) -> None: ...

    def run(self, run_id: UUID) -> PlanRun | None: ...

    def runs(self) -> tuple[PlanRun, ...]:
        """Newest first (issue #189)."""
        ...

    def events(self, run_id: UUID) -> tuple[PlanRunEvent, ...]:
        """In order."""
        ...


class Sources(Catalog, Protocol):
    """The Catalog, plus what a run needs: where to attach a source, and its tables' current
    structure, read again at run time rather than from the snapshot (ticket 407)."""

    def connection(self, name: str, password: str | None) -> Source: ...

    def current_structure(self, name: str, password: str | None) -> dict[str, str]:
        """Each table's qualified name to the hash of its current structure."""
        ...
