"""The `eval` harness: leave-one-database-out folds, baselines, calibration and the pass bar."""

import json
import logging
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schema_archaeologist.domain.runs import RunConfig
from schema_archaeologist.domain.structure import DeclaredRelationship
from schema_archaeologist.evaluation import benchmarks, harness, training
from schema_archaeologist.evaluation.benchmarks import GroundTruth, TrueKey
from schema_archaeologist.evaluation.metrics import relationship_id
from schema_archaeologist.infrastructure.models import load_model


def test_each_database_is_scored_by_a_model_not_trained_on_it(
    tmp_path: Path, school: tuple[benchmarks.Benchmark, Path], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    tpch = benchmarks.load_benchmark("tpch")
    report = harness.evaluate_prepared(
        [(tpch, benchmarks.prepare(tpch, tmp_path)), school],
        trace_id="e" * 32,
        code_commit="f" * 40,
    )

    assert report.code_commit == "f" * 40
    assert [d.database for d in report.databases] == ["tpch", "school"]
    for database, model in report.fold_models.items():
        assert model.kind == "trained"
        assert [t.database for t in model.trained_on] == [
            d.database for d in report.databases if d.database != database
        ]
    assert sum(b.count for b in report.calibration.bins) == report.calibration.count > 0
    assert len(report.pass_bar) == 7
    assert report.passed == all(c.passed for c in report.pass_bar)
    checks = {c.name: c for c in report.pass_bar}
    assert len(report.decisions) == 3
    for sure in report.decisions:
        assert (sure.rate, sure.bar) == (checks[sure.name].actual, checks[sure.name].threshold)
    pooled = report.databases[0].relationships + report.databases[1].relationships
    assert report.pooled_relationships == pooled
    # What a person is shown: the selected claims and the undecided ones, counted apart.
    extra = 0
    for d in report.databases:
        assert d.shown_keys is not None
        assert d.shown_relationships is not None
        for selected, shown in ((d.keys, d.shown_keys), (d.relationships, d.shown_relationships)):
            assert shown.true_positives >= selected.true_positives
            assert shown.true_positives + shown.false_negatives == (
                selected.true_positives + selected.false_negatives
            )
            extra += shown.true_positives + shown.false_positives + shown.neutral
            extra -= selected.true_positives + selected.false_positives + selected.neutral
    assert extra == sum(d.undecided or 0 for d in report.databases) > 0
    links, keys = report.shown_recall
    assert (links.selected, keys.selected) == (
        report.pooled_relationships.recall,
        report.pooled_keys.recall,
    )
    for recall in (links, keys):
        assert recall.selected <= recall.shown
        assert recall.shown_interval[0] <= recall.shown <= recall.shown_interval[1]
    assert all(d.latency_ms > 0 for d in report.databases)
    # TPC-H's eight labelled tables are scored by each role method; school has no labels.
    assert set(report.pooled_roles) == set(harness.ROLE_METHODS)
    for method in harness.ROLE_METHODS:
        scores = report.databases[0].roles[method].values()
        assert sum(s.true_positives + s.false_negatives for s in scores) == 8
        assert report.pooled_roles[method] == report.databases[0].roles[method]
    assert len(report.databases[0].role_misses) <= 8
    events = [getattr(r, "event", None) for r in caplog.records]
    assert events.count("eval.fold.completed") == 2
    assert events.count("eval.completed") == 1
    assert events.count("phase.completed") == 4 * 2 + 2  # four inference phases each, one score

    out = tmp_path / "eval"
    path = harness.write_evaluation(report, out)
    assert harness.EvaluationReport.model_validate_json(path.read_text("utf-8")) == report
    assert sorted(p.name for p in out.glob("sa-model-*.json")) == [
        f"sa-model-{report.algorithm_version}-without-school.json",
        f"sa-model-{report.algorithm_version}-without-tpch.json",
        f"sa-model-{report.algorithm_version}.json",
    ]
    assert [t.database for t in report.model.trained_on] == ["tpch", "school"]
    page = (out / "evaluation.html").read_text("utf-8")
    assert "default-src 'none'" in page
    embedded = page.split('<script id="evaluation-data" type="application/json">')[1]
    assert json.loads(embedded.split("</script>")[0]) == json.loads(path.read_text("utf-8"))
    with pytest.raises(FileExistsError):
        harness.write_evaluation(report, out)  # evaluation reports are never overwritten


def test_leave_one_out_needs_two_databases(school: tuple[benchmarks.Benchmark, Path]) -> None:
    with pytest.raises(harness.EvaluationError, match="at least two"):
        harness.evaluate_prepared([school], trace_id="e" * 32)


def test_naming_baseline_matches_same_named_columns(
    school: tuple[benchmarks.Benchmark, Path],
) -> None:
    model, sha256 = load_model()
    collected = training.collect(
        school[0],
        benchmarks.PreparedDatabase.sqlite("school", school[1]),
        RunConfig(model=model, model_sha256=sha256),
    )
    predicted = harness.naming_baseline(collected)
    assert (
        relationship_id("main.course", ["teacher_id"], "main.teacher", ["teacher_id"]) in predicted
    )
    assert all(link[0] != link[1] for link in predicted)


def _link(a: str, ac: str, b: str, bc: str) -> DeclaredRelationship:
    return DeclaredRelationship(from_asset=a, from_columns=(ac,), to_asset=b, to_columns=(bc,))


@pytest.mark.parametrize(
    ("link", "error", "similarity", "expected"),
    [
        (("s.a", ("x", "y"), "s.b", ("x", "y")), "false negative", 1.0, "composite missed"),
        (("s.c", ("b_id",), "s.b", ("id",)), "false negative", 0.1, "naming mismatch"),
        (("s.c", ("b_id",), "s.b", ("id",)), "false negative", 0.9, "unclassified"),
        (("s.b", ("id",), "s.c", ("b_id",)), "false positive", 0.9, "PK-to-PK"),
        (("s.d", ("c_id",), "s.b", ("id",)), "false positive", 0.9, "transitive"),
        (("s.d", ("v",), "s.b", ("id",)), "false positive", 0.1, "coincidental overlap"),
        (("s.d", ("v",), "s.b", ("id",)), "false positive", 0.9, "unclassified"),
    ],
)
def test_failure_classes(
    link: tuple[str, tuple[str, ...], str, tuple[str, ...]],
    error: str,
    similarity: float,
    expected: str,
) -> None:
    truth = GroundTruth(
        database="s",
        keys=(TrueKey(asset="s.b", columns=("id",)), TrueKey(asset="s.c", columns=("b_id",))),
        # s.c (b_id) is its own Key and references s.b: s.d -> s.c -> s.b is a chain.
        relationships=(_link("s.c", "b_id", "s.b", "id"), _link("s.d", "c_id", "s.c", "b_id")),
    )
    benchmark = benchmarks.load_benchmark("tpch").model_copy(update={"ground_truth": truth})
    identity = relationship_id(*link)
    assert (
        harness._classify_link(identity, error, benchmark, {identity: similarity})  # type: ignore[arg-type]
        == expected
    )


def test_perfectly_calibrated_scores_have_zero_ece() -> None:
    pairs = [(0.25, i < 1) for i in range(4)] + [(0.75, i < 3) for i in range(4)]
    calibration = harness._calibration(pairs)
    assert calibration.ece == pytest.approx(0.0)
    assert calibration.brier == pytest.approx(0.1875)
    assert [b.count for b in calibration.bins if b.count] == [4, 4]
    assert calibration.brier_skill == pytest.approx(0.25)


def test_a_scorer_that_always_answers_zero_gets_no_credit() -> None:
    calibration = harness._calibration([(0.0, i < 4) for i in range(100)])

    assert calibration.ece == pytest.approx(0.04)  # inside the bar of 0.10
    assert calibration.zero_scorer_ece == pytest.approx(0.04)
    assert (calibration.middle_count, calibration.middle_ece) == (0, None)
    assert calibration.brier_skill is not None
    assert calibration.brier_skill < 0


@given(st.lists(st.tuples(st.floats(0, 1), st.booleans()), min_size=1))
def test_ece_and_brier_are_bounded_and_every_score_lands_in_a_bin(
    pairs: list[tuple[float, bool]],
) -> None:
    calibration = harness._calibration(pairs)
    assert 0 <= calibration.ece <= 1
    assert 0 <= calibration.brier <= 1
    assert sum(b.count for b in calibration.bins) == len(pairs)


@pytest.mark.benchmark
def test_chinook_and_tpch_evaluate_end_to_end() -> None:
    """Regression guard on real benchmarks, not the pass bar: two folds are too few for it."""
    report = harness.evaluate(["chinook", "tpch"], trace_id="f" * 32)
    assert report.pooled_relationships.precision >= 0.9
    # Each fold trains on one database, so a composite Key the other lacks can be missed.
    assert report.pooled_keys.recall >= 0.85
    assert report.calibration.ece <= 0.15
    by_name = {d.database: d for d in report.databases}
    assert by_name["chinook"].relationships.f1 >= 0.8
