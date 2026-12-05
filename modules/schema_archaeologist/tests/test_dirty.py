"""Dirty variants: which Relationships get orphans, how they are injected on PostgreSQL, and how
the harness scores them; and the feature ablation."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy.engine import make_url

from schema_archaeologist.domain.claims import Finding
from schema_archaeologist.domain.features import KEY_FEATURES, RELATIONSHIP_FEATURES
from schema_archaeologist.domain.findings import dead_columns
from schema_archaeologist.domain.profiles import AssetProfile, ColumnProfile
from schema_archaeologist.domain.sources import new_data_source
from schema_archaeologist.domain.structure import DeclaredRelationship
from schema_archaeologist.evaluation import benchmarks, dirty, harness, postgres, training
from schema_archaeologist.evaluation.benchmarks import GroundTruth, PreparedDatabase, TrueKey
from schema_archaeologist.evaluation.metrics import Score, relationship_id
from schema_archaeologist.infrastructure.reflection import SqlAlchemySchemaReader


def _link(f: str, fc: str, t: str, tc: str) -> DeclaredRelationship:
    return DeclaredRelationship(from_asset=f, from_columns=(fc,), to_asset=t, to_columns=(tc,))


def _benchmark(name: str = "shop", schema: str = "s") -> benchmarks.Benchmark:
    truth = GroundTruth(
        database=name,
        keys=(
            TrueKey(asset=f"{schema}.teacher", columns=("teacher_id",)),
            TrueKey(asset=f"{schema}.course", columns=("course_id",)),
            TrueKey(asset=f"{schema}.course", columns=("code",)),
            TrueKey(asset=f"{schema}.seat", columns=("student_id", "course_id")),
        ),
        relationships=(
            _link(f"{schema}.course", "teacher_id", f"{schema}.teacher", "teacher_id"),
            _link(f"{schema}.student", "homeroom", f"{schema}.teacher", "teacher_id"),
            _link(f"{schema}.student", "course_code", f"{schema}.course", "code"),
            _link(f"{schema}.seat", "course_id", f"{schema}.course", "course_id"),  # in a Key
            DeclaredRelationship(
                from_asset=f"{schema}.pair",
                from_columns=("a", "b"),
                to_asset=f"{schema}.seat",
                to_columns=("student_id", "course_id"),
            ),
        ),
    )
    return benchmarks.load_benchmark("tpch").model_copy(
        update={
            "name": name,
            "ground_truth": truth,
            "undeclared_but_valid": benchmarks.UndeclaredButValid(),
        }
    )


def _column(type_name: str = "integer", non_null: int = 100, max_length: int | None = None):  # type: ignore[no-untyped-def]
    return dirty.Column(type_name, max_length, non_null, non_null // 2)


def test_only_single_column_links_outside_keys_with_enough_rows_and_a_usable_type_qualify() -> None:
    columns = {
        ("s.course", "teacher_id"): _column(),
        ("s.student", "homeroom"): _column(non_null=19),  # one row would be over 5%
        ("s.student", "course_code"): _column("character varying(10)"),
        ("s.seat", "course_id"): _column(),
    }
    assert [r.from_columns for r in dirty.eligible(_benchmark(), columns)] == [
        ("teacher_id",),
        ("course_code",),
    ]
    columns[("s.student", "course_code")] = _column("character(2)", max_length=2)
    columns[("s.course", "teacher_id")] = _column("numeric(10,0)")
    assert dirty.eligible(_benchmark(), columns) == []


def test_the_draw_is_seeded_violates_one_and_orphans_a_third_of_the_rest() -> None:
    benchmark = _benchmark()
    columns = {
        ("s.course", "teacher_id"): _column(),
        ("s.student", "homeroom"): _column(),
        ("s.student", "course_code"): _column("text"),
    }
    orphaned, violated = dirty.draw(benchmark, columns, seed=3)
    assert dirty.draw(benchmark, columns, seed=3) == (orphaned, violated)
    assert violated is not None
    assert len(orphaned) == 1  # max(1, round(2 / 3))
    assert violated[0] not in [r for r, _ in orphaned]
    assert all(rate in (0.01, 0.02, 0.03, 0.04, 0.05) for _, rate in [*orphaned, violated])
    assert dirty.draw(benchmark, {}, seed=3) == ([], None)


def test_a_missed_injected_relationship_is_dirty_data() -> None:
    benchmark = _benchmark()
    link = relationship_id("s.course", ["teacher_id"], "s.teacher", ["teacher_id"])
    assert harness._classify_link(link, "false negative", benchmark, {}, {link}) == "dirty data"
    assert harness._classify_link(link, "false negative", benchmark, {}) == "unclassified"


def test_a_dropped_feature_is_not_fit_and_weighs_nothing() -> None:
    examples = [
        training.Example(features={n: float(i % 2) for n in KEY_FEATURES}, label=bool(i % 2))
        for i in range(10)
    ]
    full = training._fit([examples], KEY_FEATURES, "Key")
    without = training._fit([examples], KEY_FEATURES, "Key", drop="width")
    assert set(without.weights) == set(full.weights) == set(KEY_FEATURES)
    assert without.weights["width"] == 0.0 != full.weights["width"]
    with pytest.raises(training.TrainingError, match="Unknown feature"):
        training.fit([], "v", drop="nope")


def test_the_ablation_drops_every_feature_once(
    tmp_path: Path, school: tuple[benchmarks.Benchmark, Path]
) -> None:
    tpch = benchmarks.load_benchmark("tpch")
    report = harness.evaluate_prepared(
        [(tpch, benchmarks.prepare(tpch, tmp_path)), school], trace_id="e" * 32
    )
    assert [(r.model, r.feature) for r in report.ablation] == [
        *(("relationship", f) for f in RELATIONSHIP_FEATURES),
        *(("key", f) for f in KEY_FEATURES),
    ]
    for row in report.ablation:
        assert row.delta_relationship_f1 == pytest.approx(
            row.relationship_f1 - report.pooled_relationships.f1
        )
        assert row.delta_ece == pytest.approx(row.ece - report.calibration.ece)
    assert (report.dirty, report.pooled_orphan_findings) == ((), None)  # SQLite: no variants
    without = harness.evaluate_prepared(
        [(tpch, benchmarks.prepare(tpch, tmp_path)), school], trace_id="e" * 32, ablation=False
    )
    assert without.ablation == ()


def _profile(asset: str, column: str, rows: int, distinct: int) -> AssetProfile:
    profile = ColumnProfile(
        asset=asset,
        column=column,
        null_count=0,
        distinct_count=distinct,
        min_value=None,
        max_value=None,
        min_length=None,
        max_length=None,
        mean_length=None,
    )
    return AssetProfile(asset=asset, row_count=rows, columns=(profile,))


def test_a_dead_column_already_dead_on_the_clean_copy_is_neutral() -> None:
    def found(*profiles: AssetProfile) -> list[Finding]:
        return dead_columns(profiles)

    killed = dirty.DeadColumn(asset="s.t", column="a", rows=50)
    manifest = dirty.DirtyManifest(seed=8, orphaned=(), violated=None, dead=killed)
    natural, other = _profile("s.n", "x", 50, 1), _profile("s.o", "y", 50, 1)
    variant = found(_profile("s.t", "a", 50, 1), natural, other)
    score = harness.dead_column_score(variant, [natural, _profile("s.o", "y", 50, 9)], manifest)
    assert (score.true_positives, score.false_positives, score.false_negatives, score.neutral) == (
        1,
        1,  # s.o (y) became dead without being injected
        0,
        1,
    )
    missed = harness.dead_column_score(found(natural), [natural], manifest)
    assert (missed.true_positives, missed.false_negatives, missed.neutral) == (0, 1, 1)


def _finding(kind: str, asset: str, columns: tuple[str, ...], **more: object) -> Finding:
    return Finding.model_validate(
        {
            "id": uuid4(),
            "finding": kind,
            "asset": asset,
            "columns": columns,
            "confidence": 1.0,
            "evidence": {},
            "message": "m",
        }
        | more
    )


def test_each_new_finding_kind_is_scored_against_its_injected_fault_with_natural_ones_neutral() -> (
    None
):
    manifest = dirty.DirtyManifest(
        seed=8,
        orphaned=(),
        violated=None,
        dead=None,
        history=dirty.History(
            asset="s.h", entity="e", start="a", end="b", rows=90, overlaps=1, gaps=1
        ),
        denormalized=dirty.Denormalized(asset="s.t", determinant="city", dependent="d", rows=50),
    )
    natural = _finding("history_gap_or_overlap", "s.old", ("e", "a", "b"))
    clean = [natural, _finding("denormalized_columns", "s.t", ("city", "state"))]
    variant = [
        natural,
        _finding("history_gap_or_overlap", "s.h", ("e", "a", "b")),
        _finding("denormalized_columns", "s.t", ("city", "d", "state")),  # the same determinant
        _finding("denormalized_columns", "s.u", ("zip", "x")),  # new, not injected
    ]
    scores = harness.finding_kind_scores(variant, clean, manifest)

    assert counts_of(scores, "history_gap_or_overlap") == (1, 0, 0, 1)
    assert counts_of(scores, "denormalized_columns") == (1, 1, 0, 0)
    assert counts_of(scores, "duplicated_attribute") == (
        0,
        0,
        0,
        0,
    )  # nothing injected, nothing found
    missed = harness.finding_kind_scores([], clean, manifest)
    assert counts_of(missed, "history_gap_or_overlap") == (0, 0, 1, 0)


def counts_of(scores: dict[str, Score], kind: str) -> tuple[int, int, int, int]:
    s = scores[kind]
    return s.true_positives, s.false_positives, s.false_negatives, s.neutral


_SHOP = """
    CREATE SCHEMA s;
    CREATE TABLE s.teacher (teacher_id integer, name text);
    CREATE TABLE s.course (course_id integer, code varchar(10), teacher_id integer);
    CREATE TABLE s.student (student_id integer, homeroom integer, course_code varchar(10));
    CREATE TABLE s.seat (student_id integer, course_id integer);
    CREATE TABLE s.pair (a integer, b integer);
    INSERT INTO s.teacher SELECT i, 't' || i FROM generate_series(1, 10) i;
    INSERT INTO s.course SELECT i, 'c' || i, 1 + i % 10 FROM generate_series(1, 40) i;
    INSERT INTO s.student SELECT i, 1 + i % 10, 'c' || (1 + i % 40) FROM generate_series(1, 200) i;
    INSERT INTO s.seat SELECT i, 1 + i % 40 FROM generate_series(1, 200) i;
