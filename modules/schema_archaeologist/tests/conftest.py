"""Shared fixtures: a small declared database standing in for a benchmark."""

import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from schema_archaeologist.domain.profiles import InclusionCandidate
from schema_archaeologist.domain.sources import DataSource
from schema_archaeologist.domain.structure import AssetStructure, ColumnStructure
from schema_archaeologist.evaluation import benchmarks
from schema_archaeologist.evaluation.strip import strip_sqlite
from schema_archaeologist.infrastructure.probe import DuckDbDataProbe
from schema_archaeologist.infrastructure.reflection import SqlAlchemySchemaReader

SCHOOL = """
CREATE TABLE teacher (teacher_id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE course (course_id INTEGER PRIMARY KEY, title TEXT,
    teacher_id INTEGER REFERENCES teacher (teacher_id), credits INTEGER);
CREATE TABLE student (student_id INTEGER PRIMARY KEY, name TEXT, year INTEGER);
CREATE TABLE enrolment (student_id INTEGER REFERENCES student (student_id),
    course_id INTEGER REFERENCES course (course_id), grade INTEGER,
    PRIMARY KEY (student_id, course_id));
"""


@pytest.fixture(scope="module", autouse=True)
def _prior_model() -> Iterator[None]:
    """Tests of the pipeline score with the hand-set prior, so they do not move each time a
    release retrains the shipped model. Tests of the shipped model load its file by path."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            "schema_archaeologist.infrastructure.models.DEFAULT_MODEL", "sa-prior-0.2.0.dev0.json"
        )
        yield


@pytest.fixture
def school(tmp_path: Path) -> tuple[benchmarks.Benchmark, Path]:
    declared = tmp_path / "school.db"
    with sqlite3.connect(declared) as connection:
        connection.executescript(SCHOOL)
        connection.executemany(
            "INSERT INTO teacher VALUES (?, ?)", [(i, f"t{i}") for i in range(1, 9)]
        )
        connection.executemany(
            "INSERT INTO course VALUES (?, ?, ?, ?)",
            [(i, f"c{i}", 1 + i % 8, 1 + i % 5) for i in range(1, 31)],
        )
        connection.executemany(
            "INSERT INTO student VALUES (?, ?, ?)",
            [(i, f"s{i}", 1 + i % 4) for i in range(1, 121)],
        )
        connection.executemany(
            "INSERT INTO enrolment VALUES (?, ?, ?)",
            [(s, 1 + (s + 7 * k) % 30, k) for s in range(1, 121) for k in (1, 2, 3)],
        )
    connection.close()
    stripped = tmp_path / "school-stripped.db"
    strip_sqlite(declared, stripped)
    source = benchmarks.PreparedDatabase.sqlite("school", declared).source
    truth = benchmarks.derive_ground_truth("school", SqlAlchemySchemaReader().read(source, None))
    tpch = benchmarks.load_benchmark("tpch")
    school = tpch.model_copy(
        update={
            "name": "school",
            "ground_truth": truth,
            "undeclared_but_valid": benchmarks.UndeclaredButValid(),
            "roles": benchmarks.Roles(),
        }
    )
    return school, stripped


@pytest.fixture
def orphans_after_a_write() -> Callable[..., int]:
    """Profiles a schema's `customer` and `orders`, calls `write` between the two copies, and
    counts the orders whose customer is not in the copy."""

    def count(
        source: DataSource, password: str | None, schema: str, write: Callable[[], None]
    ) -> int:
        assets = [
            AssetStructure(
                qualified_name=f"{schema}.{name}",
                kind="table",
                columns=(
                    ColumnStructure(name=column, ordinal=1, data_type="INTEGER", nullable=False),
                ),
            )
            for name, column in (("customer", "id"), ("orders", "customer_id"))
        ]
        with DuckDbDataProbe().open(source, password) as probe:
            copy = probe._local
            written: list[str] = []

            def copy_then_write(name: str) -> str:
                local = copy(name)
                if not written:
                    written.append(name)
                    write()
                return local

            probe._local = copy_then_write  # type: ignore[assignment,method-assign]
            probe.profile(assets)
            assert written == [f"{schema}.customer"]
            (found,) = probe.containment(
                [
                    InclusionCandidate(
                        dependent_asset=f"{schema}.orders",
                        dependent_columns=("customer_id",),
                        referenced_asset=f"{schema}.customer",
                        referenced_columns=("id",),
                    )
                ]
            )
        assert found.error is None
        return found.missing_distinct

    return count
