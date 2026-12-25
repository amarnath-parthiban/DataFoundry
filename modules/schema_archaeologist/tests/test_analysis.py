"""The `analyze` use case on SQLite with in-memory app state."""

import math
import sqlite3
import traceback
from importlib.metadata import version
from pathlib import Path

import duckdb
import pytest

from schema_archaeologist import api
from schema_archaeologist.domain.profiles import CheckCounts
from schema_archaeologist.infrastructure.repositories import _run


@pytest.fixture
def setup(tmp_path: Path) -> tuple[api.Adapters, api.DataSource, Path]:
    path = tmp_path / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.executescript("""
            CREATE TABLE customer (id INTEGER PRIMARY KEY, email TEXT);
            INSERT INTO customer VALUES (1, 'a@x'), (2, NULL);
        """)
    connection.close()
    adapters = api.in_memory()
    source = api.add_source(adapters, name="shop", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(adapters, source, None)
    return adapters, source, path


def test_completed_run_records_config_phases_row_counts_and_profiles(
    setup: tuple[api.Adapters, api.DataSource, Path],
) -> None:
    adapters, source, _ = setup
    run = api.analyze(adapters, source, None, trace_id="a" * 32, code_commit="f" * 40)

    assert run.status == "completed"
    assert run.config.model == adapters.model
    assert run.config.model_sha256 == adapters.model_sha256
    assert run.config.model.kind == "prior"
    assert (run.config.max_composite_key_checks, run.config.max_composite_pairings) == (200, 50)
    assert run.algorithm_version == version("datafoundry-schema-archaeologist")
    assert run.metadata.code_commit == "f" * 40
    assert [p.name for p in run.metadata.phases] == [
        "read structure",
        "profile",
        "generate candidates",
        "prune",
        "probe containment",
        "score",
        "select",
        "reconcile",
        "derive Findings",
        "label roles",
    ]
    assert run.metadata.row_counts == {"main.customer": 2}
    assert api.get_roles(adapters, run.id) == {"main.customer": "entity"}
    profiles = adapters.runs.profiles(run.id)
    assert [(p.column, p.null_count) for p in profiles] == [("email", 1), ("id", 0)]


def test_structure_change_is_recorded_as_a_failed_run_with_no_results(
    setup: tuple[api.Adapters, api.DataSource, Path],
) -> None:
    adapters, source, path = setup
    with sqlite3.connect(path) as connection:
        connection.execute("ALTER TABLE customer ADD COLUMN phone TEXT")
    connection.close()

    with pytest.raises(api.CatalogError, match="changed since snapshot"):
        api.analyze(adapters, source, None, trace_id="b" * 32)

    (failed,) = adapters.runs._runs.values()  # type: ignore[attr-defined]
    assert failed.status == "failed"
    assert failed.error_class == "CatalogError"
    assert [p.name for p in failed.metadata.phases] == []
    assert adapters.runs.profiles(failed.id) == []


MUSIC = """
CREATE TABLE artist (artist_id INTEGER, name TEXT);
INSERT INTO artist VALUES (1, 'AC/DC'), (2, 'Accept'), (3, 'Aerosmith');
CREATE TABLE album (album_id INTEGER, title TEXT, artist_id INTEGER);
INSERT INTO album VALUES (10, 'Let There Be Rock', 1), (11, 'Balls', 2), (12, 'Restless', 2),
    (13, 'Toys', 3);
CREATE TABLE album_genre (album_id INTEGER, genre TEXT);
INSERT INTO album_genre VALUES (10, 'rock'), (10, 'hard'), (11, 'metal'), (13, 'rock');
"""


def test_inference_finds_keys_and_contained_candidates_without_declarations(
    tmp_path: Path,
) -> None:
    from schema_archaeologist.application.analysis import Phases, infer, score_inference
    from schema_archaeologist.infrastructure.probe import DuckDbDataProbe

    path = tmp_path / "music.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(MUSIC)
    connection.close()
    adapters = api.in_memory()
    source = api.add_source(adapters, name="music", url=f"sqlite:///{path.as_posix()}")
    structure = api.take_snapshot(adapters, source, None).snapshot.structure

    import logging

    phases = Phases(logging.LoggerAdapter(logging.getLogger("test"), {}))
    config = api.RunConfig(model=adapters.model, model_sha256=adapters.model_sha256)
    with DuckDbDataProbe().open(source, None) as probe:
        inference = infer(probe, structure, config, phases)
    scored = score_inference(inference, structure, config.model, phases)

    keys = {(k.asset, k.columns) for k in inference.keys}
    assert ("main.artist", ("artist_id",)) in keys
    assert ("main.album", ("album_id",)) in keys
    assert ("main.album_genre", ("album_id", "genre")) in keys
    links = {
        (c.candidate.dependent_asset, c.candidate.dependent_columns, c.candidate.referenced_asset)
        for c in inference.containments
    }
    assert ("main.album", ("artist_id",), "main.artist") in links
    assert ("main.album_genre", ("album_id",), "main.album") in links
    assert all(c.ratio is not None and c.ratio >= 0.9 for c in inference.containments)

    confidence = {
        (r.containment.candidate.dependent_asset, r.containment.candidate.dependent_columns): (
            r.score.confidence
        )
        for r in scored.relationships
    }
    # The prior ranks the named, contained link far above a coincidental overlap.
    assert confidence[("main.album", ("artist_id",))] > 0.8
    key_confidence = {(k.key.asset, k.key.columns): k.score.confidence for k in scored.keys}
    assert (
        key_confidence[("main.artist", ("artist_id",))] > key_confidence[("main.artist", ("name",))]
    )
    one = scored.relationships[0].score
    assert sum(one.contributions.values()) + config.model.relationships.intercept == (
        pytest.approx(math.log(one.confidence / (1 - one.confidence)))
    )


def test_a_run_counts_what_its_caps_left_out(tmp_path: Path) -> None:
    path = tmp_path / "wide.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE wide (a INTEGER, b INTEGER, c INTEGER)")
        connection.execute("CREATE TABLE child (x INTEGER, y INTEGER, z INTEGER)")
        # Only (a, b) is unique, and it is the first pair in column order.
        rows = [(i // 5, i % 5, (i % 5) // 2) for i in range(25)]
        connection.executemany("INSERT INTO wide VALUES (?, ?, ?)", rows)
        connection.executemany("INSERT INTO child VALUES (?, ?, ?)", [(1, 1, 1), (2, 2, 2)] * 5)
    connection.close()
    adapters = api.in_memory()
    source = api.add_source(adapters, name="wide", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(adapters, source, None)

    def checks(cap: int) -> dict[str, CheckCounts]:
        config = api.RunConfig(
            model=adapters.model,
            model_sha256=adapters.model_sha256,
            max_key_width=2,
            max_composite_key_checks=cap,
            max_composite_pairings=cap,
        )
        run = api.analyze(adapters, source, None, trace_id="c" * 32, config=config)
        stored = adapters.runs.get(run.id)
        assert stored is not None
        assert stored.metadata.checks is not None
        return stored.metadata.checks

    # Of `wide`'s three pairs one is checked, and of the six ways `child` could reference
    # (a, b) one is.
    capped = checks(1)
    assert capped["composite_key"] == CheckCounts(checked=1, capped=2)
    assert capped["relationship"] == CheckCounts(checked=1, capped=5)
    # `(b, c)` has fewer combinations than rows, so with room for it no cap is reached.
    full = checks(200)
    assert full["composite_key"].capped == full["relationship"].capped == 0
    assert full["relationship"].checked == 6


def test_a_run_counts_checks_that_failed_by_error_class(tmp_path: Path) -> None:
    path = tmp_path / "stay.duckdb"
    with duckdb.connect(str(path)) as connection:
        # A time of day and a date are both temporal, but DuckDB cannot compare them.
        connection.execute(
            "CREATE TABLE stay AS SELECT i AS stay_id, i % 5 AS site_id,"
            " TIME '08:00:00' + INTERVAL (i) MINUTE AS valid_from,"
            " DATE '2020-01-01' + i::INTEGER AS valid_to FROM range(30) r(i)"
        )
    adapters = api.in_memory()
    source = api.add_source(adapters, name="stay", url=f"duckdb:///{path.as_posix()}")
    api.take_snapshot(adapters, source, None)
    run = api.analyze(adapters, source, None, trace_id="d" * 32)

    assert run.metadata.checks is not None
    assert run.metadata.checks["history"] == CheckCounts(failed={"BinderException": 1})
    assert run.metadata.checks_line().endswith(" 1 failed (BinderException 1).")


def test_a_run_stored_before_checks_and_commits_were_kept_still_loads(
    setup: tuple[api.Adapters, api.DataSource, Path],
) -> None:
    adapters, source, _ = setup
    run = api.analyze(adapters, source, None, trace_id="e" * 32, code_commit="f" * 40)
    # The row as PostgreSQL returns it, without the fields.
    row = run.model_dump(exclude={"config", "metadata"})
    row["config"] = run.config.model_dump(mode="json")
    row["run_metadata"] = run.metadata.model_dump(mode="json")
    assert row["run_metadata"].pop("checks") is not None
    assert row["run_metadata"].pop("code_commit") == "f" * 40

    old = _run(row)
    assert old.metadata == run.metadata.model_copy(update={"checks": None, "code_commit": None})
    assert "not recorded" in old.metadata.checks_line()


MARKED = "zq-marked-value"


@pytest.fixture
def marked(tmp_path: Path) -> tuple[api.Adapters, api.DataSource]:
    """Every value of the source carries the mark, or is the marked number."""
    path = tmp_path / "marked.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE city (city_code TEXT, area INTEGER)")
        connection.execute("CREATE TABLE person (email TEXT, city_code TEXT)")
        codes = [f"{MARKED}-{i}" for i in range(9)]
        connection.executemany("INSERT INTO city VALUES (?, 918273645)", [(c,) for c in codes])
        people = [(f"{MARKED}-{i}@x", codes[i % 9]) for i in range(40)]
        connection.executemany("INSERT INTO person VALUES (?, ?)", [*people, (None, MARKED)])
    connection.close()
    adapters = api.in_memory()
    source = api.add_source(adapters, name="marked", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(adapters, source, None)
    return adapters, source


def test_a_run_without_values_finds_the_same_claims_and_holds_no_value(
    marked: tuple[api.Adapters, api.DataSource], caplog: pytest.LogCaptureFixture
) -> None:
    adapters, source = marked
    kept = api.analyze(adapters, source, None, trace_id="a" * 32)
    before = api.build_report(adapters, kept.id)
    assert MARKED in before.model_dump_json()  # the mark is found where values are stored
    assert "are stored" in before.run.metadata.values_line()

    caplog.clear()
    caplog.set_level("DEBUG")
    run = api.analyze(adapters, source, None, trace_id="b" * 32, store_values=False)
    report = api.build_report(adapters, run.id)
    for text in (report.model_dump_json(), str([vars(r) for r in caplog.records])):
        assert MARKED not in text
        assert "918273645" not in text
    assert "none are stored" in report.run.metadata.values_line()
    assert [(p.column, p.distinct_count) for p in report.profiles] == [
        (p.column, p.distinct_count) for p in before.profiles
    ]

    def claims(found: api.RunReport) -> list[dict[str, object]]:
        both = [*found.claims, *found.undecided]
        return [c.model_dump(exclude={"id", "run_id"}) for c in both]

    assert claims(report) == claims(before)


def test_a_failed_run_without_values_keeps_only_the_errors_class(
    marked: tuple[api.Adapters, api.DataSource],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapters, source = marked

    def fail(*_: object, **__: object) -> None:
        raise duckdb.ConversionException(f"Could not convert string '{MARKED}' to INT32")

    monkeypatch.setattr("schema_archaeologist.application.analysis.infer", fail)
    with pytest.raises(duckdb.ConversionException, match=MARKED):
        api.analyze(adapters, source, None, trace_id="a" * 32)

    caplog.clear()
    caplog.set_level("DEBUG")
    with pytest.raises(api.CatalogError) as raised:
        api.analyze(adapters, source, None, trace_id="b" * 32, store_values=False)
    failed = api.list_runs(adapters)[0]
    assert (failed.status, failed.error_class) == ("failed", "ConversionException")
    printed = "".join(traceback.format_exception(raised.value))
    for text in (failed.model_dump_json(), printed, str([vars(r) for r in caplog.records])):
        assert MARKED not in text
        assert "ConversionException" in text
