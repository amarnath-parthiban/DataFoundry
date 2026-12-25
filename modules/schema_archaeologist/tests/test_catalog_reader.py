"""The DuckDB-catalog SchemaReader: MySQL and MariaDB, DuckDB files, folders of Parquet and CSV."""

import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import duckdb
import pytest
from sqlalchemy.engine import make_url

from schema_archaeologist.domain.sources import DataSource, new_data_source
from schema_archaeologist.domain.structure import (
    DeclaredKey,
    DeclaredRelationship,
    SnapshotStructure,
)
from schema_archaeologist.evaluation import benchmarks
from schema_archaeologist.evaluation.harness import file_parity
from schema_archaeologist.infrastructure.catalog_reader import SourceSchemaReader
from schema_archaeologist.infrastructure.probe import DuckDbDataProbe
from source_access import attach_read_only, literal, table

SHOP = [
    "CREATE TABLE {s}.customer (id INT PRIMARY KEY, email VARCHAR(40) UNIQUE, a INT, b INT,"
    " UNIQUE (a, b))",
    "CREATE TABLE {s}.orders (id INT PRIMARY KEY, customer_id INT, note VARCHAR(20),"
    " FOREIGN KEY (customer_id) REFERENCES {s}.customer (id))",
    "CREATE VIEW {s}.big AS SELECT * FROM {s}.orders WHERE id > 1",
    "INSERT INTO {s}.customer VALUES (1, 'x', 1, 1), (2, 'y', 1, 2)",
    "INSERT INTO {s}.orders VALUES (1, 1, 'n'), (2, 1, 'm'), (3, 2, NULL)",
]


def _source(url: str) -> DataSource:
    return new_data_source(
        id=uuid4(), name="shop", url=url, password_env=None, added_at=datetime.now(UTC)
    )


def _assert_shop(structure: SnapshotStructure, schema: str) -> None:
    assert {a.qualified_name: a.kind for a in structure.assets} == {
        f"{schema}.customer": "table",
        f"{schema}.orders": "table",
        f"{schema}.big": "view",
    }
    customer = next(a for a in structure.assets if a.qualified_name == f"{schema}.customer")
    assert [(c.name, c.ordinal, c.nullable) for c in customer.columns] == [
        ("id", 0, False),
        ("email", 1, True),
        ("a", 2, True),
        ("b", 3, True),
    ]
    assert set(structure.keys) == {
        DeclaredKey(asset=f"{schema}.customer", columns=("id",), kind="primary"),
        DeclaredKey(asset=f"{schema}.customer", columns=("email",), kind="unique"),
        DeclaredKey(asset=f"{schema}.customer", columns=("a", "b"), kind="unique"),
        DeclaredKey(asset=f"{schema}.orders", columns=("id",), kind="primary"),
    }
    assert structure.relationships == (
        DeclaredRelationship(
            from_asset=f"{schema}.orders",
            from_columns=("customer_id",),
            to_asset=f"{schema}.customer",
            to_columns=("id",),
        ),
    )


def test_duckdb_file_declarations_are_read(tmp_path: Path) -> None:
    path = tmp_path / "shop.duckdb"
    with duckdb.connect(str(path)) as connection:
        connection.execute("CREATE SCHEMA sales")
        for statement in SHOP:
            connection.execute(statement.format(s="sales"))
    _assert_shop(SourceSchemaReader().read(_source(f"duckdb:///{path.as_posix()}"), None), "sales")


def test_folder_files_are_tables_with_inferred_types_and_no_declarations(tmp_path: Path) -> None:
    (tmp_path / "orders.csv").write_text("id,placed\n1,2024-01-02\n2,2024-02-03\n", "utf-8")
    structure = SourceSchemaReader().read(_source(f"files:///{tmp_path.as_posix()}"), None)
    assert [(a.qualified_name, a.kind) for a in structure.assets] == [("main.orders", "table")]
    assert [(c.name, c.data_type) for c in structure.assets[0].columns] == [
        ("id", "BIGINT"),
        ("placed", "DATE"),
    ]
    assert (structure.keys, structure.relationships) == ((), ())


def test_sqlite_duckdb_and_parquet_give_identical_claims(
    school: tuple[benchmarks.Benchmark, Path],
) -> None:
    parity = file_parity(*school)
    assert list(parity.claims) == ["sqlite", "duckdb", "parquet"]
    assert parity.identical
    assert any(c.startswith("relationship ") for c in parity.claims["sqlite"])


@pytest.fixture
def mysql_shop() -> Iterator[tuple[DataSource, str | None, Callable[[str], None]]]:
    """A fresh database holding SHOP on the server at DATAFOUNDRY_TEST_MYSQL_URL, dropped after,
    and a function that runs SQL there."""
    server_url = os.environ.get("DATAFOUNDRY_TEST_MYSQL_URL")
    if not server_url:
        if os.environ.get("CI"):
            pytest.fail("DATAFOUNDRY_TEST_MYSQL_URL must be set in CI.")
        pytest.skip("DATAFOUNDRY_TEST_MYSQL_URL is not set.")
    url = make_url(server_url)
    name = f"datafoundry_test_{uuid4().hex}"
    admin = duckdb.connect(":memory:")
    admin.install_extension("mysql")
    admin.load_extension("mysql")
    admin.execute(
        f"CREATE TEMPORARY SECRET admin (TYPE mysql, HOST {literal(url.host or '127.0.0.1')}, "
        f"PORT {url.port or 3306}, DATABASE {literal(url.database or 'mysql')}, "
        f"USER {literal(url.username or '')}, PASSWORD {literal(url.password or '')})"
    )
    admin.execute("ATTACH '' AS admin (TYPE mysql, SECRET admin)")

    def run(sql: str) -> None:
        admin.execute(f"CALL mysql_execute('admin', {literal(sql)})")

    run(f"CREATE DATABASE {name}")
    try:
        for statement in SHOP:
            run(statement.format(s=name))
        # URL.set treats None as "keep": _replace removes the password.
        source_url = url._replace(password=None, database=name).render_as_string(
            hide_password=False
        )
        yield _source(source_url), url.password, run
    finally:
        run(f"DROP DATABASE {name}")
        admin.close()


@pytest.mark.mysql
def test_mysql_declarations_values_and_read_only(
    mysql_shop: tuple[DataSource, str | None, Callable[[str], None]],
) -> None:
    source, password, _ = mysql_shop
    schema = make_url(source.url).database or ""
    _assert_shop(SourceSchemaReader().read(source, password), schema)
    with DuckDbDataProbe().open(source, password) as probe:
        check = probe.key_check(f"{schema}.orders", ("customer_id",))
    assert (check.row_count, check.distinct_count) == (3, 2)
    connection = duckdb.connect(":memory:")
    attach_read_only(connection, "mysql", source.url, password)
    with pytest.raises(duckdb.Error):
        connection.execute(f"DELETE FROM {table(connection, f'{schema}.orders')}")  # noqa: S608


@pytest.mark.mysql
def test_a_row_written_between_two_mysql_copies_is_not_an_orphan(
    mysql_shop: tuple[DataSource, str | None, Callable[[str], None]],
    orphans_after_a_write: Callable[..., int],
) -> None:
    source, password, run = mysql_shop
    schema = make_url(source.url).database or ""

    def write() -> None:
        run(f"INSERT INTO {schema}.customer VALUES (99, 'late', 9, 9)")  # noqa: S608
        run(f"INSERT INTO {schema}.orders VALUES (99, 99, 'late')")  # noqa: S608

    assert orphans_after_a_write(source, password, schema, write) == 0
