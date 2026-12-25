"""The simulated pipelines the Failure scenarios run on (tickets 203, 206, 207).

`chinook_daily`, six Jobs over Chinook, run in DuckDB on a simulated clock:

    landing/customers     -> ingest_customers     -> staging.customers ------------.
    landing/tracks        -> ingest_tracks        -> staging.tracks        -.       |
    landing/invoices      -> ingest_invoices      -> staging.invoices      -+-> join_sales
    landing/invoice_lines -> ingest_invoice_lines -> staging.invoice_lines -'       |
                                                       warehouse.sales -> build_revenue_report
                                                                  -> reporting.revenue_by_country

`chinook_marts` (roadmap item S4.3) has another shape: a dimension that three Jobs share, a
fan-out to four marts, and Jobs that are retried once when an attempt fails:

    ingest_tracks -> build_dim_tracks -> warehouse.dim_tracks -+-> build_catalog_summary
                                                               +-> build_genre_sales
    ingest_invoices      -.                                    +-> build_composer_sales
    ingest_invoice_lines -+-> build_fact_sales -> warehouse.fact_sales -> both of these
                                                               and build_customer_activity

Each run lands a daily sample of invoices as CSV batches, runs the Jobs, and writes the
OpenLineage RunEvents they would emit: statistics only, never row values (ticket 209). An
injected failure changes the data or the Job; what happens downstream is whatever the SQL does.
"""

import csv
import hashlib
import math
import random
import sqlite3
import tempfile
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal, Self

import duckdb
from pydantic import BaseModel, ConfigDict, Field

from pipeline_autopsy.anomaly_detection.detectors import FailureClass
from pipeline_autopsy.evaluation.check_step import check_references
from pipeline_autopsy.ingestion.openlineage import (
    BROKEN_REFERENCES,
    RUN_EVENT_SCHEMA,
    RunEvent,
    dump_event,
)
from pipeline_autopsy.reconstruction.workflow import NodeId, dataset_node, job_node

NAMESPACE = "datafoundry.autopsy.chinook"  # the Workflow
WORKFLOW_JOB = "chinook_daily"
MARTS_JOB = "chinook_marts"
LANDING = "file://landing"
WAREHOUSE = "duckdb://autopsy"
PRODUCER = "urn:datafoundry:pipeline-autopsy:simulator:1"
FILES_PER_BATCH = 4
HEALTHY_RUNS = 7
LATE_START_HOURS = 4  # a late_start's delay at magnitude 1
RETRY_DELAY = timedelta(minutes=5)
_EPOCH = datetime(2026, 1, 1, 2, 0, tzinfo=UTC)

# Only the columns the Jobs use: no names, emails or addresses reach the landing files.
_SOURCE = {
    "customers": "SELECT CustomerId, Country, Company, SupportRepId FROM Customer",
    "tracks": "SELECT TrackId, GenreId, Composer, Milliseconds, UnitPrice FROM Track",
    "invoices": "SELECT InvoiceId, CustomerId, InvoiceDate, Total FROM Invoice",
    "invoice_lines": (
        "SELECT InvoiceLineId, InvoiceId, TrackId, UnitPrice, Quantity FROM InvoiceLine"
    ),
}
# The column a schema change renames (magnitude below 0.5) or drops, per landing dataset.
_SCHEMA_COLUMN = {"tracks": "GenreId", "invoices": "CustomerId", "customers": "Country"}
# The id column that picks the affected rows, and the column a failure damages, per Job.
_ROWS = {
    "ingest_customers": ("staging.customers", "CustomerId"),
    "ingest_tracks": ("staging.tracks", "TrackId"),
    "ingest_invoices": ("staging.invoices", "InvoiceId"),
    "ingest_invoice_lines": ("staging.invoice_lines", "InvoiceLineId"),
    "join_sales": ("warehouse.sales", "InvoiceLineId"),
    "build_dim_tracks": ("warehouse.dim_tracks", "TrackId"),
    "build_fact_sales": ("warehouse.fact_sales", "InvoiceLineId"),
}
_NULLED = {
    "ingest_customers": "Country",
    "ingest_tracks": "GenreId",
    "join_sales": "UnitPrice",
    "build_dim_tracks": "GenreId",
    "build_fact_sales": "UnitPrice",
}
_BROKEN = {
    "ingest_invoice_lines": "TrackId",
    "ingest_invoices": "CustomerId",
    "join_sales": "CustomerId",
    "build_fact_sales": "TrackId",
}


