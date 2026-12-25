"""The DuckDB DataProbe on a SQLite source with known data (PostgreSQL in test_migrations.py)."""

import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schema_archaeologist.domain.profiles import Containment, InclusionCandidate, KeyCheck
from schema_archaeologist.domain.sources import new_data_source
from schema_archaeologist.infrastructure.probe import DuckDbDataProbe, DuckDbProbeSession
from schema_archaeologist.infrastructure.reflection import SqlAlchemySchemaReader

DATA = '''
CREATE TABLE artist (artist_id INTEGER PRIMARY KEY, name TEXT, "odd ""name""" TEXT);
INSERT INTO artist VALUES (1, 'AC/DC', NULL), (2, 'Accept', NULL), (3, NULL, 'x');
CREATE TABLE album (album_id INTEGER, title TEXT, artist_id INTEGER, born DATE);
INSERT INTO album VALUES
    (10, 'Let There Be Rock', 1, '1977-03-21'),
    (11, 'Balls to the Wall', 2, NULL),
    (12, 'Restless and Wild', 2, NULL),
    (13, 'Ghost Album', 99, NULL),
    (13, NULL, NULL, NULL);
'''


@pytest.fixture(scope="module")
def session(tmp_path_factory: pytest.TempPathFactory) -> Iterator[DuckDbProbeSession]:
    path = tmp_path_factory.mktemp("probe") / "music.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(DATA)
    connection.close()
    source = new_data_source(
        id=uuid4(),
        name="music",
        url=f"sqlite:///{path.as_posix()}",
        password_env=None,
        added_at=datetime.now(UTC),
    )
    structure = SqlAlchemySchemaReader().read(source, None)
    with DuckDbDataProbe().open(source, None) as probe:
        probe.structure = structure  # type: ignore[attr-defined]
        yield probe


def test_profile_counts_nulls_distincts_ranges_and_lengths(session: DuckDbProbeSession) -> None:
    structure = session.structure  # type: ignore[attr-defined]
    album, artist = session.profile(structure.assets)

    assert (album.asset, album.row_count, artist.row_count) == ("main.album", 5, 3)
    columns = {c.column: c for c in album.columns}
    assert columns["album_id"].model_dump(exclude={"schema_version", "asset", "column"}) == {
        "null_count": 0,
        "distinct_count": 4,
        "min_value": 10,
        "max_value": 13,
        "min_length": 2,
        "max_length": 2,
        "mean_length": 2.0,
    }
    assert columns["title"].null_count == 1
    assert columns["title"].min_value == "Balls to the Wall"
    assert columns["born"].min_value == "1977-03-21"
    assert columns["born"].distinct_count == 1
    odd = {c.column: c for c in artist.columns}['odd "name"']
    assert (odd.null_count, odd.min_length) == (2, 1)


def _candidate(
    dep: str, dep_cols: tuple[str, ...], ref: str, ref_cols: tuple[str, ...]
) -> InclusionCandidate:
    return InclusionCandidate(
        dependent_asset=dep,
        dependent_columns=dep_cols,
        referenced_asset=ref,
        referenced_columns=ref_cols,
    )


def test_containment_finds_orphans_and_survives_incomparable_columns(
    session: DuckDbProbeSession,
) -> None:
    orphaned, clean, incomparable = session.containment(
        [
            _candidate("main.album", ("artist_id",), "main.artist", ("artist_id",)),
            _candidate("main.artist", ("artist_id",), "main.artist", ("artist_id",)),
            _candidate("main.album", ("born",), "main.artist", ("artist_id",)),
        ]
    )

    assert (orphaned.dependent_distinct, orphaned.missing_distinct) == (3, 1)
    assert orphaned.ratio == pytest.approx(2 / 3)
    assert clean.ratio == 1.0
    assert incomparable.error is not None
    assert incomparable.ratio is None


