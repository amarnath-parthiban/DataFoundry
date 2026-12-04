"""Exporting accepted claims as DDL, DBML and Mermaid, and trying the DDL on a shadow database."""

import dataclasses
import shutil
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
import sqlglot
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from schema_archaeologist import api
from schema_archaeologist.domain.claims import Evidence, Finding, InferredKey, InferredRelationship
from schema_archaeologist.domain.export import plan_export, sql_statements
from schema_archaeologist.domain.structure import (
    AssetStructure,
    ColumnStructure,
    DeclaredKey,
    DeclaredRelationship,
)
from schema_archaeologist.evaluation import benchmarks
from schema_archaeologist.infrastructure.reflection import SqlAlchemySchemaReader

STRUCTURE = api.SnapshotStructure(
    assets=tuple(
        AssetStructure(
            qualified_name=f"main.{name}",
            kind="table",
            columns=tuple(
                ColumnStructure(name=c, ordinal=i, data_type="INTEGER", nullable=True)
                for i, c in enumerate(columns)
            ),
        )
        for name, columns in {"a": ("id", "code"), "b": ("id", "a_id", "a_code")}.items()
    ),
    keys=(DeclaredKey(asset="main.b", columns=("id",), kind="primary"),),
)


def _key(
    asset: str, columns: tuple[str, ...], confidence: float, declared: bool = False
) -> InferredKey:
    return InferredKey(
        id=uuid4(),
        asset=asset,
        columns=columns,
        confidence=confidence,
        matches_declared=declared,
        evidence=Evidence(),
    )


def _link(column: str, confidence: float, orphans: int = 0) -> InferredRelationship:
    return InferredRelationship(
        id=uuid4(),
        dependent_asset="main.b",
        dependent_columns=(column,),
        referenced_asset="main.a",
        referenced_columns=(column.removeprefix("a_"),),
        confidence=confidence,
        matches_declared=False,
        evidence=Evidence(observations={"missing_distinct": orphans}),
    )


def test_only_accepted_or_confident_unrejected_claims_are_exported() -> None:
    a_id, a_code = _key("main.a", ("id",), 0.9), _key("main.a", ("code",), 0.4)
    b_id = _key("main.b", ("id",), 0.99, declared=True)
    b_code = _key("main.b", ("a_code",), 0.95)
    by_id, by_code = _link("a_id", 0.9), _link("a_code", 0.95, orphans=3)
    orphans = Finding(
        id=uuid4(),
        finding="orphaned_values",
        asset="main.b",
        columns=("a_code",),
        referenced_asset="main.a",
        referenced_columns=("code",),
        confidence=0.95,
        evidence=Evidence(),
        message="3 distinct values have no match.",
    )
    claims: list[api.Claim] = [a_id, a_code, b_id, b_code, by_id, by_code, orphans]

    accepted = plan_export(
        api.SourceKind.POSTGRESQL,
        STRUCTURE,
        claims,
        {a_code.id: "accept", by_code.id: "accept", b_code.id: "reject"},
    )
    assert accepted.keys == (DeclaredKey(asset="main.a", columns=("code",), kind="primary"),)
    assert accepted.relationships == ()
    assert accepted.findings == (orphans,)

    confident = plan_export(
        api.SourceKind.POSTGRESQL, STRUCTURE, claims, {b_code.id: "reject"}, min_confidence=0.5
    )
    assert confident.keys == (DeclaredKey(asset="main.a", columns=("id",), kind="primary"),)
    assert confident.relationships == (
        DeclaredRelationship(
            from_asset="main.b", from_columns=("a_id",), to_asset="main.a", to_columns=("id",)
        ),
    )
    # A second Key on the same table, or one on a table with a declared primary key, is unique.
    both = plan_export(api.SourceKind.POSTGRESQL, STRUCTURE, claims, {}, min_confidence=0.0)
    assert [k.kind for k in both.keys] == ["primary", "unique", "unique"]
    assert api.render(both, api.ExportFormat.SQL).splitlines()[1:] == [
        'ALTER TABLE "main"."a" ADD PRIMARY KEY ("id");',
        'ALTER TABLE "main"."a" ADD UNIQUE ("code");',
        'ALTER TABLE "main"."b" ADD UNIQUE ("a_code");',
        'ALTER TABLE "main"."b" ADD FOREIGN KEY ("a_id") REFERENCES "main"."a" ("id");',
    ]


