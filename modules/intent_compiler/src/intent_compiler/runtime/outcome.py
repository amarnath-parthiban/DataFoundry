"""What a run is given and what it returns, apart from the runner, so the use cases that call it
need not import DuckDB (ticket 408)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from intent_compiler.compiler.plan import Plan

FailureClass = Literal[
    "check_failed", "engine_error", "timeout", "memory_limit", "row_limit", "source_changed"
]
# Renders a report page: its title, column names, rows and the row count in all.
ReportRenderer = Callable[[str, Sequence[str], Sequence[tuple[object, ...]], int], str]


@dataclass(frozen=True)
class Limits:
    memory_limit: str = "1GB"
    timeout_s: float = 60.0
    max_rows: int = 1_000_000


@dataclass(frozen=True)
class Source:
    """Where to attach the source: its kind, URL without a password, and the password."""

    kind: str
    url: str
    password: str | None


@dataclass(frozen=True)
class StepTiming:
    step: str
    duration_ms: int
    rows: int | None


@dataclass(frozen=True)
class Outcome:
    succeeded: bool
    steps: tuple[StepTiming, ...] = ()
    failed_step: str | None = None
    failure_class: FailureClass | None = None
    # For a broken check: its rule and the count behind it (ticket 407).
    check_rule: str | None = None
    check_count: int | None = None
    # Printed for the person, never stored: DuckDB's message can quote a value.
    message: str | None = None
    result_columns: tuple[str, ...] = ()
    result_rows: int | None = None
    result_sha256: str | None = None
    preview: tuple[tuple[object, ...], ...] = ()
    exports: tuple[Path, ...] = ()


class Runner(Protocol):
    def __call__(
        self,
        plan: Plan,
        source: Source,
        run_folder: Path,
        *,
        out: Path | None,
        limits: Limits,
        render_report: ReportRenderer,
        preview_rows: int = 10,
    ) -> Outcome: ...