def test_a_check_that_fails_keeps_its_error_class_and_no_value(
    session: DuckDbProbeSession,
) -> None:
    link = _candidate("main.album", ("artist_id",), "main.artist", ("artist_id",))

    # No cast makes an integer a date. A text is cast to one, and the error's message quotes
    # the text it could not cast; one such pair fails the whole batch.
    (typed,) = session.attribute_agreement(link, [("born", "artist_id")])
    assert (typed.error, typed.joined_rows, typed.equal_rows) == ("ConversionException", 0, 0)
    batch = session.attribute_agreement(link, [("title", "name"), ("born", "name")])
    assert [(a.dependent_column, a.error, a.joined_rows) for a in batch] == [
        ("title", "ConversionException", 0),
        ("born", "ConversionException", 0),
    ]
    (compared,) = session.attribute_agreement(link, [("title", "name")])
    assert (compared.error, compared.joined_rows) == (None, 3)

    history = session.history_check("main.album", "artist_id", "album_id", "born")
    assert (history.error, history.interval_count) == ("BinderException", 0)

    # Only the pair that fails is lost.
    lost, kept = session.dependencies(
        [("main.album", "gone", "title"), ("main.album", "album_id", "artist_id")]
    )
    assert (lost.error, lost.row_count) == ("BinderException", 0)
    assert (kept.error, kept.row_count) == (None, 5)


def test_composite_containment(session: DuckDbProbeSession) -> None:
    (result,) = session.containment(
        [
            _candidate(
                "main.album", ("artist_id", "album_id"), "main.album", ("artist_id", "album_id")
            )
        ]
    )
    assert (result.dependent_distinct, result.ratio) == (4, 1.0)


def test_composite_dependent_sets_are_dropped_after_use(session: DuckDbProbeSession) -> None:
    def distinct_tables() -> int:
        row = session._connection.execute(
            "SELECT count(*) FROM duckdb_tables() WHERE table_name LIKE 'distinct_%'"
        ).fetchone()
        assert row is not None
        return int(row[0])

    (result,) = session.containment(
        [
            _candidate(
                "main.album", ("album_id", "artist_id"), "main.album", ("artist_id", "album_id")
            )
        ]
    )
    # The dependent pair was made for this one candidate and dropped: only cached sets remain.
    assert result.dependent_distinct == 4
    assert distinct_tables() == len(session._distincts)


def test_key_check(session: DuckDbProbeSession) -> None:
    assert session.key_check("main.artist", ("artist_id",)).is_unique
    album_id = session.key_check("main.album", ("album_id",))
    assert (album_id.row_count, album_id.distinct_count, album_id.is_unique) == (5, 4, False)
    title = session.key_check("main.album", ("title",))
    assert (title.rows_with_null, title.is_unique) == (1, False)
    assert session.key_check("main.album", ("album_id", "title")).is_unique is False


@pytest.mark.parametrize(
    ("asset", "columns"),
    [
        ("main.artist", ("artist_id",)),
        ("main.album", ("album_id",)),
        ("main.album", ("title",)),
        ("main.album", ("album_id", "title")),
        ("main.album", ("album_id", "artist_id")),
    ],
)
def test_is_key_agrees_with_key_check(
    session: DuckDbProbeSession, asset: str, columns: tuple[str, ...]
) -> None:
    assert session.is_key(asset, columns) == session.key_check(asset, columns).is_unique


def test_the_dependency_sample_is_chosen_by_content_not_row_order(tmp_path: Path) -> None:
    rows = [(i, f"v{i % 7}") for i in range(300)]
    samples = []
    for name, ordered in (("forward", rows), ("backward", rows[::-1])):
        path = tmp_path / f"{name}.db"
        with sqlite3.connect(path) as connection:
            connection.execute("CREATE TABLE t (a INTEGER, b TEXT)")
            connection.executemany("INSERT INTO t VALUES (?, ?)", ordered)
        connection.close()
        source = new_data_source(
            id=uuid4(),
            name=name,
            url=f"sqlite:///{path.as_posix()}",
            password_env=None,
            added_at=datetime.now(UTC),
        )
        with (
            patch("schema_archaeologist.infrastructure.probe._DEPENDENCY_SAMPLE", 40),
            DuckDbDataProbe().open(source, None) as probe,
        ):
            assert isinstance(probe, DuckDbProbeSession)
            sample = probe._sample("main.t")
            query = f"SELECT * FROM {sample}"  # noqa: S608 - the probe's own quoted name
            samples.append(sorted(probe._connection.execute(query).fetchall()))
    assert len(samples[0]) == 40
    assert samples[0] == samples[1]


