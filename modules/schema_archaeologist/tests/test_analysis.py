"""The `analyze` use case on SQLite with in-memory app state."""

import logging
import math
import sqlite3
from pathlib import Path

import pytest

from schema_archaeologist import api
from schema_archaeologist.application.analysis import (
    Inference,
    Phases,
    Scored,
    infer,
    score_inference,
)
from schema_archaeologist.infrastructure.probe import DuckDbDataProbe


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
    run = api.analyze(adapters, source, None, trace_id="a" * 32)

    assert run.status == "completed"
    assert run.config.model == adapters.model
    assert run.config.model_sha256 == adapters.model_sha256
    assert run.config.model.kind == "prior"
    assert run.algorithm_version == "0.2.0"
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
    ]
    assert run.metadata.row_counts == {"main.customer": 2}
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


def _infer(tmp_path: Path, script: str) -> tuple[Inference, Scored, api.RunConfig]:
    path = tmp_path / "source.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(script)
    connection.close()
    adapters = api.in_memory()
    source = api.add_source(adapters, name="source", url=f"sqlite:///{path.as_posix()}")
    structure = api.take_snapshot(adapters, source, None).snapshot.structure
    phases = Phases(logging.LoggerAdapter(logging.getLogger("test"), {}))
    config = api.RunConfig(model=adapters.model, model_sha256=adapters.model_sha256)
    with DuckDbDataProbe().open(source, None) as probe:
        inference = infer(probe, structure, config, phases)
    return inference, score_inference(inference, structure, config.model, phases), config


def test_inference_finds_keys_and_contained_candidates_without_declarations(
    tmp_path: Path,
) -> None:
    inference, scored, config = _infer(tmp_path, MUSIC)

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


FILMS = """
CREATE TABLE film_category (film_id INTEGER, category_id INTEGER);
INSERT INTO film_category VALUES (1, 10), (2, 10), (3, 11);
CREATE TABLE promotion (film_id INTEGER, category_id INTEGER, note TEXT);
INSERT INTO promotion VALUES (1, 10, 'a'), (1, 10, 'b'), (3, 11, 'c');
"""


def test_relationship_candidates_reference_leading_keys(tmp_path: Path) -> None:
    """`film_id` alone is unique, so `film_category (film_id, category_id)` is only a leading
    Key; a composite reference to it is still probed."""
    inference, _, _ = _infer(tmp_path, FILMS)

    leading = ("main.film_category", ("film_id", "category_id"))
    assert leading in {(k.asset, k.columns) for k in inference.keys}
    assert ("main.promotion", ("film_id", "category_id"), *leading) in {
        (
            c.candidate.dependent_asset,
            c.candidate.dependent_columns,
            c.candidate.referenced_asset,
            c.candidate.referenced_columns,
        )
        for c in inference.containments
    }
