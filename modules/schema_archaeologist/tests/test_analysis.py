"""The `analyze` use case on SQLite with in-memory app state."""

import math
import sqlite3
from pathlib import Path

import pytest

from schema_archaeologist import api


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
    assert (run.config.max_composite_key_checks, run.config.max_composite_pairings) == (200, 50)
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
