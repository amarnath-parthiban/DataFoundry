"""`generate` end to end: a SQLite source analyzed by Schema Archaeologist, in memory, and the
stored record and PostgreSQL output on a real PostgreSQL."""

import hashlib
import json
import logging
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

import duckdb
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import DBAPIError

from data_mirage import api
from data_mirage.domain.model import Blueprint
from data_mirage.infrastructure.catalog import SchemaArchaeologistCatalog
from data_mirage.infrastructure.repositories import InMemoryDatasetRepository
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


def test_a_production_source_is_refused_before_any_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))
    datasets = api.in_memory()

    def generate(out: Path, password_of: Callable[[str | None], str | None]) -> UUID:
        made = api.generate(
            adapters,
            run_id,
            datasets=datasets,
            password_of=password_of,
            trace_id="a" * 32,
            out=out,
        )
        return made.dataset.id

    made_before = generate(tmp_path / "before.sqlite", _no_password)
    sa.mark_source(adapters, "shop", production=True)
    monkeypatch.setattr(duckdb, "connect", lambda *_, **__: pytest.fail("a source was opened"))

    with pytest.raises(sa.ProductionSourceError, match="'shop' is marked production"):
        generate(tmp_path / "after.sqlite", lambda _: pytest.fail("asked for a password"))

    assert not (tmp_path / "after.sqlite").exists()
    assert [d.id for d in datasets.list()] == [made_before]
    assert api.get_dataset(datasets, made_before).id == made_before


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
            code_commit="f" * 40,
            out=out,
        )

    assert made.dataset.code_commit == "f" * 40
    assert api.get_dataset(datasets, made.dataset.id) == made.dataset
    report = api.write_json_report(made.dataset, tmp_path / "report")
    assert report.read_text("utf-8") == made.record_path.read_text("utf-8")
    assert made.target == str(out)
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
    phases = ["read", "baseline", "generate", "fidelity", "integrity", "privacy", "charts"]
    assert list(made.phase_ms) == [*phases, "write", "record"]
    assert all(ms >= 0 for ms in made.phase_ms.values())
    (completed,) = [
        r for r in caplog.records if getattr(r, "event", None) == "generation.completed"
    ]
    assert completed.__dict__["phase_ms"] == made.phase_ms
    logged = " ".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    assert "customer 1" not in logged
    assert "gold" not in logged


def test_a_declared_link_holds_beside_an_inferred_one_to_a_farther_table(tmp_path: Path) -> None:
    # AdventureWorks with its foreign keys declared: the run also selects emailaddress ->
    # businessentity, which holds ids that no person has.
    path = tmp_path / "people.db"
    people = [i for i in range(1, 61) if i % 4]
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.executescript(
            "CREATE TABLE businessentity (businessentityid INTEGER PRIMARY KEY);"
            "CREATE TABLE person (businessentityid INTEGER PRIMARY KEY"
            " REFERENCES businessentity (businessentityid), lastname TEXT);"
            "CREATE TABLE emailaddress (businessentityid INTEGER NOT NULL"
            " REFERENCES person (businessentityid), emailaddressid INTEGER NOT NULL,"
            " PRIMARY KEY (businessentityid, emailaddressid));"
        )
        connection.executemany(
            "INSERT INTO businessentity VALUES (?)", [(i,) for i in range(1, 61)]
        )
        connection.executemany(
            "INSERT INTO person VALUES (?, ?)", [(i, f"name {i}") for i in people]
        )
        connection.executemany(
            "INSERT INTO emailaddress VALUES (?, ?)", [(i, n) for n, i in enumerate(people)]
        )
    adapters, run_id = _analyzed(path)
    uses = {
        r.parent_asset: r.use
        for r in sa.schema_graph(adapters, run_id).relationships
        if r.child_asset == "main.emailaddress"
    }
    assert uses == {"main.person": "declared", "main.businessentity": "selected"}

    made = api.generate(
        adapters,
        run_id,
        datasets=api.in_memory(),
        password_of=_no_password,
        trace_id="a" * 32,
        out=tmp_path / "copy.sqlite",
    )
    assert len(made.dataset.relationships) == 3
    assert [c for c in made.dataset.checks if c.violations] == []