@pytest.mark.parametrize("dialect", [api.SourceKind.POSTGRESQL, api.SourceKind.SQLITE])
def test_exported_sql_parses(dialect: api.SourceKind) -> None:
    claims: list[api.Claim] = [
        _key("main.a", ("id",), 0.9),
        _key("main.b", ("a_code",), 0.8),
        _link("a_id", 0.9),
    ]
    export = plan_export(dialect, STRUCTURE, claims, {}, min_confidence=0.0)
    script = api.render(export, api.ExportFormat.SQL)

    parsed = sqlglot.parse(script, read=str(dialect).replace("postgresql", "postgres"))
    assert len(parsed) == len(sql_statements(export))
    # sqlglot falls back to an opaque Command for syntax it does not know
    assert not any(isinstance(statement, sqlglot.exp.Command) for statement in parsed)


@pytest.mark.parametrize(
    "dialect", sorted(set(api.SourceKind) - {api.SourceKind.POSTGRESQL, api.SourceKind.SQLITE})
)
def test_other_kinds_export_diagrams_but_no_ddl(dialect: api.SourceKind, tmp_path: Path) -> None:
    export = plan_export(dialect, STRUCTURE, [_key("main.a", ("id",), 0.9)], {}, 0.0)

    assert api.render(export, api.ExportFormat.MERMAID).startswith("erDiagram\n")
    with pytest.raises(api.CatalogError, match="DBML or Mermaid"):
        api.render(export, api.ExportFormat.SQL)
    with pytest.raises(api.CatalogError, match="DBML or Mermaid"):
        api.validate_on_shadow(f"{dialect}:///{(tmp_path / 'x').as_posix()}", export)


def test_dbml_and_mermaid_show_declared_and_exported_constraints() -> None:
    claims: list[api.Claim] = [_key("main.a", ("id",), 0.9), _link("a_id", 0.9)]
    export = plan_export(api.SourceKind.SQLITE, STRUCTURE, claims, {}, min_confidence=0.0)

    dbml = api.render(export, api.ExportFormat.DBML)
    assert 'Table "main"."a" {' in dbml
    assert '    ("id") [pk]' in dbml
    assert 'Ref: "main"."b"."a_id" > "main"."a"."id"' in dbml
    mermaid = api.render(export, api.ExportFormat.MERMAID).splitlines()
    assert mermaid[0] == "erDiagram"
    assert "    integer a_id FK" in mermaid
    assert '  main_b }o--|| main_a : "a_id"' in mermaid


def _declared(path: Path) -> tuple[set[tuple[str, frozenset[str]]], set[DeclaredRelationship]]:
    structure = SqlAlchemySchemaReader().read(
        benchmarks.PreparedDatabase.sqlite("copy", path).source, None
    )
    return {(k.asset, frozenset(k.columns)) for k in structure.keys}, set(structure.relationships)


def _export_and_apply(stripped: Path, tmp_path: Path) -> tuple[api.Export, list[api.Claim], Path]:
    adapters = api.in_memory()
    source = api.add_source(adapters, name="db", url=f"sqlite:///{stripped.as_posix()}")
    api.take_snapshot(adapters, source, None)
    run = api.analyze(adapters, source, None, trace_id="a" * 32)
    export = api.export_run(adapters, run.id, min_confidence=0.0)
    copy = tmp_path / "copy.db"
    shutil.copy(stripped, copy)
    with sqlite3.connect(copy) as connection:
        connection.executescript(api.render(export, api.ExportFormat.SQL))
    connection.close()
    return export, api.get_claims(adapters, run.id), copy


def _found(
    claims: list[api.Claim], truth: benchmarks.GroundTruth
) -> tuple[set[tuple[str, frozenset[str]]], set[DeclaredRelationship]]:
    """The declared Keys and Relationships the run found."""
    keys = {(k.asset, frozenset(k.columns)) for k in truth.keys}
    links = set(truth.relationships)
    found_keys = {(c.asset, frozenset(c.columns)) for c in claims if c.kind == "key"} & keys
    found_links = {
        DeclaredRelationship(
            from_asset=c.dependent_asset,
            from_columns=c.dependent_columns,
            to_asset=c.referenced_asset,
            to_columns=c.referenced_columns,
        )
        for c in claims
        if c.kind == "relationship"
    } & links
    return found_keys, found_links


