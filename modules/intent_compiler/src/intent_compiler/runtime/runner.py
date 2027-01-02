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
from pathlib import Path
from typing import Literal

import duckdb

import source_access
from intent_compiler.compiler.plan import Plan
from intent_compiler.ir.model import Check, Export, Report
from intent_compiler.runtime.outcome import (
    FailureClass,
    Limits,
    Outcome,
    ReportRenderer,
    Source,
    StepTiming,
)

# The rows a `report` page shows; it states how many there are in all.
REPORT_ROWS = 1_000
_WIDER_THAN_BIGINT = frozenset({"HUGEINT", "UHUGEINT", "UBIGINT"})


class _FailedError(Exception):
    def __init__(self, failure: FailureClass, step: str, message: str, **detail: object) -> None:
        super().__init__(message)
        self.failure = failure
        self.step = step
        self.detail = detail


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
    published: list[Path] = []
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
            preview = tuple(connection.execute(plan.result_sql).fetchmany(preview_rows))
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
                elif step.format == "parquet":
                    relation.write_parquet(str(partial / "data.parquet"))
                else:
                    _write_database(connection, sql, step.format, partial)
                exports.append(out / step.folder)
            else:
                reports.mkdir(exist_ok=True)
                shown = connection.execute(sql).fetchmany(REPORT_ROWS)
                page = render_report(step.title, relation.columns, shown, rows)
                (reports / f"{step.name}.html").write_text(page, encoding="utf-8")
            timings.append(StepTiming(step.name, _since(started), rows))
        timer.cancel()
        # Every Step succeeded: publish. A rename within a folder is atomic.
        for partial, final in zip(partials, exports, strict=True):
            partial.rename(final)
            published.append(final)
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
        _discard(connection, partials, run_folder)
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
        _discard(connection, partials, run_folder)
        return _failure("timeout", current, timings, error)
    except duckdb.OutOfMemoryException as error:
        _discard(connection, partials, run_folder)
        return _failure("memory_limit", current, timings, error)
    except duckdb.Error as error:
        _discard(connection, partials, run_folder)
        return _failure("engine_error", current, timings, error)
    except OSError as error:
        # Such as an export folder made by someone else since the caller's check. What this
        # run has published goes too, so a failed run never leaves half of its exports.
        _discard(connection, [*partials, *published], run_folder)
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
    # `fetchall` ends the result: DuckDB refuses a relation's query while one is still open.
    ((broke, count),) = connection.execute(sql).fetchall()
    return bool(broke), int(count)


def _count(connection: duckdb.DuckDBPyConnection, step: str) -> int:
    ((count,),) = connection.execute(f"SELECT count(*) FROM {_quote(step)}").fetchall()  # noqa: S608 - quoted
    return int(count)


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


def _write_database(
    connection: duckdb.DuckDBPyConnection,
    sql: str,
    kind: Literal["duckdb", "sqlite"],
    folder: Path,
) -> None:
    """An ExportDatabase: the query's rows as the one table `data` of a new file in `folder`,
    which is this run's own and empty (ticket 414)."""
    relation = connection.sql(sql)
    columns = [_quote(name) for name in relation.columns]
    if kind == "sqlite":
        source_access.load_extension(connection, "sqlite")
        # DuckDB sums whole numbers as HUGEINT. It would store that, and any other type wider
        # than BIGINT, in SQLite as text, which sorts "10" before "9". A number too large for
        # BIGINT fails the run.
        columns = [
            f"CAST({name} AS BIGINT) AS {name}" if str(kept) in _WIDER_THAN_BIGINT else name
            for name, kept in zip(columns, relation.types, strict=True)
        ]
    file = source_access.literal(str(folder / f"data.{kind}"))
    connection.execute(f"ATTACH {file} AS export_database (TYPE {kind})")
    try:
        # Not `relation.create`: with this name it raises nothing and writes nothing here.
        connection.execute(
            f"CREATE TABLE export_database.main.data AS SELECT {', '.join(columns)} FROM ({sql})"  # noqa: S608 - quoted names, the compiler's SQL
        )
    finally:
        # Windows cannot rename the folder of a file that is still open.
        connection.execute("DETACH export_database")


def _discard(connection: duckdb.DuckDBPyConnection, folders: list[Path], run_folder: Path) -> None:
    connection.close()  # Windows cannot delete a file that is still open
    for folder in folders:
        shutil.rmtree(folder, ignore_errors=True)
    shutil.rmtree(run_folder / ".reports.partial", ignore_errors=True)
    (run_folder / "result.parquet").unlink(missing_ok=True)


def _since(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _int(value: object) -> int | None:
    return value if isinstance(value, int) else None
