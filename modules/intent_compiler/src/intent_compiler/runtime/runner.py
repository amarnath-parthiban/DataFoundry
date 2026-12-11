"""Runs a Plan on an in-memory DuckDB with the source attached read-only (ticket 407).

Steps run in order, each as a temporary table of the run. A check counts what broke it and
stops the run if anything did. Sinks run last, into hidden `.<name>.partial` folders renamed
into place only once every Step has succeeded, so nothing partial is published. The first
failure stops the run with its class; DuckDB's own message is returned for the person to read
but is never stored, because it can quote a value.
"""

import hashlib
import shutil
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import duckdb

import source_access
from intent_compiler.compiler.plan import Plan
from intent_compiler.ir.model import Check, Export, Report

FailureClass = Literal[
    "check_failed", "engine_error", "timeout", "memory_limit", "row_limit", "source_changed"
]
# The rows a `report` page shows; it states how many there are in all.
REPORT_ROWS = 1_000
# Renders a report page: its title, column names, rows and the row count in all.
ReportRenderer = Callable[[str, Sequence[str], Sequence[tuple[object, ...]], int], str]


@dataclass(frozen=True)
class Limits:
    memory_limit: str = "1GB"
    timeout_s: float = 60.0
    max_rows: int = 1_000_000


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
    # Printed for the person, never stored.
    message: str | None = None
    result_columns: tuple[str, ...] = ()
    result_rows: int | None = None
    result_sha256: str | None = None
    preview: tuple[tuple[object, ...], ...] = ()
    exports: tuple[Path, ...] = field(default=())


class _FailedError(Exception):
    def __init__(self, failure: FailureClass, step: str, message: str, **detail: object) -> None:
        super().__init__(message)
        self.failure = failure
        self.step = step
        self.detail = detail


@dataclass(frozen=True)
class Source:
    kind: str
    url: str
    password: str | None


def run_plan(
    plan: Plan,
    source: Source,
    run_folder: Path,
    *,
    out: Path | None,
    limits: Limits,
    render_report: ReportRenderer,
    preview_rows: int = 10,
) -> Outcome:
    """Run `plan`; the result goes to `run_folder/result.parquet`, reports to
    `run_folder/reports/` and exports to new folders under `out`. Checks that every export
    folder is new must be done by the caller first (ticket 406)."""
    run_folder.mkdir(parents=True, exist_ok=False)
    connection = duckdb.connect(
        ":memory:",
        config={
            "threads": 1,  # float sums and averages added in one order (ticket 407)
            "memory_limit": limits.memory_limit,
            "default_null_order": "nulls_last",
            # No spilling: an in-memory database would spill to `.tmp` in the working folder,
            # outside the run's own; without it the memory limit is a limit.
            "temp_directory": "",
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
        },
    )
    # The timer interrupts a running query; the deadline catches one that fires between two.
    timer = threading.Timer(limits.timeout_s, connection.interrupt)
    deadline = time.monotonic() + limits.timeout_s
    partials: list[Path] = []
    timings: list[StepTiming] = []
    current = "attach"
    try:
        timer.start()
        source_access.attach_read_only(connection, source.kind, source.url, source.password)
        sinks = []
        for step, compiled in zip(plan.intent.steps, plan.steps, strict=True):
            current = step.name
            _in_time(deadline, current)
            started = time.perf_counter()
            if isinstance(step, Export | Report):
                sinks.append((step, compiled.sql))
                continue
            rows: int | None = None
            if isinstance(step, Check):
                broke, count = _one_row(connection, compiled.sql)
                if broke:
                    message = f"The {step.rule} check broke: {count} rows."
                    raise _FailedError(
                        "check_failed", step.name, message, check_rule=step.rule, check_count=count
                    )
                connection.execute(
                    f"CREATE TEMP VIEW {_quote(step.name)} AS SELECT * FROM {_quote(step.input)}"  # noqa: S608 - names quoted
                )
            else:
                connection.execute(f"CREATE TEMP TABLE {_quote(step.name)} AS {compiled.sql}")
                rows = _count(connection, step.name)
            timings.append(StepTiming(step.name, _since(started), rows))
        result_columns: tuple[str, ...] = ()
        result_rows = None
        result_sha = None
        preview: tuple[tuple[object, ...], ...] = ()
        if plan.result_step is not None and plan.result_sql is not None:
            current = plan.result_step
            _in_time(deadline, current)
            result_rows = _count(connection, plan.result_step)
            _within(result_rows, limits, current)
            relation = connection.sql(plan.result_sql)
            result_columns = tuple(relation.columns)
            relation.write_parquet(str(run_folder / "result.parquet"))
            result_sha = _csv_sha256(connection, plan.result_sql, run_folder)
            preview = tuple(connection.sql(plan.result_sql).fetchmany(preview_rows))
        exports = []
        reports = run_folder / ".reports.partial"
        for step, sql in sinks:
            current = step.name
            _in_time(deadline, current)
            started = time.perf_counter()
            rows = _count(connection, step.input)
            _within(rows, limits, step.name)
            relation = connection.sql(sql)
            if isinstance(step, Export):
                assert out is not None  # the caller refuses an export without --out
                partial = out / f".{step.folder}.partial"
                partial.mkdir(parents=True)
                partials.append(partial)
                if step.format == "csv":
                    relation.write_csv(str(partial / "data.csv"), header=True)
                else:
                    relation.write_parquet(str(partial / "data.parquet"))
                exports.append(out / step.folder)
            else:
                reports.mkdir(exist_ok=True)
                page = render_report(
                    step.title, relation.columns, relation.fetchmany(REPORT_ROWS), rows
                )
                (reports / f"{step.name}.html").write_text(page, encoding="utf-8")
            timings.append(StepTiming(step.name, _since(started), rows))
        timer.cancel()
        # Every Step succeeded: publish. A rename within a folder is atomic.
        for partial, final in zip(partials, exports, strict=True):
            partial.rename(final)
        if reports.exists():
            reports.rename(run_folder / "reports")
        return Outcome(
            succeeded=True,
            steps=tuple(timings),
            result_columns=result_columns,
            result_rows=result_rows,
            result_sha256=result_sha,
            preview=preview,
            exports=tuple(exports),
        )
    except _FailedError as failed:
        _discard(partials, run_folder)
        return Outcome(
            succeeded=False,
            steps=tuple(timings),
            failed_step=failed.step,
            failure_class=failed.failure,
            check_rule=_text(failed.detail.get("check_rule")),
            check_count=_int(failed.detail.get("check_count")),
            message=str(failed),
        )
    except duckdb.InterruptException as error:
        _discard(partials, run_folder)
        return _failure("timeout", current, timings, error)
    except duckdb.OutOfMemoryException as error:
        _discard(partials, run_folder)
        return _failure("memory_limit", current, timings, error)
    except duckdb.Error as error:
        _discard(partials, run_folder)
        return _failure("engine_error", current, timings, error)
    finally:
        timer.cancel()
        connection.close()


