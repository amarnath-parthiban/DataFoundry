"""Benchmark harness: stripping, pinned downloads, ground truth and metrics."""

import hashlib
import io
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schema_archaeologist.domain.profiles import InclusionCandidate
from schema_archaeologist.domain.sources import DataSource, new_data_source
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.evaluation import benchmarks, metrics, postgres
from schema_archaeologist.evaluation.benchmarks import (
    Benchmark,
    BenchmarkError,
    DownloadSource,
    TpchSource,
)
from schema_archaeologist.evaluation.strip import strip_sqlite
from schema_archaeologist.infrastructure.probe import DuckDbDataProbe
from schema_archaeologist.infrastructure.reflection import SqlAlchemySchemaReader

DECLARED = """
CREATE TABLE artist (artist_id INTEGER PRIMARY KEY, name NVARCHAR(120) NOT NULL UNIQUE);
CREATE TABLE album (
    album_id INTEGER PRIMARY KEY,
    artist_id INTEGER NOT NULL REFERENCES artist (artist_id),
    price NUMERIC(10, 2)
);
CREATE TABLE album_tag (album_id INTEGER REFERENCES album, tag TEXT, PRIMARY KEY (album_id, tag));
CREATE INDEX album_artist ON album (artist_id);
CREATE VIEW names AS SELECT name FROM artist;
INSERT INTO artist VALUES (1, 'AC/DC'), (2, 'Accept');
INSERT INTO album VALUES (10, 1, 9.99), (11, 2, NULL);
INSERT INTO album_tag VALUES (10, 'rock'), (10, 'live');
"""


def _source(path: Path) -> object:
    return new_data_source(
        id=uuid4(),
        name="b",
        url=f"sqlite:///{path.as_posix()}",
        password_env=None,
        added_at=datetime.now(UTC),
    )


def _read(path: Path) -> SnapshotStructure:
    return SqlAlchemySchemaReader().read(_source(path), None)  # type: ignore[arg-type]


def _database(tmp_path: Path) -> Path:
    path = tmp_path / "declared.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(DECLARED)
    connection.close()
    return path


def test_strip_removes_declarations_and_keeps_columns_and_data(tmp_path: Path) -> None:
    original = _database(tmp_path)
    stripped = tmp_path / "stripped.db"
    strip_sqlite(original, stripped)

    before, after = _read(original), _read(stripped)
    assert before.keys
    assert before.relationships
    assert after.keys == ()
    assert after.relationships == ()
    tables = [a for a in before.assets if a.kind == "table"]
    assert [a for a in after.assets if a.kind == "table"] == tables
    with sqlite3.connect(stripped) as connection:
        assert connection.execute("SELECT * FROM album ORDER BY album_id").fetchall() == [
            (10, 1, 9.99),
            (11, 2, None),
        ]
    connection.close()


def test_derived_ground_truth_follows_the_counting_rule(tmp_path: Path) -> None:
    truth = benchmarks.derive_ground_truth("declared", _read(_database(tmp_path)))
    assert {(k.asset, k.columns) for k in truth.keys} == {
        ("main.artist", ("artist_id",)),
        ("main.artist", ("name",)),
        ("main.album", ("album_id",)),
        ("main.album_tag", ("album_id", "tag")),
    }
    assert {r.describe() for r in truth.relationships} == {
        "main.album (artist_id) -> main.artist (artist_id)",
        "main.album_tag (album_id) -> main.album (album_id)",
    }


def _download(sha256: str | None) -> DownloadSource:
    return DownloadSource(
        kind="download",
        url="https://example.invalid/x.db",
        filename="x.db",
        sha256=sha256,
        license="MIT",
    )


def test_fetch_refuses_unpinned_and_mismatched_downloads(tmp_path: Path) -> None:
    payload = b"benchmark bytes"
    digest = hashlib.sha256(payload).hexdigest()

    def opener(url: str) -> io.BytesIO:
        return io.BytesIO(payload)

    with pytest.raises(BenchmarkError, match=f"not pinned. Its sha256 is {digest}"):
        benchmarks.fetch(_download(None), tmp_path, opener)
    with pytest.raises(BenchmarkError, match="expected 00"):
        benchmarks.fetch(_download("00" * 32), tmp_path, opener)
    assert not (tmp_path / "downloads" / "x.db").exists()
    assert benchmarks.fetch(_download(digest), tmp_path, opener).read_bytes() == payload


