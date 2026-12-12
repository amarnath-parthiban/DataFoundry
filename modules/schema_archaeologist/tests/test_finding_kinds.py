"""The Finding kinds of issue #39: duplicated attributes, suspicious declared links, history gaps
and overlaps, and denormalized column groups. Evidence holds counts only."""

import sqlite3
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

from schema_archaeologist import api
from schema_archaeologist.domain.claims import Finding
from schema_archaeologist.domain.findings import (
    denormalized_columns,
    duplicated_attributes,
    history_irregularities,
    suspicious_links,
)
from schema_archaeologist.domain.profiles import (
    AttributeAgreement,
    Containment,
    DataChecks,
    Dependency,
    HistoryCheck,
    InclusionCandidate,
    KeyCheck,
)
from schema_archaeologist.domain.structure import (
    AssetStructure,
    ColumnStructure,
    DeclaredRelationship,
    SnapshotStructure,
)


def _asset(name: str, **types: str) -> AssetStructure:
    return AssetStructure(
        qualified_name=name,
        kind="table",
        columns=tuple(
            ColumnStructure(name=c, ordinal=i, data_type=t, nullable=True)
            for i, (c, t) in enumerate(types.items())
        ),
    )


def _structure(child_type: str = "INTEGER") -> SnapshotStructure:
    return SnapshotStructure(
        assets=(_asset("s.child", ref=child_type), _asset("s.parent", id="INTEGER")),
        relationships=(
            DeclaredRelationship(
                from_asset="s.child", from_columns=("ref",), to_asset="s.parent", to_columns=("id",)
            ),
        ),
    )


def _contained(missing: int, distinct: int = 10) -> Containment:
    return Containment(
        candidate=InclusionCandidate(
            dependent_asset="s.child",
            dependent_columns=("ref",),
            referenced_asset="s.parent",
            referenced_columns=("id",),
        ),
        dependent_distinct=distinct,
        missing_distinct=missing,
    )


def _parent(rows: int, distinct: int, nulls: int = 0) -> DataChecks:
    return DataChecks(
        parent_key_checks=(
            KeyCheck(
                asset="s.parent",
                columns=("id",),
                row_count=rows,
                rows_with_null=nulls,
                distinct_count=distinct,
            ),
        )
    )


def test_a_declared_link_is_suspicious_when_barely_contained_mismatched_or_onto_repeats() -> None:
    sound = suspicious_links(_structure(), [_contained(1)], _parent(10, 10, nulls=0))
    assert sound == []  # one orphan is the declared-violation Finding's business

    low = suspicious_links(_structure(), [_contained(8)], _parent(10, 10))
    assert [f.finding for f in low] == ["suspicious_declared_link"]
    assert low[0].evidence.observations["low_containment"] == 1.0

    mismatch = suspicious_links(_structure("TEXT"), [_contained(0)], _parent(10, 10))
    assert mismatch[0].evidence.observations["type_mismatch"] == 1.0

    repeated = suspicious_links(_structure(), [_contained(0)], _parent(12, 10))
    assert repeated[0].evidence.observations["parent_repeated_rows"] == 2.0
    # Nulls in a unique column are not repeats.
    assert suspicious_links(_structure(), [_contained(0)], _parent(12, 10, nulls=2)) == []


def test_a_duplicate_needs_every_joined_row_equal_and_enough_of_them() -> None:
    def agreement(joined: int, equal: int) -> DataChecks:
        return DataChecks(
            agreements=(
                AttributeAgreement(
                    dependent_asset="s.child",
                    dependent_column="country",
                    referenced_asset="s.parent",
                    referenced_column="country",
                    joined_rows=joined,
                    equal_rows=equal,
                ),
            )
        )

    assert duplicated_attributes(agreement(30, 29)) == []
    assert duplicated_attributes(agreement(5, 5)) == []
    (found,) = duplicated_attributes(agreement(30, 30))
    assert (found.asset, found.columns, found.referenced_columns) == (
        "s.child",
        ("country",),
        ("country",),
    )
    assert found.evidence.observations == {"joined_rows": 30, "equal_rows": 30}


def test_a_history_is_reported_only_with_an_overlap_or_a_gap() -> None:
    def history(overlaps: int, gaps: int) -> DataChecks:
        return DataChecks(
            histories=(
                HistoryCheck(
                    asset="s.stay",
                    entity="site_id",
                    start="valid_from",
                    end="valid_to",
                    interval_count=75,
                    entity_count=25,
                    overlap_count=overlaps,
                    gap_count=gaps,
                ),
            )
        )

    assert history_irregularities(history(0, 0)) == []
    (found,) = history_irregularities(history(1, 2))
    assert found.columns == ("site_id", "valid_from", "valid_to")
    assert found.evidence.observations["overlap_count"] == 1