def _failure(
    failure: FailureClass, step: str, timings: list[StepTiming], error: Exception
) -> Outcome:
    return Outcome(
        succeeded=False,
        steps=tuple(timings),
        failed_step=step,
        failure_class=failure,
        message=str(error),
    )


def _quote(name: str) -> str:
    return source_access.identifier(name)


def _one_row(connection: duckdb.DuckDBPyConnection, sql: str) -> tuple[bool, int]:
    row = connection.execute(sql).fetchone()
    assert row is not None
    return bool(row[0]), int(row[1])


def _count(connection: duckdb.DuckDBPyConnection, step: str) -> int:
    row = connection.execute(f"SELECT count(*) FROM {_quote(step)}").fetchone()  # noqa: S608 - quoted
    assert row is not None
    return int(row[0])


def _in_time(deadline: float, step: str) -> None:
    if time.monotonic() > deadline:
        raise _FailedError("timeout", step, "The run took longer than its timeout.")


def _within(rows: int, limits: Limits, step: str) -> None:
    if rows > limits.max_rows:
        message = f"{rows} rows is over the limit of {limits.max_rows}."
        raise _FailedError("row_limit", step, message)


def _csv_sha256(connection: duckdb.DuckDBPyConnection, sql: str, folder: Path) -> str:
    """SHA-256 of the result as DuckDB's CSV, the canonical form runs compare (ticket 407)."""
    scratch = folder / ".result.csv"
    try:
        connection.sql(sql).write_csv(str(scratch), header=True)
        return hashlib.sha256(scratch.read_bytes()).hexdigest()
    finally:
        scratch.unlink(missing_ok=True)


def _discard(partials: list[Path], run_folder: Path) -> None:
    for partial in partials:
        shutil.rmtree(partial, ignore_errors=True)
    shutil.rmtree(run_folder / ".reports.partial", ignore_errors=True)
    (run_folder / "result.parquet").unlink(missing_ok=True)


def _since(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _int(value: object) -> int | None:
    return value if isinstance(value, int) else None
