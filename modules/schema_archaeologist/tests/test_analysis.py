"""The `analyze` use case on SQLite with in-memory app state."""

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
    assert run.config == api.RunConfig()
    assert run.algorithm_version == "0.1.0.dev0"
    assert [p.name for p in run.metadata.phases] == ["read structure", "profile"]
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