def test_generates_a_parquet_folder_with_its_manifest(tmp_path: Path) -> None:
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))
    out = tmp_path / "shop"
    made = api.generate(
        adapters,
        run_id,
        datasets=api.in_memory(),
        password_of=_no_password,
        trace_id="a" * 32,
        out=out,
        out_format="parquet",
    )

    assert made.record_path == tmp_path / "shop.json"
    manifest = (out / "manifest.json").read_bytes()
    assert made.dataset.sha256 == hashlib.sha256(manifest).hexdigest()
    listed = json.loads(manifest)
    assert {Path(p.name) for p in out.iterdir()} == {
        Path("manifest.json"),
        *(Path(t["file"]) for t in listed["tables"]),
    }
    for table in listed["tables"]:
        assert table["sha256"] == hashlib.sha256((out / table["file"]).read_bytes()).hexdigest()
    assert listed["relationships"] == [
        r.model_dump(mode="json") for r in made.dataset.relationships
    ]
    assert listed["keys"] == [k.model_dump(mode="json") for k in made.dataset.keys]

    files = {t["name"]: (out / t["file"]).as_posix() for t in listed["tables"]}
    with duckdb.connect() as parquet:
        rows = {
            name: parquet.execute(f"SELECT count(*) FROM '{file}'").fetchone()  # noqa: S608
            for name, file in files.items()
        }
        types = dict(
            parquet.execute(
                f"SELECT column_name, column_type FROM (DESCRIBE '{files['main.purchase']}')"  # noqa: S608
            ).fetchall()
        )
    assert rows == {"main.customer": (40,), "main.product": (15,), "main.purchase": (200,)}
    assert types == {
        "purchase_id": "BIGINT",
        "customer_id": "BIGINT",
        "product_id": "BIGINT",
        "bought": "DATE",
        "quantity": "BIGINT",
    }

    with pytest.raises(api.GenerationError, match="never overwritten"):
        api.generate(
            adapters,
            run_id,
            datasets=api.in_memory(),
            password_of=_no_password,
            trace_id="b" * 32,
            out=out,
            out_format="parquet",
        )


def test_binary_values_are_written_to_parquet_as_bytes(tmp_path: Path) -> None:
    source = tmp_path / "files.db"
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("CREATE TABLE doc (id INTEGER PRIMARY KEY, body BLOB)")
        connection.executemany(
            "INSERT INTO doc VALUES (?, ?)", [(i, bytes([i, 0, 255])) for i in range(30)]
        )
    adapters, run_id = _analyzed(source)
    out = tmp_path / "files"
    api.generate(
        adapters,
        run_id,
        datasets=api.in_memory(),
        password_of=_no_password,
        trace_id="a" * 32,
        out=out,
        out_format="parquet",
    )

    with duckdb.connect() as parquet:
        bodies = parquet.execute(
            "SELECT body FROM read_parquet(?)", [(out / "main.doc.parquet").as_posix()]
        )
        values = [b for (b,) in bodies.fetchall()]
    assert len(values) == 30
    assert all(isinstance(b, bytes) and len(b) == 3 for b in values)


def test_unknown_or_incomplete_output_is_refused(tmp_path: Path) -> None:
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))
    for out_format, message in (("csv", "not sqlite"), ("postgresql", "needs the new database")):
        with pytest.raises(api.GenerationError, match=message):
            api.generate(
                adapters,
                run_id,
                datasets=api.in_memory(),
                password_of=_no_password,
                trace_id="a" * 32,
                out_format=out_format,
            )


def test_a_published_record_still_loads_without_its_commit() -> None:
    path = Path(__file__).parents[3] / "reports/mirage/v0.1.0/pagila/dataset/dataset.json"
    published = api.SyntheticDataset.model_validate_json(path.read_text("utf-8"))

    assert (published.data_mirage_version, published.code_commit) == ("0.1.0", None)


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


