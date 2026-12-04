"""Joint selection, reconciliation and Findings, end to end on SQLite and on TPC-H."""

import sqlite3
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter

from schema_archaeologist import api
from schema_archaeologist.domain.candidates import KeyCandidate
from schema_archaeologist.domain.claims import Claim, Finding
from schema_archaeologist.domain.findings import dead_columns
from schema_archaeologist.domain.profiles import (
    AssetProfile,
    ColumnProfile,
    Containment,
    InclusionCandidate,
)
from schema_archaeologist.domain.scoring import Score, ScoredKey, ScoredRelationship
from schema_archaeologist.domain.selection import select
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.evaluation import benchmarks, metrics


def _score(confidence: float, **contributions: float) -> Score:
    return Score(confidence=confidence, features=dict(contributions), contributions=contributions)


def _link(
    dep: str, col: str, ref: str, key: str, confidence: float, **c: float
) -> ScoredRelationship:
    return ScoredRelationship(
        containment=Containment(
            candidate=InclusionCandidate(
                dependent_asset=dep,
                dependent_columns=(col,),
                referenced_asset=ref,
                referenced_columns=(key,),
            ),
            dependent_distinct=10,
            missing_distinct=1,
        ),
        score=_score(confidence, **c),
    )


def test_each_dependent_column_references_one_selected_key_and_losers_become_rivals() -> None:
    keys = [
        ScoredKey(key=KeyCandidate(asset="s.a", columns=("id",)), score=_score(0.9, n=1.0)),
        ScoredKey(key=KeyCandidate(asset="s.b", columns=("id",)), score=_score(0.8, n=1.0)),
        ScoredKey(key=KeyCandidate(asset="s.b", columns=("name",)), score=_score(0.1, n=0.0)),
    ]
    links = [
        _link("s.c", "a_id", "s.a", "id", 0.95, name=2.0, containment=1.0),
        _link("s.c", "a_id", "s.b", "id", 0.60, name=0.1, containment=1.0),
        _link("s.c", "a_id", "s.b", "name", 0.99, name=3.0, containment=1.0),  # key not selected
        _link("s.c", "x", "s.a", "id", 0.20, name=0.0, containment=1.0),  # too unlikely
    ]
    selection = select(
        keys,
        links,
        SnapshotStructure(assets=()),
        min_key_confidence=0.5,
        min_relationship_confidence=0.5,
    )

    assert [(k.asset, k.columns) for k in selection.keys] == [("s.a", ("id",)), ("s.b", ("id",))]
    assert selection.keys[1].evidence.rivals[0].subject == "s.b (name)"
    (link,) = selection.relationships
    assert link.describe() == "s.c (a_id) -> s.a (id)"
    assert link.confidence == 0.95
    assert [r.subject for r in link.evidence.rivals] == [
        "s.c (a_id) -> s.b (name)",
        "s.c (a_id) -> s.b (id)",
    ]
    assert link.evidence.rivals[1].lost_on == "name"
    assert link.evidence.observations == {"dependent_distinct": 10, "missing_distinct": 1}
    assert link.subject_key == "relationship:s.c(a_id)->s.a(id)"


def test_nested_keys_exclude_each_other_and_the_more_confident_wins() -> None:
    def key(columns: tuple[str, ...], confidence: float) -> ScoredKey:
        return ScoredKey(key=KeyCandidate(asset="s.t", columns=columns), score=_score(confidence))

    keys = [key(("a",), 0.7), key(("a", "b"), 0.9), key(("c",), 0.6), key(("b", "c"), 0.4)]
    selection = select(
        keys,
        [],
        SnapshotStructure(assets=()),
        min_key_confidence=0.5,
        min_relationship_confidence=0.5,
    )

    assert [k.columns for k in selection.keys] == [("a", "b"), ("c",)]
    assert {r.subject for r in selection.keys[0].evidence.rivals} == {"s.t (a)", "s.t (b, c)"}


DIRTY = """
CREATE TABLE artist (artist_id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE album (album_id INTEGER PRIMARY KEY, title TEXT,
    artist_id INTEGER REFERENCES artist (artist_id));
CREATE TABLE track (track_id INTEGER, album_id INTEGER, milliseconds INTEGER);
CREATE TABLE log (message TEXT);
"""


def _dirty(tmp_path: Path) -> Path:
    path = tmp_path / "dirty.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(DIRTY)
        connection.executemany(
            "INSERT INTO artist VALUES (?, ?)", [(i, f"artist {i}") for i in range(1, 21)]
        )
        # Album 100's artist 999 does not exist: the declared Relationship is violated.
        connection.executemany(
            "INSERT INTO album VALUES (?, ?, ?)",
            [(i, f"album {i}", 1 + i % 20) for i in range(1, 100)] + [(100, "lost", 999)],
        )
        # One track's album 555 does not exist: an orphan under an inferred Relationship.
        connection.executemany(
            "INSERT INTO track VALUES (?, ?, ?)",
            [(i, 1 + i % 99, 1000 + 7 * i) for i in range(1, 400)] + [(400, 555, 1)],
        )
        connection.executemany("INSERT INTO log VALUES (?)", [("same",), ("same",)])
    connection.close()
    return path