"""


_WIDE = """
    CREATE SCHEMA w;
    CREATE TABLE w.region (region_id integer, region_name text, country text);
    CREATE TABLE w.site (site_id integer, region_id integer, visits integer, rank integer);
    CREATE TABLE w.bridge (site_id integer, region_id integer);
    INSERT INTO w.region SELECT i, 'r' || i, 'k' || (i % 5) FROM generate_series(1, 60) i;
    INSERT INTO w.site SELECT i, 1 + i % 60, 1000 + i % 7, 2000 + i % 13
        FROM generate_series(1, 200) i;
    INSERT INTO w.bridge SELECT i, 1 + i % 60 FROM generate_series(1, 200) i;
"""


def _wide_benchmark(name: str) -> benchmarks.Benchmark:
    """Two parents' worth of free columns: the draw can take a suspicious link, a duplicate and a
    dependency whichever one the dead column takes."""
    truth = GroundTruth(
        database=name,
        keys=(
            TrueKey(asset="w.region", columns=("region_id",)),
            TrueKey(asset="w.site", columns=("site_id",)),
            TrueKey(asset="w.bridge", columns=("site_id", "region_id")),
        ),
        relationships=(
            _link("w.site", "region_id", "w.region", "region_id"),
            _link("w.bridge", "region_id", "w.region", "region_id"),  # in a Key: left alone
        ),
    )
    return benchmarks.load_benchmark("tpch").model_copy(
        update={
            "name": name,
            "ground_truth": truth,
            "undeclared_but_valid": benchmarks.UndeclaredButValid(),
        }
    )


@pytest.fixture
def clean(postgres_url: str) -> Iterator[tuple[benchmarks.Benchmark, PreparedDatabase, str]]:
    """A stripped benchmark database of our own, and the dirty variant's name to drop after."""
    yield from _clean(postgres_url, _SHOP, _benchmark)