def test_an_undecided_claim_is_refused_until_a_person_accepts_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    adapters, run_id = _analyzed(_shop(tmp_path / "bare.db", declared=False))

    def load(run_id: UUID) -> Blueprint:
        return SchemaArchaeologistCatalog(adapters).load(run_id)[1]

    selected = load(run_id)
    # A run with a bar no claim reaches: what the first run selected is undecided in this one.
    strict = sa.RunConfig(
        model=adapters.model,
        model_sha256=adapters.model_sha256,
        min_key_confidence=0.99,
        min_relationship_confidence=0.99,
    )
    source = sa.get_source(adapters, "shop")
    run = sa.analyze(adapters, source, None, trace_id="u" * 32, config=strict)
    refused = load(run.id)
    assert (refused.keys, refused.relationships) == ((), ())
    assert refused.tables == selected.tables

    undecided = sa.build_report(adapters, run.id).undecided
    assert {c.kind for c in undecided} == {"key", "relationship"}
    for claim in undecided:
        sa.record_verdict(adapters, claim.id, "accept", decided_by="test")
    caplog.set_level(logging.INFO)
    accepted = load(run.id)
    assert (accepted.keys, accepted.relationships) == (selected.keys, selected.relationships)
    (read,) = [r for r in caplog.records if getattr(r, "event", None) == "generation.graph_read"]
    assert vars(read)["relationships_by_use"] == {"accepted": len(selected.relationships)}


def _versions(
    adapters: sa.Adapters, run_id: UUID, datasets: api.DatasetRepository, out: Path, series: str
) -> list[api.SyntheticDataset]:
    """Seeds 0 and 1 in `series`, and seed 2 in no series."""
    return [
        api.generate(
            adapters,
            run_id,
            datasets=datasets,
            password_of=_no_password,
            trace_id="a" * 32,
            seed=seed,
            out=out / f"seed{seed}.sqlite",
            series=in_series,
        ).dataset
        for seed, in_series in ((0, series), (1, series), (2, None))
    ]


def test_a_series_chains_its_versions_and_diff_shows_what_changed(tmp_path: Path) -> None:
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))
    datasets = api.in_memory()
    first, second, loose = _versions(adapters, run_id, datasets, tmp_path, "nightly")
    assert (first.series, first.parent_id) == ("nightly", None)
    assert (second.series, second.parent_id) == ("nightly", first.id)
    assert (loose.series, loose.parent_id) == (None, None)
    assert datasets.list(series="nightly") == [second, first]
    record = json.loads((tmp_path / "seed1.json").read_text(encoding="utf-8"))
    assert (record["series"], record["parent_id"]) == ("nightly", str(first.id))

    snapshot = sa.get_run(adapters, run_id).snapshot_id
    lines = api.diff_datasets(adapters, datasets, first.id, second.id)
    assert lines[:11] == (
        f"dataset: {first.id} -> {second.id}",
        "series: nightly",
        f"parent: none -> {first.id}",
        "source: shop",
        f"run: {run_id}",
        f"snapshot: {snapshot}",
        f"data mirage version: {first.data_mirage_version}",
        f"sha256: {first.sha256} -> {second.sha256}",
        "config:",
        "  seed: 0 -> 1",
        "rows: 255",
    )
    fidelity = lines.index("fidelity, median of each metric family:")
    assert [line.split(":")[0] for line in lines[fidelity + 1 : fidelity + 6]] == [
        "  column",
        "  pair",
        "  relationship",
        "  cross pair",
        "  uniqueness preserved",
    ]
    assert re.fullmatch(r"  column: \d\.\d{3} -> \d\.\d{3} \([+-]\d\.\d{3}\)", lines[fidelity + 1])
    assert lines[-1].startswith("  warnings: ")
    same = api.diff_datasets(adapters, datasets, first.id, first.id)
    assert "config: unchanged" in same
    assert all(not line.endswith(")") or line.endswith("(+0.000)") for line in same)


def test_a_series_refuses_a_bad_name_and_another_source(tmp_path: Path) -> None:
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))
    datasets = api.in_memory()
    for name in ("", "-nightly", "night/ly", "x" * 64):
        with pytest.raises(api.GenerationError, match="series name"):
            api.generate(
                adapters,
                run_id,
                datasets=datasets,
                password_of=_no_password,
                trace_id="a" * 32,
                out=tmp_path / "bad.sqlite",
                series=name,
            )
    _versions(adapters, run_id, datasets, tmp_path, "nightly")
    other = sa.add_source(
        adapters, name="other", url=f"sqlite:///{(tmp_path / 'shop.db').as_posix()}"
    )
    sa.take_snapshot(adapters, other, None)
    other_run = sa.analyze(adapters, other, None, trace_id="t" * 32)
    with pytest.raises(api.GenerationError, match="holds datasets of source 'shop'"):
        api.generate(
            adapters,
            other_run.id,
            datasets=datasets,
            password_of=_no_password,
            trace_id="b" * 32,
            out=tmp_path / "other.sqlite",
            series="nightly",
        )
    assert not (tmp_path / "other.sqlite").exists()