def test_downloads_must_use_https() -> None:
    with pytest.raises(BenchmarkError, match="https"):
        benchmarks._https_only("http://example.invalid/x.db")


def test_a_download_redirected_away_from_https_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    redirected = io.BytesIO(b"data")
    redirected.geturl = lambda: "http://example.invalid/x.db"  # type: ignore[attr-defined]
    monkeypatch.setattr("urllib.request.urlopen", lambda *_, **__: redirected)
    with pytest.raises(BenchmarkError, match="after any redirect"):
        benchmarks._https_only("https://example.invalid/x.db")
    assert redirected.closed


def test_packaged_benchmarks_load() -> None:
    counts = {
        name: (
            len(b.ground_truth.keys),
            len(b.ground_truth.relationships),
            len(b.undeclared_but_valid.relationships),
        )
        for name in benchmarks.benchmark_names()
        for b in [benchmarks.load_benchmark(name)]
    }
    assert counts == {
        "adventureworks": (69, 90, 4),
        "chinook": (11, 11, 0),
        "employees": (7, 6, 1),
        "northwind": (14, 13, 0),
        "pagila": (17, 18, 4),
        "tpch": (8, 10, 0),
    }


def _assert_ground_truth_holds(benchmark: Benchmark, path: Path) -> None:
    _assert_truth_holds_in(benchmark, _read(path), _source(path), None)  # type: ignore[arg-type]


def _assert_truth_holds_in(
    benchmark: Benchmark, structure: SnapshotStructure, source: DataSource, password: str | None
) -> None:
    """Every true Key is unique and every true or undeclared-but-valid Relationship fully
    contained, in the stripped data."""
    assert structure.keys == ()
    assert structure.relationships == ()
    columns = {(a.qualified_name, c.name) for a in structure.assets for c in a.columns}
    with DuckDbDataProbe().open(source, password) as probe:
        for key in benchmark.ground_truth.keys:
            assert {(key.asset, c) for c in key.columns} <= columns
            assert probe.key_check(key.asset, key.columns).is_unique, key
        results = probe.containment(
            [
                InclusionCandidate(
                    dependent_asset=r.from_asset,
                    dependent_columns=r.from_columns,
                    referenced_asset=r.to_asset,
                    referenced_columns=r.to_columns,
                )
                for r in (
                    *benchmark.ground_truth.relationships,
                    *(n.relationship for n in benchmark.undeclared_but_valid.relationships),
                )
            ]
        )
    # missing_distinct, not ratio: an empty or all-NULL column (Northwind's
    # customer_customer_demo, Pagila's film.original_language_id) holds vacuously.
    bad = [r for r in results if r.error or r.missing_distinct]
    assert not bad, bad


def test_tpch_ground_truth_holds_on_generated_data(tmp_path: Path) -> None:
    # At the benchmark's own scale: below about SF 0.01, dbgen repeats partsupp key pairs.
    tpch = benchmarks.load_benchmark("tpch")
    assert tpch.source == TpchSource(kind="tpch", scale_factor=0.01, license=tpch.source.license)
    path = benchmarks.prepare(tpch, tmp_path)
    assert path.name == "tpch-sf0.01.db"
    assert benchmarks.prepare(tpch, tmp_path) == path  # built once
    _assert_ground_truth_holds(tpch, path)


@pytest.mark.benchmark
def test_chinook_download_matches_its_ground_truth() -> None:
    chinook = benchmarks.load_benchmark("chinook")
    assert isinstance(chinook.source, DownloadSource)
    original = benchmarks.fetch(chinook.source, benchmarks.benchmark_dir())
    derived = benchmarks.derive_ground_truth("chinook", _read(original))
    assert {(k.asset, frozenset(k.columns)) for k in derived.keys} == {
        (k.asset, frozenset(k.columns)) for k in chinook.ground_truth.keys
    }
    assert set(derived.relationships) == set(chinook.ground_truth.relationships)
    _assert_ground_truth_holds(chinook, benchmarks.prepare(chinook))