def test_analyze_reconciles_with_declarations_and_derives_findings(tmp_path: Path) -> None:
    adapters = api.in_memory()
    source = api.add_source(adapters, name="dirty", url=f"sqlite:///{_dirty(tmp_path).as_posix()}")
    api.take_snapshot(adapters, source, None)
    run = api.analyze(adapters, source, None, trace_id="c" * 32)
    claims = api.get_claims(adapters, run.id)

    keys = {(c.asset, c.columns): c for c in claims if isinstance(c, api.InferredKey)}
    assert keys[("main.artist", ("artist_id",))].matches_declared
    assert not keys[("main.track", ("track_id",))].matches_declared
    links = {c.describe(): c for c in claims if isinstance(c, api.InferredRelationship)}
    assert "main.track (album_id) -> main.album (album_id)" in links
    findings = {(f.finding, f.asset) for f in claims if isinstance(f, Finding)}
    assert ("declared_relationship_violated", "main.album") in findings
    assert ("orphaned_values", "main.track") in findings
    assert ("asset_without_key", "main.log") in findings
    assert ("dead_column", "main.log") in findings  # "same" in both rows
    orphan = next(f for f in claims if isinstance(f, Finding) and f.finding == "orphaned_values")
    assert orphan.evidence.observations["missing_distinct"] == 1
    assert "1 distinct values" in orphan.message

    # Every claim survives a round trip through its stored JSON form.
    adapter: TypeAdapter[Claim] = TypeAdapter(Claim)
    assert [adapter.validate_json(adapter.dump_json(c)) for c in claims] == claims


@given(
    rows=st.integers(0, 50),
    nulls=st.integers(0, 50),
    distinct=st.integers(0, 50),
    value=st.text(alphabet="#@$%", min_size=1),  # no character a message uses
)
def test_a_dead_column_is_all_null_or_one_value_and_its_evidence_holds_counts_only(
    rows: int, nulls: int, distinct: int, value: str
) -> None:
    nulls, distinct = min(nulls, rows), min(distinct, rows - min(nulls, rows))
    profile = ColumnProfile(
        asset="s.t",
        column="c",
        null_count=nulls,
        distinct_count=distinct,
        min_value=value,
        max_value=value,
        min_length=None,
        max_length=None,
        mean_length=None,
    )
    found = dead_columns([AssetProfile(asset="s.t", row_count=rows, columns=(profile,))])
    expected = (rows > 0 and nulls == rows) or (rows > 1 and nulls == 0 and distinct == 1)
    assert len(found) == int(expected)
    for finding in found:
        assert (finding.finding, finding.asset, finding.columns) == ("dead_column", "s.t", ("c",))
        assert set(finding.evidence.observations) == {"row_count", "null_count", "distinct_count"}
        assert value not in finding.message  # never a source value


def test_tpch_with_the_prior_finds_most_true_relationships(tmp_path: Path) -> None:
    """Not the evaluation pass bar: a regression guard on the prior's quality on TPC-H."""
    tpch = benchmarks.load_benchmark("tpch")
    adapters = api.in_memory()
    source = api.add_source(
        adapters, name="tpch", url=f"sqlite:///{benchmarks.prepare(tpch, tmp_path).as_posix()}"
    )
    api.take_snapshot(adapters, source, None)
    claims = api.get_claims(adapters, api.analyze(adapters, source, None, trace_id="d" * 32).id)

    predicted = [
        metrics.relationship_id(
            c.dependent_asset, c.dependent_columns, c.referenced_asset, c.referenced_columns
        )
        for c in claims
        if isinstance(c, api.InferredRelationship)
    ]
    score, _, _ = metrics.score_relationships(
        predicted, tpch.ground_truth, tpch.undeclared_but_valid
    )
    key_score, _, _ = metrics.score_keys(
        [metrics.key_id(c.asset, c.columns) for c in claims if isinstance(c, api.InferredKey)],
        tpch.ground_truth.keys,
    )
    assert score.recall >= 0.7, score
    assert key_score.recall >= 0.6, key_score


@pytest.mark.parametrize(
    ("finding", "expected"),
    [
        ("orphaned_values", "finding:orphaned_values:s.t(a)->s.r(id)"),
        ("asset_without_key", "finding:asset_without_key:s.t(a)"),
        ("dead_column", "finding:dead_column:s.t(a)"),
    ],
)
def test_finding_subject_keys(finding: str, expected: str) -> None:
    from uuid import uuid4

    from schema_archaeologist.domain.claims import Evidence

    item = Finding.model_validate(
        {
            "id": uuid4(),
            "finding": finding,
            "asset": "s.t",
            "columns": ["a"],
            "referenced_asset": "s.r" if finding == "orphaned_values" else None,
            "referenced_columns": ["id"] if finding == "orphaned_values" else [],
            "confidence": 1.0,
            "evidence": Evidence(),
            "message": "m",
        }
    )
    assert item.subject_key == expected