def test_the_dependency_sample_hashes_whole_rows_when_a_column_is_named_t(
    tmp_path: Path,
) -> None:
    # A column named like a row alias would be hashed alone, and the sample would hold one
    # of its two values only.
    path = tmp_path / "t.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE x (a INTEGER, t INTEGER)")
        connection.executemany("INSERT INTO x VALUES (?, ?)", [(i, i % 2) for i in range(300)])
    connection.close()
    source = new_data_source(
        id=uuid4(),
        name="t",
        url=f"sqlite:///{path.as_posix()}",
        password_env=None,
        added_at=datetime.now(UTC),
    )
    with (
        patch("schema_archaeologist.infrastructure.probe._DEPENDENCY_SAMPLE", 40),
        DuckDbDataProbe().open(source, None) as probe,
    ):
        assert isinstance(probe, DuckDbProbeSession)
        sample = probe._sample("main.x")
        query = f"SELECT DISTINCT t FROM {sample}"  # noqa: S608 - the probe's own quoted name
        assert len(probe._connection.execute(query).fetchall()) == 2


def test_is_key_rejects_from_its_slice_without_a_full_check(tmp_path: Path) -> None:
    path = tmp_path / "copies.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE t (a INTEGER, b TEXT)")
        # Every pair twice: some pair's hash falls in the slice, with its copy.
        rows = [(i, f"v{i}") for i in range(500)]
        connection.executemany("INSERT INTO t VALUES (?, ?)", rows + rows)
    connection.close()
    source = new_data_source(
        id=uuid4(),
        name="copies",
        url=f"sqlite:///{path.as_posix()}",
        password_env=None,
        added_at=datetime.now(UTC),
    )
    with DuckDbDataProbe().open(source, None) as probe:
        assert isinstance(probe, DuckDbProbeSession)
        with patch.object(DuckDbProbeSession, "key_check", side_effect=AssertionError):
            assert probe.is_key("main.t", ("a", "b")) is False


def test_key_check_counts_by_hash_past_the_exact_gap(tmp_path: Path) -> None:
    path = tmp_path / "many.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE t (a INTEGER, b TEXT)")
        connection.executemany(
            "INSERT INTO t VALUES (?, ?)", [(i % 40, f"v{i % 3}") for i in range(200)]
        )
    connection.close()
    source = new_data_source(
        id=uuid4(),
        name="many",
        url=f"sqlite:///{path.as_posix()}",
        password_env=None,
        added_at=datetime.now(UTC),
    )
    with DuckDbDataProbe().open(source, None) as probe:
        check = probe.key_check("main.t", ("a", "b"))
    # 200 rows, 120 distinct pairs: a gap of 80, past the exact recount.
    assert (check.row_count, check.distinct_count, check.is_unique) == (200, 120, False)


def test_a_session_spills_past_its_memory_limit_into_a_folder_of_its_own(
    session: DuckDbProbeSession,
) -> None:
    connection = session._connection
    (limit,) = connection.execute("SELECT current_setting('memory_limit')").fetchone() or ()
    (spill,) = connection.execute("SELECT current_setting('temp_directory')").fetchone() or ()
    assert limit == "3.7 GiB"  # DuckDB shows "4GB" in GiB
    assert Path(spill).is_dir()
    assert Path(spill).name.startswith("datafoundry-probe-")


def test_the_spill_folder_is_removed_with_the_session(tmp_path: Path) -> None:
    path = tmp_path / "one.db"
    sqlite3.connect(path).close()
    source = new_data_source(
        id=uuid4(),
        name="one",
        url=f"sqlite:///{path.as_posix()}",
        password_env=None,
        added_at=datetime.now(UTC),
    )
    with DuckDbDataProbe().open(source, None) as probe:
        (spill,) = (
            probe._connection.execute("SELECT current_setting('temp_directory')").fetchone() or ()
        )
    assert not Path(spill).exists()


