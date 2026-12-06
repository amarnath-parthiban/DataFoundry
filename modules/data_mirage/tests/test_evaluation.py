"""The evaluation suite (ticket 106): the harness on a small local database, and the benchmarks."""

import json
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from data_mirage import api
from data_mirage.domain.model import (
    RARE_COPY_MIN_HELD_OUT_ROWS,
    Charts,
    Fidelity,
    GenerationConfig,
    Key,
    PrivacyRisk,
    Relationship,
    SyntheticDataset,
    TablePrivacy,
)
from data_mirage.evaluation.harness import DatabaseResult, assess, evaluate_source
from schema_archaeologist import api as sa


def _shop(path: Path) -> Path:
    with sqlite3.connect(path) as connection:
        connection.executescript("""
            CREATE TABLE customer (customer_id INTEGER, tier TEXT, age INTEGER, score REAL);
            CREATE TABLE purchase (purchase_id INTEGER, customer_id INTEGER, amount REAL);
        """)
        connection.executemany(
            "INSERT INTO customer VALUES (?, ?, ?, ?)",
            [(i, ["gold", "silver"][i % 2], 20 + i % 40, i * 0.5 + i % 7) for i in range(200)],
        )
        connection.executemany(
            "INSERT INTO purchase VALUES (?, ?, ?)",
            [(i, (i * 7) % 200, (i % 13) * 2.5) for i in range(600)],
        )
    connection.close()
    return path


def _evaluated(
    tmp_path: Path, bar: api.PassBar | None = None, compared_bar: api.PassBar | None = None
) -> DatabaseResult:
    adapters = sa.in_memory()
    source = sa.add_source(
        adapters, name="shop", url=f"sqlite:///{_shop(tmp_path / 'shop.db').as_posix()}"
    )
    # Nothing is declared in the file: the Keys and Relationships come from "ground truth".
    return evaluate_source(
        "shop",
        source,
        None,
        [
            Key(table="main.customer", columns=("customer_id",), primary=True),
            Key(table="main.purchase", columns=("purchase_id",), primary=True),
        ],
        [
            Relationship(
                child="main.purchase",
                child_columns=("customer_id",),
                parent="main.customer",
                parent_columns=("customer_id",),
            )
        ],
        seeds=[0, 1],
        trace_id="e" * 32,
        bar=bar or api.PassBar(),
        source_sha256="0" * 64,
        engine="sqlite",
        compared_bar=compared_bar,
    )


def test_each_seed_is_measured_and_summarised(tmp_path: Path) -> None:
    result = _evaluated(tmp_path)
    assert [r.seed for r in result.seeds] == [0, 1]
    assert (result.tables, result.keys, result.relationships) == (2, 2, 1)
    for run in result.seeds:
        assert run.integrity_violations == 0
        assert run.median_column_fidelity is not None
        assert 0 <= run.median_column_fidelity <= 1
        assert run.median_pair_fidelity is not None
        assert run.median_cross_pair_fidelity is not None
        assert run.max_dcr_share is not None
        # customer has 40 held-out rows and purchase 120: only purchase's AUC is judged.
        assert run.max_assessed_membership_auc is not None
        assert 0 <= run.max_assessed_membership_auc <= 1
        assert {"read", "generate", "fidelity", "privacy", "write"} <= set(run.phase_ms)
        assert "integrity" not in run.missed
    assert {"seconds", "median_column_fidelity"} <= set(result.summary)
    spread = result.summary["median_column_fidelity"]
    assert spread.low <= spread.mean <= spread.high
    assert result.passed == all(not r.missed for r in result.seeds)
    assert result.compared_passed is None
    assert all(r.compared_missed is None for r in result.seeds)