@pytest.mark.benchmark
@pytest.mark.parametrize("name", ["northwind", "pagila", "adventureworks", "employees"])
def test_postgres_download_matches_its_ground_truth(name: str) -> None:
    server_url = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
    if not server_url:
        pytest.skip("DATAFOUNDRY_BENCHMARK_DATABASE_URL is not set.")
    benchmark = benchmarks.load_benchmark(name)
    derived = benchmarks.derive_ground_truth(
        name, postgres.declared_structure(benchmark, server_url)
    )
    assert {(k.asset, frozenset(k.columns)) for k in derived.keys} == {
        (k.asset, frozenset(k.columns)) for k in benchmark.ground_truth.keys
    }
    assert set(derived.relationships) == set(benchmark.ground_truth.relationships)
    prepared = postgres.prepare_postgres(benchmark, server_url)
    structure = SqlAlchemySchemaReader().read(prepared.source, prepared.password)
    _assert_truth_holds_in(benchmark, structure, prepared.source, prepared.password)


def test_scores_count_neutral_predictions_separately() -> None:
    tpch = benchmarks.load_benchmark("tpch")
    truth = tpch.ground_truth
    neutral = benchmarks.UndeclaredButValid.model_validate(
        {
            "relationships": [
                {
                    "relationship": {
                        "from_asset": "main.orders",
                        "from_columns": ["o_custkey"],
                        "to_asset": "main.nation",
                        "to_columns": ["n_nationkey"],
                    },
                    "justification": "test entry",
                }
            ]
        }
    )
    perfect = [
        metrics.relationship_id(r.from_asset, r.from_columns, r.to_asset, r.to_columns)
        for r in truth.relationships
    ]
    extra = metrics.relationship_id("main.orders", ["o_custkey"], "main.nation", ["n_nationkey"])
    wrong = metrics.relationship_id("main.orders", ["o_orderkey"], "main.part", ["p_partkey"])

    score, false_positives, false_negatives = metrics.score_relationships(
        [*perfect[1:], extra, wrong], truth, neutral
    )
    assert (score.true_positives, score.false_positives, score.false_negatives) == (9, 1, 1)
    assert score.neutral == 1
    assert false_positives == {wrong}
    assert false_negatives == {perfect[0]}
    assert score.precision == pytest.approx(0.9)

    key_score, _, _ = metrics.score_keys(
        [metrics.key_id(k.asset, reversed(k.columns)) for k in truth.keys], truth.keys
    )
    assert key_score.f1 == 1.0


def test_composite_relationship_matches_by_column_pairing() -> None:
    a = metrics.relationship_id("t.l", ["p", "s"], "t.ps", ["pk", "sk"])
    assert a == metrics.relationship_id("t.l", ["s", "p"], "t.ps", ["sk", "pk"])
    assert a != metrics.relationship_id("t.l", ["p", "s"], "t.ps", ["sk", "pk"])


counts = st.integers(0, 50)


@given(counts, counts, counts, counts, counts, counts)
def test_scores_are_ratios_and_pool_by_summing_counts(
    tp: int, fp: int, fn: int, tp2: int, fp2: int, fn2: int
) -> None:
    a = metrics.Score(true_positives=tp, false_positives=fp, false_negatives=fn)
    b = metrics.Score(true_positives=tp2, false_positives=fp2, false_negatives=fn2)
    pooled = a + b
    for score in (a, b, pooled):
        assert 0.0 <= score.precision <= 1.0
        assert 0.0 <= score.recall <= 1.0
        assert min(score.precision, score.recall) <= score.f1 + 1e-12
        assert score.f1 <= max(score.precision, score.recall) + 1e-12
    assert pooled.true_positives == tp + tp2
