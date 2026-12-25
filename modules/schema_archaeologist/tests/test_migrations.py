"""App state on a real PostgreSQL: migrations, repositories, immutability, reflection."""

import sqlite3
from collections.abc import Callable, Iterator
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


@pytest.fixture(scope="module")
def analyzed(app_url: str, source_schema: str) -> api.AnalysisRun:
    """A completed run on the test database, so every immutable table has rows."""
    adapters = api.connect(app_url)
    url = make_url(app_url)
    source = api.add_source(
        adapters,
        name=f"analyzed-{uuid4().hex[:8]}",
        url=url._replace(password=None).render_as_string(hide_password=False),
    )
    password = url.password if isinstance(url.password, str) else None
    api.take_snapshot(adapters, source, password)
    run = api.analyze(adapters, source, password, trace_id="0" * 32)
    assert api.get_run(adapters, run.id) == run
    assert adapters.runs.profiles(run.id)
    claims = api.get_claims(adapters, run.id)
    assert {"key", "relationship", "role"} <= {c.kind for c in claims}
    report = api.build_report(adapters, run.id)
    assert report.claims == claims
    verdict = api.record_verdict(adapters, claims[0].id, "accept", decided_by="tester", note="ok")
    assert api.build_report(adapters, run.id).verdicts == {claims[0].id: verdict}
    return run


@pytest.mark.postgres
@pytest.mark.parametrize(
    "table", ["schema_snapshot", "analysis_run", "column_profile", "claim", "verdict"]
)
@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE {table} SET {column} = {column}",
        "DELETE FROM {table}",
        "TRUNCATE {table} CASCADE",
    ],
)
def test_snapshots_runs_and_profiles_cannot_be_changed(
    engine: Engine, analyzed: api.AnalysisRun, table: str, statement: str
) -> None:
    column = {
        "schema_snapshot": "content_hash",
        "analysis_run": "status",
        "claim": "kind",
        "verdict": "decision",
    }.get(table, "asset")
    sql = statement.format(table=table, column=column)
    with engine.begin() as connection, pytest.raises(DBAPIError, match="append-only"):
        connection.execute(text(sql))


@pytest.mark.postgres
def test_duckdb_probe_reads_postgres_read_only(
    engine: Engine, app_url: str, source_schema: str
) -> None:
    import duckdb

    from schema_archaeologist.domain.profiles import InclusionCandidate
    from schema_archaeologist.infrastructure.probe import DuckDbDataProbe
    from schema_archaeologist.infrastructure.reflection import SqlAlchemySchemaReader

    with engine.begin() as connection:
        connection.exec_driver_sql("""
            INSERT INTO public.region VALUES ('eu'), ('us');
            INSERT INTO shop.customer VALUES (1, 'a@x', 'eu'), (2, 'b@x', NULL);
            INSERT INTO shop.orders VALUES (1, 1, 50), (2, 1, 150.5), (3, 2, NULL);
        """)
    url = make_url(app_url)
    source = api.DataSource(
        id=uuid4(),
        workspace_id=uuid4(),
        name="probe",
        kind=api.SourceKind.POSTGRESQL,
        url=url._replace(password=None).render_as_string(hide_password=False),
        password_env=None,
        added_at=datetime.now(UTC),
    )
    password = url.password if isinstance(url.password, str) else None
    structure = SqlAlchemySchemaReader().read(source, password)
    shop = [a for a in structure.assets if a.qualified_name.startswith("shop.")]

    with DuckDbDataProbe().open(source, password) as probe:
        profiles = {p.asset: p for p in probe.profile(shop)}
        (orders_to_customer,) = probe.containment(
            [
                InclusionCandidate(
                    dependent_asset="shop.orders",
                    dependent_columns=("customer_id",),
                    referenced_asset="shop.customer",
                    referenced_columns=("id",),
                )
            ]
        )
        email = probe.key_check("shop.customer", ("email",))
        with pytest.raises(duckdb.Error):
            probe._connection.execute("CREATE TABLE src.shop.intruder (x INTEGER)")

    assert profiles["shop.orders"].row_count == 3
    total = next(c for c in profiles["shop.orders"].columns if c.column == "total")
    assert (total.null_count, total.min_value, total.max_value) == (1, 50.0, 150.5)
    assert profiles["shop.big_orders"].row_count == 1
    assert orders_to_customer.ratio == 1.0
    assert email.is_unique


@pytest.mark.postgres
def test_verdict_revision_downgrades_and_upgrades(app_url: str, analyzed: api.AnalysisRun) -> None:
    """0002 only adds the verdict table: going back to 0001 and forward again keeps the rest."""
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", app_url.replace("%", "%%"))
    command.downgrade(config, "0001")
    engine = create_engine(app_url)
    try:
        with engine.connect() as connection:
            assert connection.execute(text("SELECT to_regclass('verdict')")).scalar() is None
            assert connection.execute(text("SELECT count(*) FROM claim")).scalar()
        command.upgrade(config, "head")
        with engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM verdict")).scalar() == 0
    finally:
        engine.dispose()


