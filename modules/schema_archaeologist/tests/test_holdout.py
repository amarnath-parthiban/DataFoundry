"""The sealed holdout: a pinned local dump, kept apart from `eval`, scored once."""

import importlib.util
import shutil
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

import pytest

from schema_archaeologist.domain.scoring import ScoringModel
from schema_archaeologist.domain.structure import DeclaredRelationship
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


def test_no_holdout_is_a_benchmark_eval_can_list() -> None:
    holdouts = {benchmarks.SEALED_HOLDOUT, *benchmarks.RETIRED_HOLDOUTS}
    assert holdouts == {"musicbrainz", "ctu_financial"}
    assert benchmarks.SEALED_HOLDOUT not in benchmarks.RETIRED_HOLDOUTS
    assert not holdouts & set(benchmarks.benchmark_names())


def test_the_sealed_holdout_keeps_its_answers_out_of_the_repository() -> None:
    package = files("schema_archaeologist.evaluation") / "holdout" / benchmarks.SEALED_HOLDOUT
    assert not (package / "ground_truth.json").is_file()


def test_a_holdout_without_committed_answers_derives_them_from_its_pinned_dump(
    tmp_path: Path, school: tuple[benchmarks.Benchmark, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    holdout = _holdout(school, tmp_path / "cache")
    package = tmp_path / "package" / "holdout" / "school"
    package.mkdir(parents=True)
    (package / "source.json").write_text(holdout.source.model_dump_json(), encoding="utf-8")
    (package / "undeclared_but_valid.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(benchmarks, "files", lambda _: tmp_path / "package")
    monkeypatch.setenv("DATAFOUNDRY_BENCHMARK_DIR", str(tmp_path / "cache"))
    loaded = benchmarks.load_benchmark("school", holdout=True)
    assert loaded.ground_truth == school[0].ground_truth


@pytest.mark.parametrize("script", ["dump_holdout.py", "evaluate_holdout.py"])
def test_the_holdout_scripts_take_a_holdout_by_name(
    script: str, tmp_path: Path, repo_root: Path
) -> None:
    path = repo_root / "scripts" / script
    done = subprocess.run(  # noqa: S603 - this interpreter and a repository script
        [sys.executable, str(path), "nope", str(tmp_path / "out.json")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2
    assert "musicbrainz" in done.stdout
    assert "ctu_financial" in done.stdout
    assert not (tmp_path / "out.json").exists()


def test_a_holdout_download_that_does_not_match_its_pin_is_deleted_and_refused(
    tmp_path: Path, repo_root: Path
) -> None:
    path = repo_root / "scripts" / "dump_holdout.py"
    spec = importlib.util.spec_from_file_location("dump_holdout", path)
    assert spec is not None
    assert spec.loader is not None
    dump = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dump)
    copy = tmp_path / "x.sql"  # fetched by an earlier run, so nothing is downloaded here
    copy.write_bytes(b"CREATE TABLE t (a INTEGER);")
    url, pin = "https://example.invalid/x.sql", benchmarks.sha256_of(copy)
    assert dump._download(url, tmp_path, "script", pin)["sha256"] == pin
    with pytest.raises(BenchmarkError, match="expected"):
        dump._download(url, tmp_path, "script", "0" * 64)
    assert not copy.exists()
    with pytest.raises(BenchmarkError, match="https"):
        dump._download("http://example.invalid/x.sql", tmp_path, "script")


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
    report = harness.evaluate_holdout(
        holdout, model, sha256, trace_id="a" * 32, code_commit="f" * 40
    )
    assert report.code_commit == "f" * 40
    assert report.result.database == "school"
    assert report.result.keys.recall > 0
    assert report.calibration.count > 0
    # Misses carry the benchmarks' failure classes, from the structure and the claims only.
    composite = DeclaredRelationship(
        from_asset="main.enrolment",
        from_columns=("student_id", "course_id"),
        to_asset="main.course",
        to_columns=("course_id", "teacher_id"),
    )
    truth = holdout.ground_truth
    unfound = holdout.model_copy(
        update={
            "ground_truth": truth.model_copy(
                update={"relationships": (*truth.relationships, composite)}
            )
        }
    )
    misses = harness.evaluate_holdout(unfound, model, sha256, trace_id="a" * 32).result.misses
    assert ("relationship", "false negative", "composite missed") in {
        (m.claim, m.error, m.failure_class) for m in misses
    }
    trained = ScoringModel.model_validate(
        {
            **model.model_dump(),
            "kind": "trained",
            "trained_on": [{"database": "school", "sha256": "0" * 64}],
        }
    )
    with pytest.raises(harness.EvaluationError, match="not a holdout"):
        harness.evaluate_holdout(holdout, trained, sha256, trace_id="a" * 32)