def test_attachment_is_read_only(session: DuckDbProbeSession) -> None:
    import duckdb

    with pytest.raises(duckdb.Error, match=r"read-only|read only"):
        session._connection.execute("CREATE TABLE src.main.intruder (x INTEGER)")


def test_mismatched_candidate_widths_are_rejected() -> None:
    with pytest.raises(ValueError, match="same, non-zero number"):
        _candidate("a.b", ("x", "y"), "a.c", ("x",))


@pytest.mark.parametrize(
    ("dependent", "missing", "holds"),
    [
        (100, 10, True),  # 0.90
        (100, 11, False),
        (4, 1, True),  # one stray value among a few
        (2, 1, True),
        (3, 2, False),
        (1, 1, False),  # nothing left found
        (0, 0, False),
    ],
)
def test_containment_holds_at_the_bar_or_with_one_missing_value(
    dependent: int, missing: int, holds: bool
) -> None:
    result = Containment(
        candidate=_candidate("a.b", ("x",), "a.c", ("y",)),
        dependent_distinct=dependent,
        missing_distinct=missing,
    )
    assert result.holds(0.9) is holds


@given(st.integers(0, 1000), st.integers(0, 1000))
def test_ratio_is_a_share_of_dependent_values(dependent: int, missing: int) -> None:
    missing = min(missing, dependent)
    result = Containment(
        candidate=_candidate("a.b", ("x",), "a.c", ("y",)),
        dependent_distinct=dependent,
        missing_distinct=missing,
    )
    if dependent == 0:
        assert result.ratio is None
    else:
        assert result.ratio is not None
        assert 0.0 <= result.ratio <= 1.0
        assert (result.ratio == 1.0) == (missing == 0)


@given(st.integers(0, 50), st.integers(0, 50), st.integers(0, 50))
def test_unique_needs_no_nulls_and_no_duplicates(rows: int, nulls: int, distinct: int) -> None:
    check = KeyCheck(
        asset="a.b", columns=("x",), row_count=rows, rows_with_null=nulls, distinct_count=distinct
    )
    assert check.is_unique == (nulls == 0 and distinct == rows)


def test_profile_of_empty_asset(tmp_path: Path) -> None:
    path = tmp_path / "empty.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE t (x INTEGER)")
    connection.close()
    source = new_data_source(
        id=uuid4(),
        name="e",
        url=f"sqlite:///{path.as_posix()}",
        password_env=None,
        added_at=datetime.now(UTC),
    )
    structure = SqlAlchemySchemaReader().read(source, None)
    with DuckDbDataProbe().open(source, None) as probe:
        (profile,) = probe.profile(structure.assets)
    assert profile.row_count == 0
    assert profile.columns[0].min_value is None
    assert profile.columns[0].mean_length is None


def test_a_sqlite_source_is_not_read_at_one_moment_and_its_writers_are_not_locked_out(
    tmp_path: Path, orphans_after_a_write: Callable[..., int]
) -> None:
    """The limit THREAT_MODEL.md and USAGE.md state: analyze a copy of a live SQLite file."""
    path = tmp_path / "live.db"
    writer = sqlite3.connect(path, timeout=1, isolation_level=None)
    writer.execute("CREATE TABLE customer (id INTEGER)")
    writer.execute("CREATE TABLE orders (customer_id INTEGER)")
    writer.execute("INSERT INTO customer VALUES (1), (2)")
    writer.execute("INSERT INTO orders VALUES (1), (2)")
    source = new_data_source(
        id=uuid4(),
        name="live",
        url=f"sqlite:///{path.as_posix()}",
        password_env=None,
        added_at=datetime.now(UTC),
    )

    def write() -> None:
        writer.execute("INSERT INTO customer VALUES (99)")
        writer.execute("INSERT INTO orders VALUES (99)")

    assert orphans_after_a_write(source, None, "main", write) == 1
    writer.close()
