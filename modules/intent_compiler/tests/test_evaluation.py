"""Ticket 409's case files and the reference ceiling."""

import hashlib
import json
import os
from collections import Counter
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

import pytest

from intent_compiler import api
from intent_compiler.evaluation.cases import CaseSet, reference_intent
from intent_compiler.evaluation.reference import ReferenceResult
from intent_compiler.ir.model import Read

HOLDOUT_MIX = {"compile": 22, "out_of_scope": 4, "unknown_data": 2, "ambiguous": 2}


@pytest.mark.parametrize(
    ("case_set", "source", "version", "prefix", "counts"),
    [
        (
            "development",
            "northwind",
            1,
            "d",
            {"compile": 28, "out_of_scope": 6, "unknown_data": 3, "ambiguous": 3},
        ),
        ("holdout", "northwind", 3, "n", HOLDOUT_MIX),
        ("holdout_chinook", "chinook", 3, "c", HOLDOUT_MIX),
    ],
)
def test_case_files_hold_ticket_409s_mix_and_every_reference_parses(
    case_set: str, source: str, version: int, prefix: str, counts: dict[str, int]
) -> None:
    cases = api.load_cases(case_set)  # type: ignore[arg-type]
    assert (cases.version, cases.case_set, cases.source) == (version, case_set, source)
    assert [c.id for c in cases.cases] == [
        f"{prefix}{n:02d}" for n in range(1, len(cases.cases) + 1)
    ]
    assert Counter(c.reason_class or c.expect for c in cases.cases) == counts
    for case in cases.cases:
        if case.expect == "compile":
            intent = reference_intent(case, cases, "main")
            assert intent.source == source
            tables = [s.table for s in intent.steps if isinstance(s, Read)]
            assert tables
            assert all(t.startswith("main.") and t.count(".") == 1 for t in tables)


@pytest.mark.parametrize(
    ("name", "sha256"),
    [
        ("holdout.json", "8918c08d1db368e66e98be6b42726c05c63b10a5947272cd36309e9a2e5aa859"),
        (
            "holdout_chinook.json",
            "34437ed3d108c6620e1da852f256bb6343a8dce9e68af7cb6a8f4f90b78d62f4",
        ),
    ],
)
def test_the_sealed_holdout_is_the_one_ticket_409_records(name: str, sha256: str) -> None:
    sealed = files("intent_compiler").joinpath("evaluation", name).read_bytes()
    assert hashlib.sha256(sealed.replace(b"\r\n", b"\n")).hexdigest() == sha256


def test_some_development_cases_export() -> None:
    cases = api.load_cases()
    exporting = [
        c.id
        for c in cases.cases
        if c.reference and any(s["op"] == "export" for s in c.reference["steps"])
    ]
    assert len(exporting) >= 2


def test_the_page_says_which_references_miss(tmp_path: Path) -> None:
    evaluation = api.ReferenceEvaluation(
        case_set="development",
        cases_version=1,
        source_kind="postgresql",
        trace_id="t",
        started_at=datetime.now(UTC),
        results=(
            ReferenceResult(
                id="d01",
                compiled=True,
                runs=2,
                deterministic=True,
                result_rows=10,
                result_sha256="a" * 64,
                seconds=0.2,
            ),
            ReferenceResult(id="d02", compiled=False, issues=("unknown_table",), seconds=0.1),
        ),
    )
    assert not evaluation.passed
    json_path, html_path = api.write_evaluation(evaluation, tmp_path / "e")
    assert json.loads(json_path.read_text(encoding="utf-8"))["pass_bar_version"] == 1
    html = html_path.read_text(encoding="utf-8")
    assert "1 of 2 reference Intents miss the ceiling" in html
    assert "unknown_table" in html
    assert "<script" not in html


@pytest.mark.benchmark
@pytest.mark.parametrize(
    ("benchmark", "schema", "case_sets"),
    [
        ("northwind", "public", ("development", "holdout")),
        ("chinook", "main", ("holdout_chinook",)),  # built from SQLite, so its tables are in `main`
    ],
)
def test_every_reference_compiles_runs_and_repeats_on_postgresql(
    benchmark: str, schema: str, case_sets: tuple[CaseSet, ...], tmp_path: Path
) -> None:
    from schema_archaeologist import api as sa

    server_url = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
    if not server_url:
        pytest.skip("DATAFOUNDRY_BENCHMARK_DATABASE_URL is not set.")
    prepared = sa.prepare_postgres(sa.load_benchmark(benchmark), server_url)
    for case_set in case_sets:
        evaluation = api.evaluate_reference(
            prepared.source.url,
            prepared.password,
            tmp_path / case_set,
            case_set=case_set,
            schema=schema,
        )
        assert evaluation.passed, [r for r in evaluation.results if not r.passed]