def test_applying_the_sqlite_ddl_reproduces_the_declared_constraints_the_run_found(
    school: tuple[benchmarks.Benchmark, Path], tmp_path: Path
) -> None:
    benchmark, stripped = school
    _, claims, copy = _export_and_apply(stripped, tmp_path)

    keys, links = _found(claims, benchmark.ground_truth)
    assert keys
    assert links
    declared_keys, declared_links = _declared(copy)
    assert keys <= declared_keys
    assert links <= declared_links
    with sqlite3.connect(copy) as connection:
        assert connection.execute("SELECT count(*) FROM enrolment").fetchone() == (360,)
    connection.close()


@pytest.mark.benchmark
def test_applying_the_ddl_to_stripped_chinook_reproduces_the_declared_constraints_it_found(
    tmp_path: Path,
) -> None:
    chinook = benchmarks.load_benchmark("chinook")
    _, claims, copy = _export_and_apply(benchmarks.prepare(chinook), tmp_path)

    keys, links = _found(claims, chinook.ground_truth)
    declared_keys, declared_links = _declared(copy)
    assert keys
    assert links
    assert keys <= declared_keys
    assert links <= declared_links


def test_validation_rolls_back_on_an_empty_scratch_database_and_refuses_anything_else(
    school: tuple[benchmarks.Benchmark, Path], tmp_path: Path
) -> None:
    _, stripped = school
    export, _, _ = _export_and_apply(stripped, tmp_path)
    shadow = tmp_path / "shadow.db"

    assert api.validate_on_shadow(f"sqlite:///{shadow.as_posix()}", export) is None
    assert inspect(create_engine(f"sqlite:///{shadow.as_posix()}")).get_table_names() == []
    with pytest.raises(api.CatalogError, match="not empty"):
        api.validate_on_shadow(f"sqlite:///{stripped.as_posix()}", export)
    with pytest.raises(api.CatalogError, match="password"):
        api.validate_on_shadow("postgresql://u:secret@127.0.0.1/shadow", export)
    with pytest.raises(api.CatalogError, match="must be sqlite"):
        api.validate_on_shadow("postgresql://u@127.0.0.1/shadow", export)


def test_validation_reports_the_statement_that_fails(tmp_path: Path) -> None:
    export = plan_export(api.SourceKind.SQLITE, STRUCTURE, [], {})
    broken = dataclasses.replace(
        export, keys=(DeclaredKey(asset="main.a", columns=("nope",), kind="primary"),)
    )

    failure = api.validate_on_shadow(f"sqlite:///{(tmp_path / 'shadow.db').as_posix()}", broken)
    assert failure is not None
    assert failure[0].startswith('CREATE TABLE "main"."__export_a"')
    assert "PRIMARY KEY" in failure[1]  # SQLite reads an unknown "nope" as a string literal


@pytest.fixture
def shadow_url(postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """An empty database of its own, named in a URL without the password (PGPASSWORD has it)."""
    url = make_url(postgres_url)
    name = f"shadow_{uuid4().hex}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    if url.password:
        monkeypatch.setenv("PGPASSWORD", str(url.password))
    try:
        # URL.set ignores password=None, so drop it with the namedtuple's _replace
        yield url.set(database=name)._replace(password=None).render_as_string()
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.mark.postgres
def test_postgres_validation_applies_the_ddl_and_reports_a_missing_referenced_key(
    shadow_url: str,
) -> None:
    claims: list[api.Claim] = [
        _key("main.a", ("id",), 0.9),
        _link("a_id", 0.9),
        _link("a_code", 0.9),
    ]
    export = plan_export(api.SourceKind.POSTGRESQL, STRUCTURE, claims, {}, min_confidence=0.0)
    valid = dataclasses.replace(export, relationships=export.relationships[1:])

    assert api.validate_on_shadow(shadow_url, valid) is None
    assert "main" not in inspect(create_engine(shadow_url)).get_schema_names()
    failure = api.validate_on_shadow(shadow_url, export)
    assert failure is not None
    assert failure[0].endswith('REFERENCES "main"."a" ("code")')