def test_a_dependency_counts_when_few_enough_rows_break_it() -> None:
    def dependency(dependent: str, violating: int) -> Dependency:
        return Dependency(
            asset="s.t",
            determinant="city",
            dependent=dependent,
            row_count=1000,
            determinant_distinct=12,
            dependent_distinct=4,
            violating_rows=violating,
        )

    checks = DataChecks(
        dependencies=(dependency("state", 0), dependency("zip", 10), dependency("x", 11))
    )
    (found,) = denormalized_columns(checks)
    assert found.columns == ("city", "state", "zip")  # x breaks it in more than 1% of rows
    assert found.evidence.observations["violating_rows"] == 10


def test_a_determinant_that_barely_repeats_in_the_rows_checked_fixes_nothing() -> None:
    near_unique = Dependency(
        asset="s.t",
        determinant="price",
        dependent="quantity",
        row_count=1000,
        determinant_distinct=501,
        dependent_distinct=50,
        violating_rows=0,
    )
    assert denormalized_columns(DataChecks(dependencies=(near_unique,))) == []


_SETUP = """
    CREATE TABLE region (region_id INTEGER PRIMARY KEY, country TEXT, name TEXT);
    CREATE TABLE site (
        site_id INTEGER PRIMARY KEY, region_id INTEGER REFERENCES region (region_id),
        country TEXT, city TEXT, "sta""te; x" TEXT);
    CREATE TABLE note (note_id INTEGER PRIMARY KEY, ref INTEGER REFERENCES region (region_id));
    CREATE TABLE stay (
        stay_id INTEGER PRIMARY KEY, site_id INTEGER, "valid""; from" DATE, "valid""; to" DATE);
"""


def _populate(connection: sqlite3.Connection) -> None:
    connection.executescript(_SETUP)
    connection.executemany(
        "INSERT INTO region VALUES (?, ?, ?)",
        [(i, f"k{i % 5}", f"r{i}") for i in range(1, 61)],
    )
    connection.executemany(
        "INSERT INTO site VALUES (?, ?, ?, ?, ?)",
        [
            (i, 1 + i % 60, f"k{(1 + i % 60) % 5}", f"c{i % 12}", f"s{(i % 12) % 4}")
            for i in range(1, 201)
        ],
    )
    connection.executemany("INSERT INTO note VALUES (?, ?)", [(i, 1000 + i) for i in range(1, 41)])
    day = date(2000, 1, 1)
    rows: list[tuple[int, int, str, str]] = []
    for site in range(1, 26):
        for k in range(3):
            shift = -10 if (site, k) == (1, 1) else 30 if (site, k) == (2, 2) else 0
            start, end = day + timedelta(100 * k + shift), day + timedelta(100 * (k + 1))
            rows.append((len(rows) + 1, site, start.isoformat(), end.isoformat()))
    connection.executemany("INSERT INTO stay VALUES (?, ?, ?, ?)", rows)


def test_each_kind_is_found_in_a_database_that_has_it(tmp_path: Path) -> None:
    path = tmp_path / "kinds.db"
    with sqlite3.connect(path) as connection:
        _populate(connection)
    connection.close()
    adapters = api.in_memory()
    source = api.add_source(adapters, name="kinds", url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(adapters, source, None)
    run = api.analyze(adapters, source, None, trace_id=uuid4().hex)
    findings = [c for c in api.get_claims(adapters, run.id) if isinstance(c, Finding)]

    def of(kind: str) -> list[Finding]:
        return [f for f in findings if f.finding == kind]

    # note.ref -> region barely holds; site.region_id -> region is a sound declaration.
    assert [(f.asset, f.columns) for f in of("suspicious_declared_link")] == [
        ("main.note", ("ref",))
    ]
    assert any(
        (f.asset, f.columns, f.referenced_asset, f.referenced_columns)
        == ("main.site", ("country",), "main.region", ("country",))
        for f in of("duplicated_attribute")
    )
    assert [(f.asset, f.columns) for f in of("history_gap_or_overlap")] == [
        ("main.stay", ("site_id", 'valid"; from', 'valid"; to'))
    ]
    assert [
        (f.evidence.observations["overlap_count"], f.evidence.observations["gap_count"])
        for f in of("history_gap_or_overlap")
    ] == [(1, 1)]
    assert any(
        f.asset == "main.site" and f.columns[0] == "city" and 'sta"te; x' in f.columns
        for f in of("denormalized_columns")
    )
    # Counts and shares only: no source value (such as "k1", "c3" or "s2") in a message.
    for f in findings:
        if f.finding in {
            "suspicious_declared_link",
            "duplicated_attribute",
            "history_gap_or_overlap",
            "denormalized_columns",
        }:
            assert all(isinstance(v, int | float) for v in f.evidence.observations.values())
            assert not any(value in f.message for value in ("'k", "'c", "'s", "2000-"))
