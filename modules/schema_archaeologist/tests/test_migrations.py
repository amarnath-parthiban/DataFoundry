"""App state on a real PostgreSQL: migrations, repositories, immutability, reflection."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, InternalError

from schema_archaeologist import api

ALEMBIC_INI = Path(__file__).parents[3] / "alembic.ini"


@pytest.fixture(scope="module")
def app_url(postgres_url: str) -> str:
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    return postgres_url


@pytest.fixture(scope="module")
def engine(app_url: str) -> Iterator[Engine]:
    engine = create_engine(app_url)
    yield engine
    engine.dispose()


@pytest.mark.postgres
def test_migrations_apply_and_match_table_definitions(app_url: str) -> None:
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", app_url.replace("%", "%%"))
    command.check(config)  # raises if the table definitions drift from the migrations


@pytest.fixture(scope="module")
def source_schema(engine: Engine) -> str:
    """A small source schema inside the test database, beside the app-state tables."""
    with engine.begin() as connection:
        connection.exec_driver_sql("""
            CREATE SCHEMA shop;
            CREATE TABLE shop.customer (id integer PRIMARY KEY, email text UNIQUE NOT NULL);
            CREATE TABLE shop.orders (
                id bigint PRIMARY KEY,
                customer_id integer NOT NULL REFERENCES shop.customer (id),
                total numeric(10, 2)
            );
            CREATE TABLE public.region (code text PRIMARY KEY);
            ALTER TABLE shop.customer ADD COLUMN region text REFERENCES public.region (code);
            CREATE VIEW shop.big_orders AS SELECT * FROM shop.orders WHERE total > 100;
        """)
    return "shop"


def _snapshot_twice(app_url: str) -> tuple[api.Adapters, api.SnapshotResult, api.SnapshotResult]:
    """Register the test database itself as a source and snapshot it twice."""
    adapters = api.connect(app_url)
    url = make_url(app_url)
    source = api.add_source(
        adapters,
        name=f"self-{uuid4().hex[:8]}",
        url=url._replace(password=None).render_as_string(hide_password=False),
        password_env="TEST_PASSWORD",  # noqa: S106 (a variable name)
    )
    password = url.password if isinstance(url.password, str) else None
    first = api.take_snapshot(adapters, source, password)
    return adapters, first, api.take_snapshot(adapters, source, password)


@pytest.mark.postgres
def test_postgres_snapshot_round_trips_and_is_unchanged(app_url: str, source_schema: str) -> None:
    adapters, first, again = _snapshot_twice(app_url)

    assert again.unchanged
    assert api.get_snapshot(adapters, first.snapshot.id) == first.snapshot
    structure = first.snapshot.structure
    names = {a.qualified_name: a.kind for a in structure.assets}
    assert names["shop.big_orders"] == "view"
    assert names["public.schema_snapshot"] == "table"
    assert {r.describe() for r in structure.relationships} >= {
        "shop.orders (customer_id) -> shop.customer (id)",
        "shop.customer (region) -> public.region (code)",
    }
    assert "unique shop.customer (email)" in {k.describe() for k in structure.keys}


@pytest.mark.postgres
def test_source_connection_is_read_only(app_url: str) -> None:
    from schema_archaeologist.infrastructure.reflection import read_only_engine

    url = make_url(app_url)
    source = api.DataSource(
        id=uuid4(),
        workspace_id=uuid4(),
        name="ro",
        kind=api.SourceKind.POSTGRESQL,
        url=url._replace(password=None).render_as_string(hide_password=False),
        password_env=None,
        added_at=datetime.now(UTC),
    )
    engine = read_only_engine(source, url.password)
    with engine.connect() as connection, pytest.raises(InternalError, match="read-only"):
        connection.exec_driver_sql("CREATE TABLE intruder (x integer)")
    engine.dispose()


@pytest.mark.postgres
@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE schema_snapshot SET content_hash = 'x'",
        "DELETE FROM schema_snapshot",
        "TRUNCATE schema_snapshot",
    ],
)
def test_snapshots_cannot_be_changed(
    engine: Engine, app_url: str, source_schema: str, statement: str
) -> None:
    _snapshot_twice(app_url)
    with engine.begin() as connection, pytest.raises(DBAPIError, match="append-only"):
        connection.execute(text(statement))
