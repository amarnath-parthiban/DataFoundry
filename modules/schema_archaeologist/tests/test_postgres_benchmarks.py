"""PostgreSQL benchmarks: the SQL tripwire, the AdventureWorks CSV port, partitions, the dump
runner and stripping."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy.engine import URL, make_url

from schema_archaeologist.domain.sources import new_data_source
from schema_archaeologist.domain.structure import DeclaredRelationship, SnapshotStructure
from schema_archaeologist.evaluation import postgres
from schema_archaeologist.evaluation.benchmarks import BenchmarkError
from schema_archaeologist.infrastructure import reflection
from schema_archaeologist.infrastructure.reflection import SqlAlchemySchemaReader


@pytest.mark.parametrize(
    "sql",
    [
        "COPY t FROM PROGRAM 'id'",
        "COPY t TO '/tmp/out.csv'",
        "COPY t TO STDOUT",
        "ALTER SYSTEM SET work_mem = '1GB'",
        "CREATE ROLE intruder",
        "DROP DATABASE postgres",
        "SET SESSION AUTHORIZATION postgres",
        "SELECT lo_import('/etc/passwd')",
        "SELECT pg_read_file('/etc/passwd')",
        "CREATE SERVER s FOREIGN DATA WRAPPER postgres_fdw",
        "CREATE EXTENSION plpython3u",
        'CREATE EXTENSION IF NOT EXISTS "adminpack"',
    ],
)
def test_the_tripwire_refuses_sql_that_reaches_outside_the_database(sql: str) -> None:
    with pytest.raises(BenchmarkError, match="Refusing"):
        postgres.check_statement(sql)


@pytest.mark.parametrize(
    "sql",
    [
        'CREATE EXTENSION IF NOT EXISTS "uuid-ossp"',
        "CREATE EXTENSION tablefunc",
        "-- Run CREATE DATABASE adventureworks; first\nCREATE TABLE t (id integer)",
        "COPY public.t (id, name) FROM STDIN",
    ],
)
def test_the_tripwire_lets_ordinary_dump_sql_through(sql: str) -> None:
    postgres.check_statement(sql)


def test_a_dropped_database_statement_hides_nothing_after_it() -> None:
    # Only a whole line that names one database is skipped; anything else meets the tripwire.
    assert postgres._DROPPED.match("DROP DATABASE IF EXISTS employees;")
    assert not postgres._DROPPED.match("DROP DATABASE IF EXISTS a; DROP DATABASE postgres;")


def test_mysql_inserts_are_split_and_lose_their_backticks() -> None:
    script = "INSERT INTO `t` VALUES (1,'a;b'),\n(2,'c');\nINSERT INTO `t` VALUES (3,'d');\n"
    assert postgres.mysql_inserts(script) == [
        "INSERT INTO t VALUES (1,'a;b'),\n(2,'c');",
        "INSERT INTO t VALUES (3,'d');",
        "",
    ]


def test_plain_csvs_pass_through_unchanged() -> None:
    raw = b"1\tone\n2\ttwo\n"
    assert postgres.adventureworks_csv(raw) is raw


def test_pipe_separated_csvs_become_tab_separated_rows() -> None:
    raw = b'1+|abc+|<x>&|\n2+|d"e+|line one\nline two&|\n3+|474946383961ff+|z&|\n'
    assert postgres.adventureworks_csv(raw).decode() == (
        '1\tabc\t"<x>"\n2\td""e\tline one\\nline two\n3\t\\x474946383961ff\tz\n'
    )


def test_a_bom_is_dropped_and_row_ends_and_geography_bytes_are_cleaned() -> None:
    assert postgres.adventureworks_csv("﻿1\t2\n".encode()) == b"1\t2\n"
    raw = b'a\t"b"&|\r\n1\tE6100000010C00&|\n'
    assert postgres.adventureworks_csv(raw) == b'a\t""b""\n1\t\\xE6100000010C00\n'


def _fk(from_asset: str, column: str) -> DeclaredRelationship:
    return DeclaredRelationship(
        from_asset=from_asset, from_columns=(column,), to_asset="s.r", to_columns=("id",)
    )


def test_a_foreign_key_is_lifted_only_when_every_leaf_partition_declares_it() -> None:
    partitions = {
        "s.p_2021": ("s.p", True),
        "s.p_2022": ("s.p", False),  # partitioned again: only its leaves count
        "s.p_2022_h1": ("s.p", True),
    }
    lifted = reflection._lift(
        [
            _fk("s.p_2021", "a"),
            _fk("s.p_2022", "a"),
            _fk("s.p_2022_h1", "a"),
            _fk("s.p_2021", "b"),  # one leaf only
            _fk("s.other", "c"),
        ],
        partitions,
    )
    assert lifted == [_fk("s.other", "c"), _fk("s.p", "a")]


@pytest.fixture
def scratch(postgres_url: str) -> Iterator[URL]:
    """A fresh, empty database of its own, since stripping touches the whole database."""
    server = make_url(postgres_url)
    name = f"datafoundry_test_{uuid4().hex}"
    with psycopg.connect(postgres._conninfo(server), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"'.encode())
    try:
        yield server.set(database=name)
    finally:
        with psycopg.connect(postgres._conninfo(server), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)'.encode())


def _read(url: URL) -> SnapshotStructure:
    source = new_data_source(
        id=uuid4(),
        name="scratch",
        url=postgres._without_password(url),
        password_env=None,
        added_at=datetime.now(UTC),
    )
    password = url.password if isinstance(url.password, str) else None
    return SqlAlchemySchemaReader().read(source, password)


_DUMP = """\
-- Install notes: CREATE DATABASE shop; then run this file.
SET client_encoding = 'UTF8';
\\connect shop
\\set ON_ERROR_STOP on
DROP DATABASE IF EXISTS shop;
CREATE DATABASE shop;
CREATE TABLE public.customer (id integer PRIMARY KEY, name text);
ALTER TABLE public.customer OWNER TO nobody_here;
GRANT ALL ON TABLE public.customer TO nobody_here;
REVOKE ALL ON TABLE public.customer FROM PUBLIC;
COPY public.customer (id, name) FROM stdin;
1\tAda
2\tGrace
\\.
CREATE TABLE public.orders (id integer, customer_id integer);
\\copy public.orders FROM 'orders.csv' WITH CSV;
"""


@pytest.mark.postgres
def test_run_script_loads_a_dump_and_drops_ownership_privileges_and_meta_commands(
    scratch: URL, tmp_path: Path
) -> None:
    (tmp_path / "orders.csv").write_text("10,1\n11,2\n12,2\n", newline="")
    with psycopg.connect(postgres._conninfo(scratch), autocommit=True) as connection:
        postgres.run_script(connection, _DUMP, tmp_path)
        assert connection.execute("SELECT count(*) FROM customer").fetchone() == (2,)
        assert connection.execute("SELECT sum(customer_id) FROM orders").fetchone() == (5,)
        with pytest.raises(BenchmarkError, match="outside the archive"):
            postgres.run_script(connection, "\\copy orders FROM '../orders.csv' CSV;", tmp_path)
        with pytest.raises(BenchmarkError, match="PROGRAM"):
            postgres.run_script(connection, "COPY orders FROM PROGRAM 'id';", tmp_path)


@pytest.mark.postgres
def test_strip_drops_every_declaration_and_keeps_data_and_not_null(scratch: URL) -> None:
    with psycopg.connect(postgres._conninfo(scratch), autocommit=True) as connection:
        connection.execute("""
            CREATE SCHEMA shop;
            CREATE TABLE shop.customer (id integer PRIMARY KEY, email text UNIQUE NOT NULL);
            CREATE TABLE shop.sale (
                id integer, sold_on date NOT NULL,
                customer_id integer REFERENCES shop.customer (id),
                PRIMARY KEY (id, sold_on)
            ) PARTITION BY RANGE (sold_on);
            CREATE TABLE shop.sale_2021 PARTITION OF shop.sale
                FOR VALUES FROM ('2021-01-01') TO ('2022-01-01');
            CREATE TABLE shop.sale_2022 PARTITION OF shop.sale
                FOR VALUES FROM ('2022-01-01') TO ('2023-01-01');
            CREATE UNIQUE INDEX sale_customer ON shop.sale (customer_id, sold_on);
            CREATE UNIQUE INDEX customer_lower_email ON shop.customer (lower(email));
            CREATE MATERIALIZED VIEW shop.sales_by_day AS SELECT sold_on, count(*) FROM shop.sale
                GROUP BY sold_on WITH NO DATA;
            CREATE MATERIALIZED VIEW shop.customer_count AS SELECT count(*) FROM shop.customer;
            INSERT INTO shop.customer VALUES (1, 'a@x'), (2, 'b@x');
            INSERT INTO shop.sale VALUES (1, '2021-05-01', 1), (2, '2022-05-01', 2);
        """)
    declared = _read(scratch)
    # Partitions and the never-populated materialized view are not assets.
    assert {a.qualified_name for a in declared.assets} == {
        "shop.customer",
        "shop.customer_count",
        "shop.sale",
    }
    assert [r.from_asset for r in declared.relationships] == ["shop.sale"]

    postgres.strip_postgres(scratch)

    stripped = _read(scratch)
    assert (stripped.keys, stripped.relationships) == ((), ())
    assert [a.columns for a in stripped.assets] == [a.columns for a in declared.assets]
    with psycopg.connect(postgres._conninfo(scratch)) as connection:
        assert connection.execute("SELECT count(*) FROM shop.sale").fetchone() == (2,)
        indexes = connection.execute(
            "SELECT count(*) FROM pg_indexes WHERE schemaname = 'shop'"
        ).fetchone()
        assert indexes == (0,)