class _Overlapping(InMemoryDatasetRepository):
    """Another run stores `other` into the series right after this run's first look at it."""

    def __init__(self, other: api.SyntheticDataset) -> None:
        super().__init__()
        self._other: api.SyntheticDataset | None = other

    def list(
        self, run_id: UUID | None = None, series: str | None = None
    ) -> list[api.SyntheticDataset]:
        found = super().list(run_id, series)
        if self._other is not None:
            self.add(self._other)
            self._other = None
        return found


def test_the_parent_is_the_latest_version_when_the_record_is_stored(tmp_path: Path) -> None:
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))
    first, *_ = _versions(adapters, run_id, api.in_memory(), tmp_path, "nightly")
    datasets = _Overlapping(first)
    made = api.generate(
        adapters,
        run_id,
        datasets=datasets,
        password_of=_no_password,
        trace_id="b" * 32,
        seed=5,
        out=tmp_path / "late.sqlite",
        series="nightly",
    ).dataset
    # The series was empty when generation started; the overlapping run's version is the parent.
    assert made.parent_id == first.id
    assert datasets.list(series="nightly") == [made, first]


@pytest.mark.postgres
def test_postgres_stores_a_series_and_refuses_a_missing_parent(
    postgres_url: str, tmp_path: Path
) -> None:
    config = Config(Path(__file__).parents[3] / "alembic.ini")
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))
    datasets = api.connect(postgres_url)
    series = f"pg-{uuid4().hex}"
    first, second, loose = _versions(adapters, run_id, datasets, tmp_path, series)
    assert datasets.list(series=series) == [second, first]
    assert api.get_dataset(datasets, second.id).parent_id == first.id
    assert api.get_dataset(datasets, loose.id) == loose

    orphan = second.model_copy(update={"id": uuid4(), "parent_id": uuid4()})
    with pytest.raises(DBAPIError, match="foreign key"):
        datasets.add(orphan)


@pytest.mark.postgres
def test_dataset_version_revision_downgrades_and_upgrades(
    postgres_url: str, tmp_path: Path
) -> None:
    """0006 only adds the two columns: going back to 0005 keeps every dataset, still immutable,
    and going forward again restores the columns, with the series and parents lost."""
    config = Config(Path(__file__).parents[3] / "alembic.ini")
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))
    first, *_ = _versions(adapters, run_id, api.connect(postgres_url), tmp_path, uuid4().hex)
    columns = text(
        "SELECT count(*) FROM information_schema.columns WHERE table_name = 'synthetic_dataset'"
        " AND column_name IN ('series', 'parent_id')"
    )
    stored = text("SELECT count(*) FROM synthetic_dataset WHERE id = :id")
    engine = create_engine(postgres_url)
    try:
        command.downgrade(config, "0005")
        with engine.connect() as connection:
            assert connection.execute(columns).scalar() == 0
            assert connection.execute(stored, {"id": first.id}).scalar() == 1
        with engine.begin() as connection, pytest.raises(DBAPIError, match="append-only"):
            connection.execute(text("UPDATE synthetic_dataset SET sha256 = sha256"))
        command.upgrade(config, "head")
        with engine.connect() as connection:
            assert connection.execute(columns).scalar() == 2
    finally:
        command.upgrade(config, "head")
        engine.dispose()
    assert api.get_dataset(api.connect(postgres_url), first.id).series is None


