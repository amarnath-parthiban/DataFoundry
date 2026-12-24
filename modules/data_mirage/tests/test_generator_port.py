"""The `Generator` port (ticket 105): the use case makes rows through whichever generator it is
given, and checks, measures and audits that generator's output like the built-in one's."""

import dataclasses
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from uuid import uuid4

import pytest

from data_mirage.application.generation import Generation, generate_dataset
from data_mirage.application.ports import Generator
from data_mirage.domain.generation import Generated, IntegrityError, generate
from data_mirage.domain.model import Blueprint, GeneratedTable, GenerationConfig, SourceTable
from data_mirage.infrastructure.catalog import SchemaArchaeologistCatalog
from data_mirage.infrastructure.reader import DuckDbValueReader
from data_mirage.infrastructure.repositories import InMemoryDatasetRepository
from data_mirage.infrastructure.writer import SqliteDatasetWriter
from schema_archaeologist import api as sa


def _run(tmp_path: Path, generator: Generator) -> tuple[Generation, InMemoryDatasetRepository]:
    path = tmp_path / "shop.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(
            "CREATE TABLE customer (customer_id INTEGER PRIMARY KEY, tier TEXT, age INTEGER);"
            "CREATE TABLE purchase (purchase_id INTEGER PRIMARY KEY,"
            " customer_id INTEGER NOT NULL REFERENCES customer (customer_id), amount REAL);"
        )
        connection.executemany(
            "INSERT INTO customer VALUES (?, ?, ?)",
            [(i, ["gold", "silver"][i % 2], 20 + i % 30) for i in range(1, 61)],
        )
        connection.executemany(
            "INSERT INTO purchase VALUES (?, ?, ?)",
            [(i, (i * 7) % 60 + 1, (i % 11) * 2.5) for i in range(1, 181)],
        )
    connection.close()
    adapters = sa.in_memory()
    source = sa.add_source(adapters, name="shop", url=f"sqlite:///{path.as_posix()}")
    sa.take_snapshot(adapters, source, None)
    run_id = sa.analyze(adapters, source, None, trace_id="g" * 32).id
    datasets = InMemoryDatasetRepository()
    made = generate_dataset(
        catalog=SchemaArchaeologistCatalog(adapters),
        reader=DuckDbValueReader(),
        generator=generator,
        writer=SqliteDatasetWriter(),
        datasets=datasets,
        dataset_id=uuid4(),
        run_id=run_id,
        password_of=lambda _: None,
        config=GenerationConfig(seed=3),
        target=str(tmp_path / "out" / "shop.sqlite"),
        record_path=tmp_path / "out" / "shop.json",
        trace_id="g" * 32,
    )
    return made, datasets


def test_the_given_generator_makes_the_rows_and_the_baseline_stays_built_in(
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    def adapter(
        blueprint: Blueprint, source: Mapping[str, SourceTable], config: GenerationConfig
    ) -> Generated:
        calls.append(config.generator)
        return generate(blueprint, source, config)

    made, datasets = _run(tmp_path, adapter)
    assert calls == ["gaussian_copula"]  # once, for the written rows; never for the baseline
    assert made.dataset.baseline_fidelity is not None
    assert made.dataset.baseline_fidelity.generator == "independent_marginals"
    assert datasets.get(made.dataset.id) == made.dataset


def test_a_generator_that_breaks_a_relationship_is_refused(tmp_path: Path) -> None:
    def orphaning(
        blueprint: Blueprint, source: Mapping[str, SourceTable], config: GenerationConfig
    ) -> Generated:
        made = generate(blueprint, source, config)
        tables = []
        for table in made.tables:
            columns = dict(table.columns)
            if table.name == "main.purchase":
                columns["customer_id"] = [-1, *columns["customer_id"][1:]]  # no such customer
            tables.append(GeneratedTable(name=table.name, columns=columns))
        return dataclasses.replace(made, tables=tuple(tables))

    with pytest.raises(IntegrityError, match="purchase"):
        _run(tmp_path, orphaning)
    assert not (tmp_path / "out" / "shop.sqlite").exists()
