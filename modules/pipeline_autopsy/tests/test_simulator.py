"""The simulated pipeline and its Failure scenarios (tickets 203, 206)."""

import sqlite3
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from pipeline_autopsy import api
from pipeline_autopsy.evaluation.simulator import Injection, run_pipeline, simulate


def _run(chinook: api.Chinook, injection: Injection | None = None) -> api.WorkflowRun:
    return api.reconstruct(tuple(run_pipeline(chinook, day=8, seed=0, injection=injection)))


def _job(run: api.WorkflowRun, name: str) -> api.JobRun:
    (job,) = [job for job in run.job_runs if job.name == name]
    return job


def _output(run: api.WorkflowRun, name: str, facet: str) -> Any:
    return _job(run, name).outputs[0].io_facets[facet]


def test_the_manifest_has_each_class_at_three_nodes_and_three_late_starts() -> None:
    manifest = api.load_scenarios()
    plain = [s for s in manifest.scenarios if s.mode is None]
    late = [s for s in manifest.scenarios if s.mode == "late_start"]

    assert (manifest.version, len(plain), len(late)) == (2, 18, 3)
    assert set(Counter(s.failure_class for s in plain).values()) == {3}
    assert {s.failure_class for s in late} == {"late_input"}
    assert len({s.id for s in manifest.scenarios}) == 21
    assert manifest.magnitude("mild") == 0.25
    assert manifest.magnitude("0.4") == 0.4
    with pytest.raises(ValueError, match="outside"):
        manifest.magnitude("1.5")
    with pytest.raises(LookupError):
        manifest.get("no-such-scenario")


def test_the_same_seed_writes_the_same_files(chinook: api.Chinook, tmp_path: Path) -> None:
    scenario = api.load_scenarios().get("row-drop-sales")
    for name in ("a", "b"):
        simulate(chinook, scenario, magnitude=0.75, seed=3, out=tmp_path / name, manifest_version=1)

    for path in (tmp_path / "a").iterdir():
        assert path.read_bytes() == (tmp_path / "b" / path.name).read_bytes()
    truth = api.Truth.model_validate_json((tmp_path / "a" / "truth.json").read_text("utf-8"))
    assert truth.node == "job:join_sales"
    assert len(truth.healthy_runs) == 7


def test_healthy_runs_vary(chinook: api.Chinook) -> None:
    counts = {
        _output(
            api.reconstruct(tuple(run_pipeline(chinook, day=day, seed=0))),
            "ingest_invoices",
            "outputStatistics",
        )["rowCount"]
        for day in range(1, 8)
    }
    assert len(counts) > 1


def test_late_input_reads_fewer_files(chinook: api.Chinook) -> None:
    run = _run(chinook, Injection("late_input", "job:ingest_invoices", 0.75, seed=0))

    (landing,) = _job(run, "ingest_invoices").inputs
    assert landing.io_facets["inputStatistics"]["fileCount"] == 1


def test_a_late_start_shows_its_symptom_downstream_first(chinook: api.Chinook) -> None:
    late = api.load_scenarios().get("late-start-invoices").inject(0.25, seed=0)
    healthy = _run(chinook)
    run = _run(chinook, late)

    ingest, join = _job(run, "ingest_invoices"), _job(run, "join_sales")
    assert join.ended_at is not None
    assert ingest.started_at is not None
    assert join.ended_at < ingest.started_at  # the symptom's event comes first
    assert ingest.started_at - run.started_at >= timedelta(hours=1)
    (landing,) = ingest.inputs
    assert landing.io_facets["inputStatistics"]["fileCount"] == 4  # every file, only later
    assert ingest.state == join.state == run.state == "COMPLETE"
    sales = _job(healthy, "join_sales").ended_at
    assert sales is not None
    assert abs(join.ended_at - sales) < timedelta(minutes=30)


def test_a_schema_change_fails_the_job_downstream(chinook: api.Chinook) -> None:
    run = _run(chinook, Injection("schema_change", "dataset:file://landing/tracks", 0.75, 0))

    fields = {f["name"] for f in _job(run, "ingest_tracks").inputs[0].facets["schema"]["fields"]}
    assert "GenreId" not in fields
    assert _job(run, "ingest_tracks").state == "COMPLETE"
    assert _job(run, "join_sales").state == "FAIL"
    assert "errorMessage" in _job(run, "join_sales").run_facets