def test_a_scaled_copy_records_its_scale_and_each_tables_rule(tmp_path: Path) -> None:
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))
    assert sa.get_roles(adapters, run_id) == {
        "main.customer": "entity",
        "main.product": "entity",
        "main.purchase": "fact",
    }

    def generate(out: str, **options: object) -> api.Generation:
        return api.generate(
            adapters,
            run_id,
            datasets=api.in_memory(),
            password_of=_no_password,
            trace_id="a" * 32,
            out=tmp_path / out,
            **options,  # type: ignore[arg-type]
        )

    made = generate("big.db", scale=2, keep=["main.product"])
    config = made.dataset.config
    assert config.scale == 2
    assert {t: (r.rule, r.reason) for t, r in config.table_rules.items()} == {
        "main.customer": ("scale", "entity"),
        "main.product": ("keep", "keep_option"),
        "main.purchase": ("scale", "fact"),
    }
    # Each generated customer draws its purchases from the source's: twice the customers,
    # twice the purchases.
    assert {t.name: t.rows for t in made.dataset.tables} == {
        "main.customer": 80,
        "main.product": 15,
        "main.purchase": 400,
    }
    assert all(c.violations == 0 for c in made.dataset.checks)

    # A record written before issue 57 has no scale and no rules, and still loads.
    record = json.loads(made.record_path.read_text("utf-8"))
    del record["config"]["scale"], record["config"]["table_rules"]
    old = api.SyntheticDataset.model_validate(record)
    assert (old.config.scale, old.config.table_rules) == (1, {})

    # A rejected role claim leaves its table without a role, so it scales.
    role = next(
        c
        for c in sa.get_claims(adapters, run_id)
        if isinstance(c, sa.InferredRole) and c.asset == "main.product"
    )
    sa.record_verdict(adapters, role.id, "reject", decided_by="test")
    rules = generate("again.db", scale=2).dataset.config.table_rules
    assert (rules["main.product"].rule, rules["main.product"].reason) == ("scale", "no_role")

    # The source has 255 rows: 510 at scale 2.
    for options, message in (
        ({"scale": 0}, "positive number"),
        ({"scale": -2}, "positive number"),
        ({"scale": float("nan")}, "positive number"),
        ({"scale": float("inf")}, "positive number"),
        ({"scale": 1e308}, "about inf rows"),  # finite, but rows times it is not
        ({"scale": 2, "max_rows": 509}, "about 510 rows, over the limit of 509"),
        ({"max_rows": 0}, "at least 1"),
        ({"scale": 2, "keep": ["main.nope"]}, "main.nope"),
    ):
        with pytest.raises(api.GenerationError, match=message):
            generate("never.db", **options)
    assert not list(tmp_path.glob("never*"))
    assert generate("limit.db", scale=2, max_rows=510).dataset.config.max_rows == 510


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
        code_commit="f" * 40,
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
def test_postgresql_output_round_trips_through_analyze(
    postgres_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = make_url(postgres_url)
    monkeypatch.setenv("PGPASSWORD", server.password or "")  # libpq's, for the output
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    names = [f"datafoundry_test_copy_{uuid4().hex}" for _ in range(2)]
    targets = [
        URL.create(
            server.drivername,
            username=server.username,
            host=server.host,
            port=server.port,
            database=name,
        ).render_as_string()
        for name in names
    ]
    adapters, run_id = _analyzed(_shop(tmp_path / "shop.db", declared=True))

    def generate(target: str) -> api.Generation:
        return api.generate(
            adapters,
            run_id,
            datasets=api.in_memory(),
            password_of=_no_password,
            trace_id="a" * 32,
            seed=3,
            out=target,
            out_format="postgresql",
        )

    admin = create_engine(postgres_url, isolation_level="AUTOCOMMIT")
    try:
        made = generate(targets[0])
        assert made.target == targets[0]
        assert (
            made.record_path == tmp_path / ".datafoundry" / "datasets" / f"{made.dataset.id}.json"
        )
        assert generate(targets[1]).dataset.sha256 == made.dataset.sha256
        with pytest.raises(api.GenerationError, match="never overwritten"):
            generate(targets[0])

        copy = sa.in_memory()
        variable = "DATAFOUNDRY_TEST_COPY_PASSWORD"
        monkeypatch.setenv(variable, server.password or "")
        source = sa.add_source(copy, name="copy", url=targets[0], password_env=variable)
        sa.take_snapshot(copy, source, server.password)
        run = sa.analyze(copy, source, server.password, trace_id="b" * 32)
        _, blueprint = SchemaArchaeologistCatalog(copy).load(run.id)
        assert made.dataset.relationships
        assert set(made.dataset.relationships) <= set(blueprint.relationships)
        assert {t.name for t in blueprint.tables} == {t.name for t in made.dataset.tables}
    finally:
        with admin.connect() as connection:
            for name in names:
                connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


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
        with sqlite3.connect(made.target) as copy:
            [table] = [r[0] for r in copy.execute("SELECT name FROM sqlite_master")]
            count = f'SELECT count(*) FROM "{table}"'  # noqa: S608 - the copy's own name
            assert copy.execute(count).fetchone() == (40,)
        copy.close()
    finally:
        source_engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()
