"""`generate` end to end: a SQLite source analyzed by Schema Archaeologist, in memory, and the
stored record on a real PostgreSQL."""

import hashlib
import json
import logging
import sqlite3
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from data_mirage import api
from schema_archaeologist import api as sa

SHOP = """
CREATE TABLE customer (customer_id INTEGER PRIMARY KEY, name TEXT NOT NULL, tier TEXT);
CREATE TABLE product (product_id INTEGER PRIMARY KEY, title TEXT, price NUMERIC(8, 2));
CREATE TABLE purchase (purchase_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customer (customer_id),
    product_id INTEGER NOT NULL REFERENCES product (product_id),
    bought DATE, quantity INTEGER);
"""


def _shop(path: Path, *, declared: bool) -> Path:
    with sqlite3.connect(path) as connection:
        if declared:
            connection.executescript(SHOP)
        else:
            connection.executescript(
                "CREATE TABLE customer (customer_id INTEGER, name TEXT, tier TEXT);"
                "CREATE TABLE product (product_id INTEGER, title TEXT, price NUMERIC(8, 2));"
                "CREATE TABLE purchase (purchase_id INTEGER, customer_id INTEGER,"
                " product_id INTEGER, bought DATE, quantity INTEGER);"
            )
        connection.executemany(
            "INSERT INTO customer VALUES (?, ?, ?)",
            [(i, f"customer {i}", ["gold", "silver", "bronze"][i % 3]) for i in range(1, 41)],
        )
        connection.executemany(
            "INSERT INTO product VALUES (?, ?, ?)",
            [(i, f"product {i}", round(i * 1.5, 2)) for i in range(1, 16)],
        )
        connection.executemany(
            "INSERT INTO purchase VALUES (?, ?, ?, ?, ?)",
            [
                (i, (i * 7) % 37 + 1, (i * 3) % 15 + 1, f"2024-0{i % 9 + 1}-1{i % 9}", i % 5 + 1)
                for i in range(1, 201)
            ],
        )
    connection.close()
    return path


def _analyzed(path: Path) -> tuple[sa.Adapters, UUID]:
    adapters = sa.in_memory()
    source = sa.add_source(adapters, name="shop", url=f"sqlite:///{path.as_posix()}")
    sa.take_snapshot(adapters, source, None)
    run = sa.analyze(adapters, source, None, trace_id="t" * 32)
    return adapters, run.id


def _no_password(name: str | None) -> str | None:
    assert name is None
    return None


def test_generates_a_sqlite_copy_with_its_record(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))
    out = tmp_path / "out" / "shop.sqlite"
    datasets = api.in_memory()
    with caplog.at_level(logging.DEBUG):
        made = api.generate(
            adapters,
            run_id,
            datasets=datasets,
            password_of=_no_password,
            trace_id="a" * 32,
            out=out,
        )

    assert api.get_dataset(datasets, made.dataset.id) == made.dataset
    report = api.write_json_report(made.dataset, tmp_path / "report")
    assert report.read_text("utf-8") == made.record_path.read_text("utf-8")
    assert made.data_path == out
    assert made.record_path == out.with_suffix(".json")
    assert made.dataset.sha256 == hashlib.sha256(out.read_bytes()).hexdigest()
    record = json.loads(made.record_path.read_text("utf-8"))
    assert record["id"] == str(made.dataset.id)
    assert record["analysis_run_id"] == str(run_id)
    assert all(check["violations"] == 0 for check in record["checks"])
    copula, baseline = record["fidelity"], record["baseline_fidelity"]
    assert (copula["generator"], baseline["generator"]) == (
        "gaussian_copula",
        "independent_marginals",
    )
    measured = {(c["column"], c["metric"]) for c in copula["columns"]}
    assert {("tier", "tv_complement"), ("price", "ks_complement")} <= measured
    assert copula["relationships"]
    assert copula["pairs"]
    risk = record["privacy_risk"]
    assert {t["table"] for t in risk["tables"]} >= {"main.customer", "main.product"}
    assert all(0 <= t["exact_copy_rate"] <= 1 for t in risk["tables"])
    scores = [
        m["score"]
        for fidelity in (copula, baseline)
        for k in ("columns", "pairs", "relationships")
        for m in fidelity[k]
    ]
    assert all(0 <= s <= 1 for s in scores)
    # Aggregates, never rows: labels in at least k source rows may show, names may not.
    assert "customer 1" not in made.record_path.read_text("utf-8")
    assert {"gold", "silver", "bronze"} == {
        label
        for c in record["charts"]["categories"]
        if c["column"] == "tier"
        for label in c["labels"]
    }
    assert {h["column"] for h in record["charts"]["histograms"]} >= {"price"}

    with sqlite3.connect(out) as copy, sqlite3.connect(tmp_path / "shop.db") as original:
        for table in ("customer", "product", "purchase"):
            count = f"SELECT count(*) FROM {table}"  # noqa: S608 - fixed names
            assert copy.execute(count).fetchone() == original.execute(count).fetchone()
        assert copy.execute("PRAGMA foreign_key_check").fetchall() == []
        declared = copy.execute("PRAGMA foreign_key_list(purchase)").fetchall()
        assert {(row[2], row[3]) for row in declared} == {
            ("customer", "customer_id"),
            ("product", "product_id"),
        }
        names = {row[0] for row in copy.execute("SELECT name FROM customer")}
        assert names.isdisjoint(f"customer {i}" for i in range(1, 41))
    copy.close()
    original.close()

    events = [getattr(r, "event", None) for r in caplog.records]
    assert "generation.started" in events
    assert "generation.completed" in events
    logged = " ".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    assert "customer 1" not in logged
    assert "gold" not in logged


