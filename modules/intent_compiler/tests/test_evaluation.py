"""Ticket 409's case files and the reference ceiling."""

import json
import os
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest

from intent_compiler import api
from intent_compiler.evaluation.cases import reference_intent
from intent_compiler.evaluation.reference import ReferenceResult
from intent_compiler.ir.model import Read


@pytest.mark.parametrize(
    ("case_set", "version", "prefix", "counts"),
    [
        (
            "development",
            1,
            "d",
            {"compile": 28, "out_of_scope": 6, "unknown_data": 3, "ambiguous": 3},
        ),
        ("holdout", 2, "k", {"compile": 11, "out_of_scope": 2, "unknown_data": 1, "ambiguous": 1}),
    ],
)
def test_case_files_hold_ticket_409s_mix_and_every_reference_parses(
    case_set: str, version: int, prefix: str, counts: dict[str, int]
) -> None:
    cases = api.load_cases(case_set)  # type: ignore[arg-type]
    assert (cases.version, cases.case_set, cases.source) == (version, case_set, "northwind")
    assert [c.id for c in cases.cases] == [
        f"{prefix}{n:02d}" for n in range(1, len(cases.cases) + 1)
    ]
    assert Counter(c.reason_class or c.expect for c in cases.cases) == counts
    for case in cases.cases:
        if case.expect == "compile":
            intent = reference_intent(case, cases, "main")
            assert intent.source == "northwind"
            tables = [s.table for s in intent.steps if isinstance(s, Read)]
            assert tables
            assert all(t.startswith("main.") and t.count(".") == 1 for t in tables)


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
def test_every_reference_compiles_runs_and_repeats_on_northwind(tmp_path: Path) -> None:
    from schema_archaeologist import api as sa

    server_url = os.environ.get("DATAFOUNDRY_BENCHMARK_DATABASE_URL")
    if not server_url:
        pytest.skip("DATAFOUNDRY_BENCHMARK_DATABASE_URL is not set.")
    prepared = sa.prepare_postgres(sa.load_benchmark("northwind"), server_url)
    for case_set in ("development", "holdout"):
        evaluation = api.evaluate_reference(
            prepared.source.url, prepared.password, tmp_path / case_set, case_set=case_set
        )
        assert evaluation.passed, [r for r in evaluation.results if not r.passed]