@pytest.mark.postgres
def test_production_revision_leaves_existing_sources_unmarked(app_url: str) -> None:
    """0015 marks no source that was registered before it, and the flag is stored and cleared."""
    adapters = api.connect(app_url)
    name = f"marked-{uuid4().hex[:8]}"
    source = api.add_source(adapters, name=name, url="sqlite:///shop.db", production=True)
    assert api.get_source(adapters, name) == source
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", app_url.replace("%", "%%"))
    command.downgrade(config, "0014")
    command.upgrade(config, "head")

    assert not api.readable_source(adapters, name).production
    marked = api.mark_source(adapters, name, production=True)
    assert api.get_source(adapters, name) == marked == source
    with pytest.raises(api.ProductionSourceError):
        api.readable_source(adapters, name)
    api.mark_source(adapters, name, production=False)
    assert not api.readable_source(adapters, name).production
    assert [s.production for s in api.list_sources(adapters) if s.name == name] == [False]


@pytest.mark.postgres
def test_claim_kind_revision_refuses_unknown_kinds_and_downgrades(
    app_url: str, engine: Engine, analyzed: api.AnalysisRun
) -> None:
    """0005 only adds the check on claim kinds: role claims are stored, an unknown kind is
    refused, and going back to 0004 and forward again drops and restores the check."""
    copy = (
        "INSERT INTO claim (id, run_id, data_source_id, kind, subject, subject_key, confidence,"
        " evidence) SELECT gen_random_uuid(), run_id, data_source_id, 'guess', subject,"
        " subject_key, confidence, evidence FROM claim WHERE kind = 'role' LIMIT 1"
    )
    with engine.begin() as connection, pytest.raises(DBAPIError, match="ck_claim_kind"):
        connection.execute(text(copy))
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", app_url.replace("%", "%%"))
    exists = text("SELECT count(*) FROM pg_constraint WHERE conname = 'ck_claim_kind'")
    command.downgrade(config, "0004")
    with engine.connect() as connection:
        assert connection.execute(exists).scalar() == 0
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.execute(exists).scalar() == 1


@pytest.mark.postgres
def test_a_run_without_values_leaves_no_source_value_in_any_table(
    app_url: str, tmp_path: Path
) -> None:
    """Every table and column of the app database is searched, not only the ones known to matter."""
    mark = f"zq{uuid4().hex}"
    path = tmp_path / "marked.db"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE city (city_code TEXT PRIMARY KEY)")
        connection.execute("CREATE TABLE person (email TEXT, city_code TEXT)")
        codes = [(f"{mark}-{i}",) for i in range(9)]
        connection.executemany("INSERT INTO city VALUES (?)", codes)
        people = [(f"{mark}-{i}@x", codes[i % 9][0]) for i in range(40)]
        connection.executemany("INSERT INTO person VALUES (?, ?)", people)
    connection.close()
    adapters = api.connect(app_url)
    name = f"marked-{uuid4().hex[:8]}"
    source = api.add_source(adapters, name=name, url=f"sqlite:///{path.as_posix()}")
    api.take_snapshot(adapters, source, None)
    engine = create_engine(app_url)

    def holding() -> set[str]:
        with engine.connect() as connection:
            tables = connection.exec_driver_sql(
                "SELECT quote_ident(table_schema) || '.' || quote_ident(table_name)"
                " FROM information_schema.tables"
                " WHERE table_type = 'BASE TABLE'"
                " AND table_schema NOT IN ('pg_catalog', 'information_schema')"
            ).scalars()
            return {
                table
                for table in tables
                if connection.execute(
                    text(f"SELECT EXISTS (SELECT 1 FROM {table} t WHERE t::text LIKE :mark)"),  # noqa: S608
                    {"mark": f"%{mark}%"},
                ).scalar_one()
            }

    api.analyze(adapters, source, None, trace_id="0" * 32, store_values=False)
    assert holding() == set()
    api.analyze(adapters, source, None, trace_id="0" * 32)
    assert len(holding()) == 1  # the search does find a stored value: the profiles
    engine.dispose()


@pytest.mark.postgres
def test_a_row_written_between_two_postgres_copies_is_not_an_orphan(
    app_url: str, orphans_after_a_write: Callable[..., int]
) -> None:
    schema = f"live_{uuid4().hex[:8]}"
    url = make_url(app_url)
    source = api.DataSource(
        id=uuid4(),
        workspace_id=uuid4(),
        name="live",
        kind=api.SourceKind.POSTGRESQL,
        url=url._replace(password=None).render_as_string(hide_password=False),
        password_env=None,
        added_at=datetime.now(UTC),
    )
    engine = create_engine(app_url, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
        connection.exec_driver_sql(f"CREATE TABLE {schema}.customer (id integer)")
        connection.exec_driver_sql(f"CREATE TABLE {schema}.orders (customer_id integer)")
        connection.exec_driver_sql(f"INSERT INTO {schema}.customer VALUES (1), (2)")  # noqa: S608
        connection.exec_driver_sql(f"INSERT INTO {schema}.orders VALUES (1), (2)")  # noqa: S608

        def write() -> None:
            connection.exec_driver_sql(f"INSERT INTO {schema}.customer VALUES (99)")  # noqa: S608
            connection.exec_driver_sql(f"INSERT INTO {schema}.orders VALUES (99)")  # noqa: S608

        password = url.password if isinstance(url.password, str) else None
        try:
            assert orphans_after_a_write(source, password, schema, write) == 0
        finally:
            connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
    engine.dispose()