@pytest.fixture
def wide(postgres_url: str) -> Iterator[tuple[benchmarks.Benchmark, PreparedDatabase, str]]:
    yield from _clean(postgres_url, _WIDE, _wide_benchmark)


def _clean(
    postgres_url: str, script: str, make: Callable[[str], benchmarks.Benchmark]
) -> Iterator[tuple[benchmarks.Benchmark, PreparedDatabase, str]]:
    server = make_url(postgres_url)
    name = f"t{uuid4().hex[:10]}"
    database = f"datafoundry_test_{name}"
    with psycopg.connect(postgres._conninfo(server), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{database}"'.encode())
    url = server.set(database=database)
    with psycopg.connect(postgres._conninfo(url), autocommit=True) as connection:
        connection.execute(script.encode())
    source = new_data_source(
        id=uuid4(),
        name=name,
        url=postgres._without_password(url),
        password_env=None,
        added_at=datetime.now(UTC),
    )
    password = url.password if isinstance(url.password, str) else None
    prepared = PreparedDatabase(
        source=source, password=password, sha256=uuid4().hex * 2, engine="postgresql"
    )
    variant = f"datafoundry_bench_{name}_dirty_{dirty.identity(prepared)[:12]}"
    try:
        yield make(name), prepared, variant
    finally:
        with psycopg.connect(postgres._conninfo(server), autocommit=True) as admin:
            for drop in (variant, database):
                admin.execute(f'DROP DATABASE IF EXISTS "{drop}" WITH (FORCE)'.encode())


def _orphans(url: str, r: DeclaredRelationship) -> int:
    with psycopg.connect(url) as connection:
        found = connection.execute(
            f"SELECT count(*) FROM {r.from_asset} d WHERE NOT EXISTS ("  # noqa: S608
            f"SELECT 1 FROM {r.to_asset} t WHERE t.{r.to_columns[0]} = d.{r.from_columns[0]})"
            f" AND d.{r.from_columns[0]} IS NOT NULL"
        ).fetchone()
    assert found is not None
    return int(found[0])


@pytest.mark.postgres
def test_a_dirty_variant_has_the_recorded_orphans_one_violated_declaration_and_a_dead_column(
    clean: tuple[benchmarks.Benchmark, PreparedDatabase, str], postgres_url: str
) -> None:
    benchmark, prepared, name = clean
    variant = dirty.prepare_dirty(benchmark, prepared, postgres_url)
    manifest = variant.manifest
    assert make_url(variant.prepared.source.url).database == name
    assert len(manifest.orphaned) == 1
    assert manifest.violated is not None
    dirty_url = postgres._conninfo(make_url(postgres_url).set(database=name))
    clean_url = postgres._conninfo(
        make_url(postgres_url).set(database=f"datafoundry_test_{benchmark.name}")
    )
    for injection in (*manifest.orphaned, manifest.violated):
        assert 1 <= injection.rows <= 0.05 * injection.non_null
        assert _orphans(dirty_url, injection.relationship) == injection.rows
        assert _orphans(clean_url, injection.relationship) == 0  # the stripped copy is untouched
    # s.student (student_id) is the one column outside the true Keys and Relationships with 20
    # rows; s.teacher (name) has 10.
    assert manifest.dead == dirty.DeadColumn(asset="s.student", column="student_id", rows=200)
    # No other free column has 20 rows, so the shop has no duplicate, dependency or odd link.
    assert (manifest.suspicious, manifest.duplicated, manifest.denormalized) == (None, None, None)
    assert manifest.history == dirty.History(
        asset="s.datafoundry_history",
        entity="entity",
        start="valid_from",
        end="valid_to",
        rows=90,
        overlaps=1,
        gaps=1,
    )
    for url, values in ((dirty_url, 1), (clean_url, 200)):
        with psycopg.connect(url) as connection:
            found = connection.execute(
                "SELECT count(student_id), count(DISTINCT student_id) FROM s.student"
            ).fetchone()
        assert found == (200, values)

    structure = SqlAlchemySchemaReader().read(variant.prepared.source, variant.prepared.password)
    assert structure.relationships == (manifest.violated.relationship,)
    assert [(k.asset, k.columns) for k in structure.keys] == [
        (manifest.violated.relationship.to_asset, manifest.violated.relationship.to_columns)
    ]
    again = dirty.prepare_dirty(benchmark, prepared, postgres_url)
    assert again.manifest == manifest  # built once, then read back from the comment


@pytest.mark.postgres
def test_a_dirty_variant_holds_each_issue_39_fault_that_it_recorded(
    wide: tuple[benchmarks.Benchmark, PreparedDatabase, str], postgres_url: str
) -> None:
    benchmark, prepared, name = wide
    manifest = dirty.prepare_dirty(benchmark, prepared, postgres_url).manifest
    # The dead column takes one of four free columns, so at least two of the three kinds remain.
    found = [m for m in (manifest.suspicious, manifest.duplicated, manifest.denormalized) if m]
    assert len(found) >= 2
    assert manifest.history is not None
    url = postgres._conninfo(make_url(postgres_url).set(database=name))

    def one(query: str) -> tuple[int, ...]:
        with psycopg.connect(url) as connection:
            row = connection.execute(query.encode()).fetchone()
        assert row is not None
        return tuple(row)

    h = manifest.history
    assert one(f"SELECT count(*) FROM {h.asset}") == (h.rows,)  # noqa: S608
    if d := manifest.duplicated:
        r = d.relationship
        unequal = (
            f"SELECT count(*) FROM {r.from_asset} c JOIN {r.to_asset} p"  # noqa: S608
            f" ON c.{r.from_columns[0]} = p.{r.to_columns[0]}"
            f" WHERE c.{d.child_column} IS DISTINCT FROM p.{d.parent_column}"
        )
        assert one(unequal) == (0,)
    if n := manifest.denormalized:
        pairs = (
            f"SELECT count(*) FROM (SELECT DISTINCT {n.determinant}, {n.dependent} FROM {n.asset})"  # noqa: S608
        )
        groups = f"SELECT count(DISTINCT {n.determinant}) FROM {n.asset}"  # noqa: S608
        assert one(pairs) == one(groups)
    if s := manifest.suspicious:
        assert s.missing_distinct * 2 > s.dependent_distinct
        variant = dirty.prepare_dirty(benchmark, prepared, postgres_url).prepared
        structure = SqlAlchemySchemaReader().read(variant.source, variant.password)
        assert s.relationship in structure.relationships
