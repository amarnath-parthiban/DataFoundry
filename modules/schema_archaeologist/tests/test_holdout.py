"""The sealed holdout: a pinned local dump, kept apart from `eval`, scored once."""

import shutil
from pathlib import Path

import pytest

from schema_archaeologist.domain.scoring import ScoringModel
from schema_archaeologist.evaluation import benchmarks, harness
from schema_archaeologist.evaluation.benchmarks import BenchmarkError, LocalDumpSource
from schema_archaeologist.infrastructure.models import load_model


def _holdout(school: tuple[benchmarks.Benchmark, Path], cache: Path) -> benchmarks.Benchmark:
    """The school fixture's declared file, dumped into the cache as a holdout would be."""
    declared = school[1].with_name("school.db")
    (cache / "holdout").mkdir(parents=True)
    shutil.copy(declared, cache / "holdout" / "school-dump.db")
    source = LocalDumpSource(
        kind="local_dump",
        filename="school-dump.db",
        sha256=benchmarks.sha256_of(declared),
        size=declared.stat().st_size,
        origin="test",
        license="test",
    )
    return school[0].model_copy(update={"source": source})


def test_the_holdout_is_not_a_benchmark_eval_can_list() -> None:
    assert "ctu_financial" not in benchmarks.benchmark_names()


def test_a_local_dump_is_refused_unless_it_matches_its_pin(
    tmp_path: Path, school: tuple[benchmarks.Benchmark, Path]
) -> None:
    holdout = _holdout(school, tmp_path)
    assert isinstance(holdout.source, LocalDumpSource)
    assert benchmarks.local_dump(holdout.source, tmp_path).name == "school-dump.db"
    with (tmp_path / "holdout" / "school-dump.db").open("ab") as dump:
        dump.write(b"tampered")
    with pytest.raises(BenchmarkError, match="expected"):
        benchmarks.prepare(holdout, tmp_path)


def test_the_holdout_is_scored_by_a_model_not_trained_on_it(
    tmp_path: Path, school: tuple[benchmarks.Benchmark, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATAFOUNDRY_BENCHMARK_DIR", str(tmp_path))
    holdout = _holdout(school, tmp_path)
    model, sha256 = load_model()
    report = harness.evaluate_holdout(holdout, model, sha256, trace_id="a" * 32)
    assert report.result.database == "school"
    assert report.result.keys.recall > 0
    assert report.calibration.count > 0
    trained = ScoringModel.model_validate(
        {
            **model.model_dump(),
            "kind": "trained",
            "trained_on": [{"database": "school", "sha256": "0" * 64}],
        }
    )
    with pytest.raises(harness.EvaluationError, match="not a holdout"):
        harness.evaluate_holdout(holdout, trained, sha256, trace_id="a" * 32)