def test_an_unknown_dataset_is_reported() -> None:
    with pytest.raises(LookupError, match="No SyntheticDataset"):
        api.get_dataset(api.in_memory(), UUID(int=0))


def test_same_seed_gives_the_same_file_and_nothing_is_overwritten(tmp_path: Path) -> None:
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))
    first = api.generate(
        adapters,
        run_id,
        datasets=api.in_memory(),
        password_of=_no_password,
        trace_id="a" * 32,
        seed=3,
        out=tmp_path / "a.db",
    )
    second = api.generate(
        adapters,
        run_id,
        datasets=api.in_memory(),
        password_of=_no_password,
        trace_id="b" * 32,
        seed=3,
        out=tmp_path / "b.db",
    )
    assert first.dataset.sha256 == second.dataset.sha256
    with pytest.raises(api.GenerationError, match="never overwritten"):
        api.generate(
            adapters,
            run_id,
            datasets=api.in_memory(),
            password_of=_no_password,
            trace_id="c" * 32,
            out=tmp_path / "a.db",
        )


def test_inferred_relationships_drive_generation_unless_rejected(tmp_path: Path) -> None:
    adapters, run_id = _analyzed(_shop(tmp_path / "bare.db", declared=False))
    inferred = [
        c for c in sa.get_claims(adapters, run_id) if isinstance(c, sa.InferredRelationship)
    ]
    assert inferred, "Schema Archaeologist found no Relationship to generate from"
    made = api.generate(
        adapters,
        run_id,
        datasets=api.in_memory(),
        password_of=_no_password,
        trace_id="a" * 32,
        out=tmp_path / "one.db",
    )
    assert {r.describe() for r in made.dataset.relationships} == {r.describe() for r in inferred}

    rejected = inferred[0]
    sa.record_verdict(adapters, rejected.id, "reject", decided_by="test")
    again = api.generate(
        adapters,
        run_id,
        datasets=api.in_memory(),
        password_of=_no_password,
        trace_id="b" * 32,
        out=tmp_path / "two.db",
    )
    assert rejected.describe() not in {r.describe() for r in again.dataset.relationships}


@pytest.mark.postgres
def test_postgres_stores_a_dataset_it_cannot_change(postgres_url: str, tmp_path: Path) -> None:
    config = Config(Path(__file__).parents[3] / "alembic.ini")
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))
    datasets = api.connect(postgres_url)
    made = api.generate(
        adapters,
        run_id,
        datasets=datasets,
        password_of=_no_password,
        trace_id="a" * 32,
        out=tmp_path / "copy.sqlite",
    )
    assert api.get_dataset(datasets, made.dataset.id) == made.dataset

    engine = create_engine(postgres_url)
    try:
        for statement in (
            "UPDATE synthetic_dataset SET sha256 = sha256",
            "DELETE FROM synthetic_dataset",
            "TRUNCATE synthetic_dataset",
        ):
            with engine.begin() as connection, pytest.raises(DBAPIError, match="append-only"):
                connection.execute(text(statement))
    finally:
        engine.dispose()


@pytest.mark.postgres
def test_a_schema_name_holding_a_dot_is_analyzed_and_generated(
    postgres_url: str, tmp_path: Path
) -> None:
    server = make_url(postgres_url)
    name = f"datafoundry_test_{uuid4().hex}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    url = server.set(database=name)
    source_engine = create_engine(url)
    try:
        with source_engine.begin() as connection:
            connection.exec_driver_sql("""
                CREATE SCHEMA "a.b";
                CREATE TABLE "a.b".t (id integer PRIMARY KEY, tier text);
                INSERT INTO "a.b".t SELECT i, (ARRAY['gold', 'silver'])[mod(i, 2) + 1]
                    FROM generate_series(1, 40) i;
            """)
        adapters = sa.in_memory()
        source = sa.add_source(
            adapters,
            name="dotted",
            url=url._replace(password=None).render_as_string(hide_password=False),
        )
        password = url.password if isinstance(url.password, str) else None
        sa.take_snapshot(adapters, source, password)
        run = sa.analyze(adapters, source, password, trace_id="d" * 32)
        assert {p.asset for p in adapters.runs.profiles(run.id)} == {"a.b.t"}

        made = api.generate(
            adapters,
            run.id,
            datasets=api.in_memory(),
            password_of=lambda _: password,
            trace_id="e" * 32,
            out=tmp_path / "copy.sqlite",
        )
        with sqlite3.connect(made.data_path) as copy:
            [table] = [r[0] for r in copy.execute("SELECT name FROM sqlite_master")]
            count = f'SELECT count(*) FROM "{table}"'  # noqa: S608 - the copy's own name
            assert copy.execute(count).fetchone() == (40,)
        copy.close()
    finally:
        source_engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()