def test_a_missed_bar_is_reported_with_its_failure_class(tmp_path: Path) -> None:
    impossible = api.PassBar(
        min_median_column_fidelity=1.01,
        max_dcr_share=-1,
        min_dcr_held_out_rows=1,
        latency_targets_s={"shop": 0},
    )
    result = _evaluated(tmp_path, impossible, compared_bar=api.PassBar())
    assert not result.passed
    for run in result.seeds:
        assert {"median_column_fidelity", "dcr_share", "latency"} <= set(run.missed)
        assert {"fidelity_below_bar", "privacy_warning"} <= set(run.failures)
        # The same run judged against the compared bar, which sets no latency target for shop.
        assert run.compared_missed is not None
        assert "latency" not in run.compared_missed
    assert result.compared_passed == all(not r.compared_missed for r in result.seeds)


def _over_its_bound(held_out_rows: int) -> SyntheticDataset:
    """A record whose one table copies rare rows at 0.5 against a bound of 0.03."""
    fidelity = Fidelity(generator="gaussian_copula", columns=(), pairs=(), relationships=())
    table = TablePrivacy(
        table="main.t",
        columns=("x",),
        exact_copy_rate=0.5,
        dcr_share=None,
        compared_rows=0,
        reference_rows=0,
        rare_labels={},
        held_out_rows=held_out_rows,
        rare_copy_rate=0.5,
        natural_rare_copy_rate=0,
        rare_copy_bound=0.03,
    )
    return SyntheticDataset(
        id=uuid4(),
        analysis_run_id=uuid4(),
        data_source="shop",
        created_at=datetime.now(UTC),
        trace_id="e" * 32,
        data_mirage_version="0",
        config=GenerationConfig(),
        sha256="0" * 64,
        tables=(),
        keys=(),
        relationships=(),
        checks=(),
        fidelity=fidelity,
        baseline_fidelity=fidelity.model_copy(update={"generator": "independent_marginals"}),
        privacy_risk=PrivacyRisk(tables=(table,), warnings=()),
        charts=Charts(histograms=(), categories=(), correlations=()),
    )


@pytest.mark.parametrize(
    "held_out_rows", [RARE_COPY_MIN_HELD_OUT_ROWS - 1, RARE_COPY_MIN_HELD_OUT_ROWS]
)
def test_the_rare_copy_bar_judges_only_tables_with_enough_held_out_rows(
    held_out_rows: int,
) -> None:
    dataset = _over_its_bound(held_out_rows)
    judged = held_out_rows >= RARE_COPY_MIN_HELD_OUT_ROWS
    run = assess(dataset, 1.0, api.PassBar(), "shop")
    assert api.PassBar().version == "3"
    assert run.max_rare_copy_excess == pytest.approx(0.47)  # every table's, still reported
    assert (run.max_assessed_rare_copy_excess is not None) == judged
    assert ("rare_copy_rate" in run.missed) == judged
    # Version "2" judged every table, so it stays computable for the side-by-side release.
    assert "rare_copy_rate" in assess(dataset, 1.0, api.PASS_BAR_V2, "shop").missed


@pytest.mark.benchmark
@pytest.mark.parametrize("name", ["chinook", "tpch", "northwind", "pagila", "adventureworks"])
def test_benchmark_evaluates(name: str, tmp_path: Path) -> None:
    """Three seeds per database (ticket 106). Bars may be missed: they are reported, not
    asserted. A crash or an integrity violation fails."""
    server_url = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
    if name not in {"chinook", "tpch"} and not server_url:
        pytest.skip("DATAFOUNDRY_BENCHMARK_DATABASE_URL is not set.")
    report = api.evaluate_benchmarks(
        [name], seeds=[0, 1, 2], trace_id="b" * 32, server_url=server_url
    )
    path = api.write_mirage_evaluation(report, tmp_path / "evaluation")
    written = json.loads(path.read_text("utf-8"))
    assert [d["database"] for d in written["databases"]] == [name]
    (database,) = report.databases
    assert [r.seed for r in database.seeds] == [0, 1, 2]
    for run in database.seeds:
        assert run.error_class is None, f"seed {run.seed}: {run.error_class}"
        assert run.integrity_violations == 0
    assert datetime.fromisoformat(written["started_at"]) <= datetime.now(UTC)