class Scenario(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    failure_class: FailureClass
    node: NodeId
    # "late_start": the Job starts hours late and the Jobs downstream, on their schedule, read
    # its output empty, so a symptom deviates before its cause (ticket 211).
    # "partial_retry": the first attempt fails and the retry loses the rows it had taken.
    mode: Literal["late_start", "partial_retry"] | None = None

    def inject(self, magnitude: float, seed: int) -> "Injection":
        return Injection(self.failure_class, self.node, magnitude, seed, self.mode)


class ScenarioManifest(BaseModel):
    """Ground truth, versioned and shipped as package data (ticket 206)."""

    model_config = ConfigDict(frozen=True)

    version: int
    workflow: str = WORKFLOW_JOB
    magnitudes: dict[str, float]
    scenarios: tuple[Scenario, ...]

    def get(self, scenario_id: str) -> Scenario:
        for scenario in self.scenarios:
            if scenario.id == scenario_id:
                return scenario
        raise LookupError(f"No Failure scenario {scenario_id!r}.")

    def magnitude(self, value: str) -> float:
        """A named magnitude (`mild`, `severe`) or a number in (0, 1]."""
        number = self.magnitudes.get(value)
        if number is None:
            try:
                number = float(value)
            except ValueError:
                raise ValueError(
                    f"Magnitude {value!r} is not {', '.join(self.magnitudes)} or a number."
                ) from None
        if not 0 < number <= 1:
            raise ValueError(f"Magnitude {number} is outside (0, 1].")
        return number


_MANIFESTS = {WORKFLOW_JOB: "scenarios.json", MARTS_JOB: "scenarios_marts.json"}


def load_scenarios(workflow: str = WORKFLOW_JOB) -> ScenarioManifest:
    """The Failure scenarios of one simulated pipeline, never pooled with another's."""
    if workflow not in _MANIFESTS:
        raise LookupError(f"No simulated pipeline {workflow!r}: {', '.join(_MANIFESTS)}.")
    path = files("pipeline_autopsy.evaluation") / _MANIFESTS[workflow]
    text = path.read_text(encoding="utf-8")
    return ScenarioManifest.model_validate_json(text)


class Truth(BaseModel):
    """What was injected into the failing run, written beside its events."""

    model_config = ConfigDict(frozen=True)

    manifest_version: int
    scenario: str
    failure_class: FailureClass
    node: NodeId
    magnitude: float = Field(gt=0, le=1)
    seed: int
    healthy_runs: tuple[str, ...]
    failing_run: str
    workflow: str = WORKFLOW_JOB


@dataclass(frozen=True)
class Injection:
    failure_class: FailureClass
    node: NodeId
    magnitude: float
    seed: int
    mode: str | None = None

    def hits(self, job: str) -> bool:
        return self.node == job_node(job)

    def chosen(self, id_column: str) -> str:
        """A SQL predicate that picks about `magnitude` of the rows, the same for the same seed."""
        per_mille = round(self.magnitude * 1000)
        return f"(({id_column} * 2654435761 + {self.seed}) % 1000) < {per_mille}"


Table = tuple[tuple[str, ...], list[tuple[Any, ...]]]


@dataclass(frozen=True)
class Chinook:
    tables: dict[str, Table]
    # What the tables came from: the benchmark, or a SQLite file with its tables (ticket 219).
    name: str = "chinook"

    @classmethod
    def load(cls, path: Path, *, name: str = "chinook") -> Self:
        """Read-only, from the SQLite file `schema_archaeologist.api.prepare_benchmark` gives,
        or any SQLite file with Chinook's tables and columns, such as a Data Mirage copy."""
        if not path.is_file():
            raise FileNotFoundError(f"{path} is not a file.")
        connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            # The file may not be the benchmark: its schema may call no function with side effects.
            connection.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
            connection.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
            tables = {}
            for name_, query in _SOURCE.items():
                try:
                    cursor = connection.execute(f"{query} ORDER BY 1")
                except sqlite3.DatabaseError as error:
                    raise ValueError(
                        f"{path} lacks what the pipeline reads ({query}): {error}"
                    ) from None
                header = tuple(column[0] for column in cursor.description)
                tables[name_] = (header, cursor.fetchall())
        finally:
            connection.close()
        return cls(tables, name)


def simulate(
    chinook: Chinook,
    scenario: Scenario,
    *,
    magnitude: float,
    seed: int,
    out: Path,
    manifest_version: int,
    check_step: bool = False,
    workflow: str = WORKFLOW_JOB,
) -> Truth:
    """Write `healthy-NN.jsonl` for each healthy run, `failing.jsonl` and `truth.json` to `out`."""
    out.mkdir(parents=True, exist_ok=True)
    injection = scenario.inject(magnitude, seed)
    healthy = []
    for day in range(1, HEALTHY_RUNS + 1):
        name = f"healthy-{day:02d}.jsonl"
        events = run_pipeline(chinook, day=day, seed=seed, check_step=check_step, workflow=workflow)
        _write(out / name, events)
        healthy.append(name)
    _write(
        out / "failing.jsonl",
        run_pipeline(
            chinook,
            day=HEALTHY_RUNS + 1,
            seed=seed,
            injection=injection,
            check_step=check_step,
            workflow=workflow,
        ),
    )
    truth = Truth(
        manifest_version=manifest_version,
        scenario=scenario.id,
        failure_class=scenario.failure_class,
        node=scenario.node,
        magnitude=magnitude,
        seed=seed,
        healthy_runs=tuple(healthy),
        failing_run="failing.jsonl",
        workflow=workflow,
    )
    (out / "truth.json").write_text(truth.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return truth


def _write(path: Path, events: list[RunEvent]) -> None:
    path.write_text("".join(dump_event(event) + "\n" for event in events), encoding="utf-8")


def run_pipeline(
    chinook: Chinook,
    *,
    day: int,
    seed: int,
    injection: Injection | None = None,
    check_step: bool = False,
    workflow: str = WORKFLOW_JOB,
) -> list[RunEvent]:
    """One WorkflowRun's events. The same inputs give the same events. `check_step` adds what
    Schema Archaeologist finds in each join's tables (ticket 218) and changes nothing else."""
    # Two pipelines' runs of one day and seed must not share ids.
    key = f"{seed}:{day}" if workflow == WORKFLOW_JOB else f"{workflow}:{seed}:{day}"
    rng = random.Random(key)  # noqa: S311 - simulated noise, not security
    with tempfile.TemporaryDirectory(prefix="autopsy-") as scratch:
        start = _EPOCH + timedelta(days=day)
        pipeline = _PIPELINES[workflow]
        return _Run(chinook, rng, start, injection, Path(scratch), check_step, pipeline).run()


@dataclass(frozen=True)
class _Job:
    name: str
    upstream: tuple[str, ...]
    inputs: tuple[str, ...]  # landing datasets by name, or warehouse tables
    output: str
    sql: str
    orphans: dict[str, str]  # column -> query counting its values with no parent row


_MARTS_INGESTS = ("ingest_tracks", "ingest_invoices", "ingest_invoice_lines")
_JOBS = (
    *(
        _Job(f"ingest_{name}", (), (name,), f"staging.{name}", "", {})
        for name in ("customers", "tracks", "invoices", "invoice_lines")
    ),
    _Job(
        "join_sales",
        ("ingest_tracks", "ingest_invoices", "ingest_invoice_lines"),
        ("staging.invoice_lines", "staging.invoices", "staging.tracks"),
        "warehouse.sales",
        """CREATE TABLE warehouse.sales AS
        SELECT l.InvoiceLineId, l.InvoiceId, i.CustomerId, i.InvoiceDate, l.TrackId, t.GenreId,
            l.UnitPrice, l.Quantity, l.UnitPrice * l.Quantity AS Revenue
        FROM staging.invoice_lines AS l
        LEFT JOIN staging.invoices AS i ON i.InvoiceId = l.InvoiceId
        LEFT JOIN staging.tracks AS t ON t.TrackId = l.TrackId""",
        {
            "TrackId": "SELECT count(*) FROM warehouse.sales AS s WHERE s.TrackId IS NOT NULL"
            " AND s.TrackId NOT IN (SELECT TrackId FROM staging.tracks)",
            "InvoiceId": "SELECT count(*) FROM warehouse.sales AS s WHERE s.InvoiceId IS NOT NULL"
            " AND s.InvoiceId NOT IN (SELECT InvoiceId FROM staging.invoices)",
        },
    ),
    _Job(
        "build_revenue_report",
        ("join_sales", "ingest_customers"),
        ("warehouse.sales", "staging.customers"),
        "reporting.revenue_by_country",
        """CREATE TABLE reporting.revenue_by_country AS
        SELECT c.Country, count(DISTINCT s.InvoiceId) AS Invoices, sum(s.Revenue) AS Revenue
        FROM warehouse.sales AS s JOIN staging.customers AS c ON c.CustomerId = s.CustomerId
        GROUP BY c.Country""",
        # The sales rows the report's join drops: measured on its input, reported on its output.
        {
            "CustomerId": "SELECT count(*) FROM warehouse.sales AS s"
            " WHERE s.CustomerId IS NOT NULL"
            " AND s.CustomerId NOT IN (SELECT CustomerId FROM staging.customers)"
        },
    ),
)


_MARTS_JOBS = (
    *(job for job in _JOBS if job.name in _MARTS_INGESTS),
    _Job(
        "build_dim_tracks",
        ("ingest_tracks",),
        ("staging.tracks",),
        "warehouse.dim_tracks",
        """CREATE TABLE warehouse.dim_tracks AS
        SELECT TrackId, GenreId, Composer, Milliseconds / 60000 AS Minutes FROM staging.tracks""",
        {},
    ),
    _Job(
        "build_fact_sales",
        ("ingest_invoices", "ingest_invoice_lines"),
        ("staging.invoice_lines", "staging.invoices"),
        "warehouse.fact_sales",
        """CREATE TABLE warehouse.fact_sales AS
        SELECT l.InvoiceLineId, l.InvoiceId, i.CustomerId, i.InvoiceDate, l.TrackId,
            l.UnitPrice, l.Quantity, l.UnitPrice * l.Quantity AS Revenue
        FROM staging.invoice_lines AS l
        LEFT JOIN staging.invoices AS i ON i.InvoiceId = l.InvoiceId""",
        {
            "InvoiceId": "SELECT count(*) FROM warehouse.fact_sales AS s"
            " WHERE s.InvoiceId IS NOT NULL"
            " AND s.InvoiceId NOT IN (SELECT InvoiceId FROM staging.invoices)",
        },
    ),
    *(
        _Job(
            f"build_{mart}",
            ("build_fact_sales", "build_dim_tracks"),
            ("warehouse.fact_sales", "warehouse.dim_tracks"),
            f"marts.{mart}",
            f"""CREATE TABLE marts.{mart} AS
            SELECT d.{column}, count(*) AS Lines, sum(s.Revenue) AS Revenue
            FROM warehouse.fact_sales AS s JOIN warehouse.dim_tracks AS d ON d.TrackId = s.TrackId
            GROUP BY d.{column}""",
            # The sales rows the join drops, as in build_revenue_report.
            {
                "TrackId": "SELECT count(*) FROM warehouse.fact_sales AS s"
                " WHERE s.TrackId IS NOT NULL"
                " AND s.TrackId NOT IN (SELECT TrackId FROM warehouse.dim_tracks)"
            },
        )
        for mart, column in (("genre_sales", "GenreId"), ("composer_sales", "Composer"))
    ),
    _Job(
        "build_customer_activity",
        ("build_fact_sales",),
        ("warehouse.fact_sales",),
        "marts.customer_activity",
        """CREATE TABLE marts.customer_activity AS
        SELECT CustomerId, count(DISTINCT InvoiceId) AS Invoices, sum(Revenue) AS Revenue
        FROM warehouse.fact_sales GROUP BY CustomerId""",
        {},
    ),
    _Job(
        "build_catalog_summary",
        ("build_dim_tracks",),
        ("warehouse.dim_tracks",),
        "marts.catalog_summary",
        """CREATE TABLE marts.catalog_summary AS
        SELECT GenreId, count(*) AS Tracks, avg(Minutes) AS Minutes
        FROM warehouse.dim_tracks GROUP BY GenreId""",
        {},
    ),
)


@dataclass(frozen=True)
class _Pipeline:
    name: str
    jobs: tuple[_Job, ...]
    # The share of Jobs whose first attempt fails and whose retry works, on any day. Without it
    # a Job has one attempt.
    flaky: float | None = None


_PIPELINES = {
    pipeline.name: pipeline
    for pipeline in (
        _Pipeline(WORKFLOW_JOB, _JOBS),
        _Pipeline(MARTS_JOB, _MARTS_JOBS, flaky=0.05),
    )
}


class _JobFailedError(Exception):
    pass


class _Run:
    def __init__(
        self,
        chinook: Chinook,
        rng: random.Random,
        start: datetime,
        injection: Injection | None,
        scratch: Path,
        check_step: bool,
        pipeline: _Pipeline,
    ) -> None:
        self.pipeline = pipeline
        self.chinook = chinook
        self.rng = rng
        self.start = start
        self.injection = injection
        self.scratch = scratch
        self.check_step = check_step
        self.events: list[RunEvent] = []
        # Run ids differ per injection, so two scenarios' failing runs never share an id; the
        # draws stay on `rng`, so the data and timing noise is the same as the healthy run's.
        digest = hashlib.sha256(repr(injection).encode()).digest()[:16]
        self.salt = 0 if injection is None else int.from_bytes(digest)
        self.parent = self._uuid()

    def _uuid(self) -> uuid.UUID:
        return uuid.UUID(int=self.rng.getrandbits(128) ^ self.salt, version=4)

    def run(self) -> list[RunEvent]:
        landed = self._land()
        self._event("START", self.start, self.parent, self.pipeline.name, run_facets={})
        connection = duckdb.connect()
        try:
            connection.execute("SET threads = 1")
            for schema in ("staging", "warehouse", "reporting", "marts"):
                connection.execute(f"CREATE SCHEMA {schema}")
            ends: dict[str, datetime] = {}
            states: dict[str, str] = {}
            late: list[tuple[_Job, datetime]] = []
            for job in self.pipeline.jobs:
                if any(states.get(name) != "COMPLETE" for name in job.upstream):
                    continue  # a Job runs only after its upstream Jobs complete
                if self._starts_late(job):
                    late.append((job, self._schedule_empty(connection, job, landed, ends)))
                    states[job.name] = "COMPLETE"  # as the schedule assumes; it runs below
                    continue
                states[job.name] = self._job(connection, job, landed, ends)
            for job, due in late:  # its files arrive; it loads them, too late for the schedule
                assert self.injection is not None
                delay = timedelta(hours=LATE_START_HOURS * self.injection.magnitude)
                connection.execute(f"DROP TABLE {job.output}")
                states[job.name] = self._job(connection, job, landed, ends, ready=due + delay)
        finally:
            connection.close()
        end = max(ends.values()) + timedelta(seconds=5)
        failed = [name for name, state in states.items() if state != "COMPLETE"]
        if failed:
            message = f"Job {failed[0]} did not complete."
            self._event("FAIL", end, self.parent, self.pipeline.name, run_facets=_error(message))
        else:
            self._event("COMPLETE", end, self.parent, self.pipeline.name, run_facets={})
        return self.events

    def _land(self) -> dict[str, tuple[list[Path], Table]]:
        """Today's batches: a sample of the invoices with their lines, every track and
        customer, and a little null drift in `Composer`."""
        tables = dict(self.chinook.tables)
        header, invoices = tables["invoices"]
        share = self.rng.uniform(0.85, 1.0)
        kept = [row for row in invoices if self.rng.random() < share]
        tables["invoices"] = (header, kept)
        ids = {row[0] for row in kept}
        header, lines = tables["invoice_lines"]
        tables["invoice_lines"] = (header, [row for row in lines if row[1] in ids])
        header, tracks = tables["tracks"]
        drift = self.rng.uniform(0, 0.02)
        composer = header.index("Composer")
        tables["tracks"] = (
            header,
            [
                (*row[:composer], None, *row[composer + 1 :]) if self.rng.random() < drift else row
                for row in tracks
            ],
        )
        landed = {}
        for name, table in tables.items():
            table = self._schema_change(name, table)
            directory = self.scratch / name
            directory.mkdir()
            paths = []
            header, rows = table
            size = math.ceil(len(rows) / FILES_PER_BATCH)
            for part in range(FILES_PER_BATCH):
                path = directory / f"part-{part}.csv"
                with path.open("w", newline="", encoding="utf-8") as handle:
                    writer = csv.writer(handle)
                    writer.writerow(header)
                    writer.writerows(rows[part * size : (part + 1) * size])
                paths.append(path)
            landed[name] = (paths, table)
        return landed

    def _starts_late(self, job: _Job) -> bool:
        injection = self.injection
        return (
            injection is not None
            and injection.mode == "late_start"
            and injection.failure_class == "late_input"
            and injection.hits(job.name)
        )

    def _schedule_empty(
        self,
        connection: duckdb.DuckDBPyConnection,
        job: _Job,
        landed: dict[str, tuple[list[Path], Table]],
        ends: dict[str, datetime],
    ) -> datetime:
        """The late Job's output as the Jobs downstream find it on their schedule: the
        warehouse's table, truncated at the start of the day. Its due time is returned; the
        schedule assumes it ended a usual while after that."""
        if job.sql:
            connection.execute(f"{job.sql} LIMIT 0")
        else:
            (name,) = job.inputs
            paths, _ = landed[name]
            connection.execute(
                f"CREATE TABLE {job.output} AS SELECT * FROM read_csv(?, header = true) LIMIT 0",
                [[str(path) for path in paths]],
            )
        ready = max((ends[name] for name in job.upstream), default=self.start)
        due = ready + timedelta(seconds=round(self.rng.uniform(20, 120)))
        ends[job.name] = due + timedelta(seconds=round(self.rng.uniform(20, 60)))
        return due

    def _schema_change(self, name: str, table: Table) -> Table:
        injection = self.injection
        if (
            injection is None
            or injection.failure_class != "schema_change"
            or injection.node != dataset_node(LANDING, name)
        ):
            return table
        header, rows = table
        column = header.index(_SCHEMA_COLUMN[name])
        if injection.magnitude < 0.5:
            renamed = (*header[:column], f"{header[column]}_v2", *header[column + 1 :])
            return renamed, rows
        return (
            (*header[:column], *header[column + 1 :]),
            [(*row[:column], *row[column + 1 :]) for row in rows],
        )

    def _job(
        self,
        connection: duckdb.DuckDBPyConnection,
        job: _Job,
        landed: dict[str, tuple[list[Path], Table]],
        ends: dict[str, datetime],
        *,
        ready: datetime | None = None,
    ) -> str:
        if ready is None:
            ready = max((ends[name] for name in job.upstream), default=self.start)
        started = ready + timedelta(seconds=round(self.rng.uniform(20, 120)))
        inputs = [self._input(name) for name in job.inputs]
        if self._first_attempt_fails(job):
            attempt = self._uuid()
            self._event("START", started, attempt, job.name, inputs=inputs)
            started += timedelta(seconds=round(self.rng.uniform(5, 15)))
            message = f"IOException: connection reset while writing {job.output}"
            self._event(
                "FAIL", started, attempt, job.name, inputs=inputs, run_facets=_error(message)
            )
            started += RETRY_DELAY
        run_id = self._uuid()
        self._event("START", started, run_id, job.name, inputs=inputs)
        injection = self.injection
        try:
            if (
                injection is not None
                and injection.hits(job.name)
                and injection.failure_class == "job_error"
            ):
                if injection.magnitude >= 0.5:  # killed: no terminal event at all
                    ends[job.name] = started
                    return "unfinished"
                raise _JobFailedError(f"IOException: connection reset while writing {job.output}")
            if job.sql:
                connection.execute(job.sql)
            else:
                inputs = [self._ingest(connection, job, landed)]
            self._inject(connection, job)
        except (_JobFailedError, duckdb.Error) as error:
            ended = started + timedelta(seconds=round(self.rng.uniform(5, 15)))
            # DuckDB's text can quote a row (a CSV line, an overflowing id): send its class only.
            message = (
                str(error)
                if isinstance(error, _JobFailedError)
                else f"{type(error).__name__} in {job.name}"
            )
            self._event("FAIL", ended, run_id, job.name, inputs=inputs, run_facets=_error(message))
            ends[job.name] = ended
            return "FAIL"
        rows = _scalar(connection, f"SELECT count(*) FROM {job.output}")
        ended = started + timedelta(seconds=round(15 + rows / 200 + self.rng.uniform(0, 10)))
        output: dict[str, Any] = {
            "namespace": WAREHOUSE,
            "name": job.output,
            "facets": {"schema": _schema(connection, job.output)},
            "outputFacets": {
                "outputStatistics": _facet("OutputStatisticsOutputDatasetFacet", rowCount=rows),
                # The spec has this as an input facet; it is on outputs so the last dataset,
                # which nothing reads, is measured too.
                "dataQualityMetrics": _facet(
                    "DataQualityMetricsInputDatasetFacet",
                    rowCount=rows,
                    columnMetrics=_column_metrics(connection, job),
                ),
            },
        }
        if self.check_step and job.sql:  # an ingest writes one table, which refers to nothing
            output["outputFacets"][BROKEN_REFERENCES] = check_references(
                connection,
                (*job.inputs, job.output),
                self.scratch / f"{job.name}.duckdb",
                trace_id=self.parent.hex,
            )
        self._event("COMPLETE", ended, run_id, job.name, inputs=inputs, outputs=[output])
        ends[job.name] = ended
        return "COMPLETE"

    def _first_attempt_fails(self, job: _Job) -> bool:
        if self.pipeline.flaky is None:
            return False
        flaky = self.rng.random() < self.pipeline.flaky
        injection = self.injection
        return flaky or (
            injection is not None
            and injection.hits(job.name)
            and (injection.failure_class == "job_error" or injection.mode == "partial_retry")
        )

    def _input(self, name: str) -> dict[str, Any]:
        if "." in name:
            return {"namespace": WAREHOUSE, "name": name}
        return {"namespace": LANDING, "name": name}

    def _ingest(
        self,
        connection: duckdb.DuckDBPyConnection,
        job: _Job,
        landed: dict[str, tuple[list[Path], Table]],
    ) -> dict[str, Any]:
        (name,) = job.inputs
        paths, _ = landed[name]
        injection = self.injection
        if (
            injection is not None
            and injection.failure_class == "late_input"
            and injection.mode is None  # a late start loads every file, only later
            and injection.hits(job.name)
        ):
            missing = min(len(paths), math.ceil(injection.magnitude * len(paths)))
            paths = paths[: len(paths) - missing]  # not yet arrived when the Job starts
        if not paths:
            raise _JobFailedError(f"No files found in {LANDING}/{name}.")
        files_list = [str(path) for path in paths]
        connection.execute(
            f"CREATE TABLE {job.output} AS SELECT * FROM read_csv(?, header = true)",
            [files_list],
        )
        rows = _scalar(connection, f"SELECT count(*) FROM {job.output}")
        return {
            "namespace": LANDING,
            "name": name,
            "facets": {"schema": _schema(connection, job.output)},
            "inputFacets": {
                "inputStatistics": _facet(
                    "InputStatisticsInputDatasetFacet",
                    rowCount=rows,
                    fileCount=len(paths),
                    size=sum(path.stat().st_size for path in paths),
                )
            },
        }

    def _inject(self, connection: duckdb.DuckDBPyConnection, job: _Job) -> None:
        injection = self.injection
        if injection is None or not injection.hits(job.name):
            return
        table, id_column = _ROWS[job.name]
        chosen = injection.chosen(id_column)
        match injection.failure_class:
            case "row_count_drop":
                connection.execute(f"DELETE FROM {table} WHERE {chosen}")
            case "null_shift":
                connection.execute(f"UPDATE {table} SET {_NULLED[job.name]} = NULL WHERE {chosen}")
            case "broken_references":
                column = _BROKEN[job.name]
                connection.execute(
                    f"UPDATE {table} SET {column} = {column} + 100000 WHERE {chosen}"
                )
            case _:
                pass

    def _event(
        self,
        event_type: str,
        moment: datetime,
        run_id: uuid.UUID,
        job: str,
        *,
        inputs: list[dict[str, Any]] | None = None,
        outputs: list[dict[str, Any]] | None = None,
        run_facets: dict[str, Any] | None = None,
    ) -> None:
        facets = dict(run_facets or {})
        if run_id != self.parent:
            facets["parent"] = _facet(
                "ParentRunFacet",
                job={"namespace": NAMESPACE, "name": self.pipeline.name},
                run={"runId": str(self.parent)},
            )
        self.events.append(
            RunEvent.model_validate(
                {
                    "eventType": event_type,
                    "eventTime": moment,
                    "run": {"runId": run_id, "facets": facets},
                    "job": {"namespace": NAMESPACE, "name": job},
                    "inputs": inputs or [],
                    "outputs": outputs or [],
                    "producer": PRODUCER,
                    "schemaURL": RUN_EVENT_SCHEMA,
                }
            )
        )


_FACET_VERSIONS = {
    "ParentRunFacet": "1-1-0",
    "ErrorMessageRunFacet": "1-0-1",
    "SchemaDatasetFacet": "1-1-1",
    "OutputStatisticsOutputDatasetFacet": "1-0-2",
    "InputStatisticsInputDatasetFacet": "1-0-0",
    "DataQualityMetricsInputDatasetFacet": "1-0-2",
}


def _facet(name: str, **fields: Any) -> dict[str, Any]:
    version = _FACET_VERSIONS[name]
    return {
        "_producer": PRODUCER,
        "_schemaURL": f"https://openlineage.io/spec/facets/{version}/{name}.json#/$defs/{name}",
        **fields,
    }


def _error(message: str) -> dict[str, Any]:
    return {
        "errorMessage": _facet(
            "ErrorMessageRunFacet", message=message, programmingLanguage="python"
        )
    }


def _scalar(connection: duckdb.DuckDBPyConnection, query: str) -> int:
    row = connection.execute(query).fetchone()
    assert row is not None
    return int(row[0])


def _schema(connection: duckdb.DuckDBPyConnection, table: str) -> dict[str, Any]:
    described = connection.execute(f"DESCRIBE {table}").fetchall()
    fields = [{"name": str(row[0]), "type": str(row[1])} for row in described]
    return _facet("SchemaDatasetFacet", fields=fields)


def _numeric(value: object) -> bool:
    return isinstance(value, int | float | Decimal) and not isinstance(value, bool)


def _column_metrics(connection: duckdb.DuckDBPyConnection, job: _Job) -> dict[str, Any]:
    columns = [str(row[0]) for row in connection.execute(f"DESCRIBE {job.output}").fetchall()]
    metrics: dict[str, dict[str, float]] = {}
    for column in columns:
        quoted = '"' + column.replace('"', '""') + '"'
        row = connection.execute(
            f"SELECT count(*) - count({quoted}), count(DISTINCT {quoted}) FROM {job.output}"
        ).fetchone()
        assert row is not None
        metrics[column] = {"nullCount": int(row[0]), "distinctCount": int(row[1])}
        bounds = connection.execute(f"SELECT min({quoted}), max({quoted}) FROM {job.output}")
        low, high = bounds.fetchone() or (None, None)
        if _numeric(low) and _numeric(high):
            metrics[column] |= {"min": float(low), "max": float(high)}
    for column, query in job.orphans.items():
        # orphanCount is our own addition to the column metrics (ticket 210).
        metrics.setdefault(column, {})["orphanCount"] = _scalar(connection, query)
    return metrics