def test_broken_references_are_counted_downstream(chinook: api.Chinook) -> None:
    healthy = _run(chinook)
    broken = _run(chinook, Injection("broken_references", "job:ingest_invoice_lines", 0.75, 0))

    def orphans(run: api.WorkflowRun) -> int:
        metrics = _output(run, "join_sales", "dataQualityMetrics")["columnMetrics"]
        return int(metrics["TrackId"]["orphanCount"])

    assert orphans(healthy) == 0
    assert orphans(broken) > 0


def test_a_null_shift_raises_the_null_count(chinook: api.Chinook) -> None:
    run = _run(chinook, Injection("null_shift", "job:ingest_customers", 0.75, seed=0))

    metrics = _output(run, "ingest_customers", "dataQualityMetrics")["columnMetrics"]
    assert metrics["Country"]["nullCount"] > 0


def test_events_carry_statistics_and_never_row_values(chinook: api.Chinook) -> None:
    text = "".join(event.model_dump_json() for event in run_pipeline(chinook, day=1, seed=0))

    assert "Brazil" not in text
    assert "Composer 1" not in text


def test_chinook_loads_read_only_from_sqlite(tmp_path: Path) -> None:
    path = tmp_path / "chinook.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(
            "CREATE TABLE Customer (CustomerId, FirstName, Country, Company, SupportRepId);"
            "INSERT INTO Customer VALUES (1, 'Ana', 'Brazil', NULL, 3);"
            "CREATE TABLE Track (TrackId, Name, GenreId, Composer, Milliseconds, UnitPrice);"
            "CREATE TABLE Invoice (InvoiceId, CustomerId, InvoiceDate, Total);"
            "CREATE TABLE InvoiceLine (InvoiceLineId, InvoiceId, TrackId, UnitPrice, Quantity);"
        )
    connection.close()

    tables = api.Chinook.load(path).tables

    assert tables["customers"] == (
        ("CustomerId", "Country", "Company", "SupportRepId"),
        [(1, "Brazil", None, 3)],
    )


def test_a_source_file_names_the_evaluation_and_a_missing_column_is_refused(
    tmp_path: Path,
) -> None:
    """Ticket 219: any SQLite file with Chinook's tables, such as a Data Mirage copy."""
    path = tmp_path / "copy.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(
            "CREATE TABLE Customer (CustomerId, Country, Company, SupportRepId);"
            "CREATE TABLE Track (TrackId, GenreId, Composer, Milliseconds, UnitPrice);"
            "CREATE TABLE Invoice (InvoiceId, CustomerId, InvoiceDate, Total);"
            "CREATE TABLE InvoiceLine (InvoiceLineId, InvoiceId, TrackId, Quantity);"
        )
    connection.close()

    with pytest.raises(ValueError, match="lacks what the pipeline reads"):
        api.chinook(path)
    with sqlite3.connect(path) as connection:
        connection.execute("ALTER TABLE InvoiceLine ADD COLUMN UnitPrice")
    connection.close()
    assert api.chinook(path).name == "file copy.db"
    with pytest.raises(FileNotFoundError):
        api.chinook(tmp_path / "absent.db")


def test_failing_runs_of_different_scenarios_have_different_ids(chinook: api.Chinook) -> None:
    healthy = run_pipeline(chinook, day=8, seed=0)
    first = run_pipeline(
        chinook, day=8, seed=0, injection=Injection("row_count_drop", "job:join_sales", 0.75, 0)
    )
    second = run_pipeline(
        chinook, day=8, seed=0, injection=Injection("null_shift", "job:join_sales", 0.75, 0)
    )

    ids = [{event.run.runId for event in events} for events in (healthy, first, second)]
    assert not ids[0] & ids[1]
    assert not ids[0] & ids[2]
    assert not ids[1] & ids[2]

    # The noise upstream of the injected Job is the healthy run's.
    def ingests(events: list[api.RunEvent]) -> list[object]:
        return [(e.job.name, e.eventTime) for e in events if e.job.name.startswith("ingest_")]

    assert ingests(first) == ingests(healthy)


def test_a_failed_job_sends_no_row_values(chinook: api.Chinook) -> None:
    """A source file may hold values DuckDB cannot compute on, and its error text quotes them:
    here an id that overflows the injection's row pick (ticket 219's security review)."""
    header, rows = chinook.tables["tracks"]
    huge = 4_611_686_018_427_387_904
    tracks = [(huge + row[0], *row[1:]) for row in rows]
    data = api.Chinook({**chinook.tables, "tracks": (header, tracks)})

    run = _run(data, Injection("null_shift", "job:ingest_tracks", 0.75, 0))

    message = _job(run, "ingest_tracks").run_facets["errorMessage"]["message"]
    assert message == "OutOfRangeException in ingest_tracks"
    assert str(huge)[:8] not in message
