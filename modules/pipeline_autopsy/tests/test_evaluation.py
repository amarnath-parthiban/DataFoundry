"""The evaluation suite and its pass bar (ticket 206)."""

from pathlib import Path

import pytest

from pipeline_autopsy import api
from pipeline_autopsy.evaluation.harness import (
    BASELINES,
    CaseResult,
    ControlResult,
    _miss,
    evaluate,
)
from pipeline_autopsy.evaluation.simulator import Injection, load_scenarios, run_pipeline
from pipeline_autopsy.root_cause.ranking import rank

MANIFEST = load_scenarios()


def _case(position: int | None, *, nodes: int = 10, right_class: bool = True) -> CaseResult:
    return CaseResult(
        scenario="row-drop-sales",
        failure_class="row_count_drop",
        node="job:join_sales",
        magnitude_name="severe",
        magnitude=0.75,
        seed=0,
        position=position,
        top_node="job:join_sales" if position == 1 else None,
        top_class="row_count_drop" if right_class else "null_shift",
        nodes=nodes,
        evidence_covered=position == 1,
        miss=None if position == 1 else "symptom",
        latency_ms=2.0,
        baseline_positions=dict.fromkeys(BASELINES, 2),
    )


def test_metrics_and_the_pass_bar_from_results() -> None:
    cases = [_case(1), _case(1, right_class=False), _case(3), _case(None)]
    controls = [ControlResult(seed=0, day=8, flagged=0, top_node=None)] * 9 + [
        ControlResult(seed=0, day=9, flagged=2, top_node="job:join_sales")
    ]

    report = api.AutopsyEvaluation.from_results(
        cases,
        controls,
        trace_id="a" * 32,
        holdout=False,
        manifest=MANIFEST,
        magnitudes={"severe": 0.75},
        seeds=(0,),
        config=api.InvestigationConfig(),
        bar=api.PassBar(),
    )

    m = report.metrics
    assert (m.ac1, m.ac3) == (0.5, 0.75)
    assert m.avg3 == pytest.approx((0.5 + 0.5 + 0.75) / 3)
    assert (m.chance3, m.lift3) == (0.3, 2.5)
    assert (m.class_accuracy, m.false_positive_rate, m.evidence_coverage) == (0.5, 0.1, 0.5)
    assert m.median_latency_s == 0.002
    assert report.baselines["random"].ac1 == 0.0
    assert report.misses == {"symptom": 2}
    assert report.missed == ("AC@1 0.50 < 0.7", "AC@3 0.75 < 0.9")
    assert not report.passed
    # Four cases of one scenario are one independent case, which decides nothing.
    assert [(d.name, d.cases, d.units, d.decision) for d in report.decisions] == [
        ("AC@1", 4, 1, "undecided"),
        ("AC@3", 4, 1, "undecided"),
        ("False-positive rate", 10, 10, "undecided"),
    ]


def test_each_miss_class(chinook: api.Chinook, healthy: list[api.WorkflowRun]) -> None:
    injection = Injection("row_count_drop", "job:ingest_invoices", 0.75, seed=0)
    failing = api.reconstruct(tuple(run_pipeline(chinook, day=8, seed=0, injection=injection)))
    by_node = {
        suspect.node: suspect for suspect in rank(failing, healthy, api.InvestigationConfig())
    }

    def miss(truth: str, top: str | None) -> str | None:
        events = {e for job in failing.job_runs if job.node == truth for e in job.event_ids}
        return _miss(failing, truth, by_node[top] if top else None, events)

    assert miss("job:ingest_invoices", "job:ingest_invoices") is None
    assert miss("job:ingest_invoices", "job:join_sales") == "symptom"
    assert miss("job:join_sales", "job:ingest_invoices") == "wrong_upstream"
    assert miss("job:ingest_invoices", "job:ingest_tracks") == "sibling"
    assert miss("job:ingest_invoices", None) == "not_detected"
    assert miss("job:never_ran", "job:ingest_invoices") == "evidence_missing"


def test_an_evaluation_is_written_as_json_and_an_offline_page(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    manifest = MANIFEST.model_copy(
        update={
            "magnitudes": {"severe": 0.75},
            "scenarios": (MANIFEST.get("row-drop-sales"), MANIFEST.get("late-input-invoices")),
        }
    )

    report = evaluate(chinook, manifest, trace_id="a" * 32, code_commit="f" * 40, seeds=(0,))

    assert report.code_commit == "f" * 40
    assert (len(report.cases), len(report.controls)) == (2, 5)
    assert report.metrics.ac1 == 1.0
    assert report.metrics.false_positive_rate == 0.0
    assert report.seeds == (0,)
    assert report.source == "chinook"
    json_path, html_path = api.write_autopsy_evaluation(report, tmp_path / "out")
    assert api.AutopsyEvaluation.model_validate_json(json_path.read_text("utf-8")) == report
    html = html_path.read_text("utf-8")
    assert "default-src 'none'" in html
    assert "<script" not in html
    assert "late-input-invoices" in html
    assert "on simulated runs</h1>" in html
    assert html.index("What it cannot diagnose</h2>") < html.index(">Metrics</h2>")
    assert "AC@1 1.00, 95% interval" in html
    with pytest.raises(FileExistsError):
        api.write_autopsy_evaluation(report, tmp_path / "out")


def test_the_holdout_uses_unseen_seeds_and_magnitudes() -> None:
    from pipeline_autopsy.evaluation import harness

    assert not set(harness.HOLDOUT_SEEDS) & set(harness.SEEDS)
    assert not set(harness.HOLDOUT_MAGNITUDES.values()) & set(MANIFEST.magnitudes.values())


def test_an_evaluation_names_a_source_file(chinook: api.Chinook, tmp_path: Path) -> None:
    """Ticket 219: an evaluation on a Data Mirage copy says so in its record and page."""
    manifest = MANIFEST.model_copy(
        update={"magnitudes": {"severe": 0.75}, "scenarios": (MANIFEST.get("row-drop-sales"),)}
    )
    copy = api.Chinook(chinook.tables, "copy.db")

    report = evaluate(copy, manifest, trace_id="a" * 32, seeds=(0,))

    assert report.source == "copy.db"
    _, html_path = api.write_autopsy_evaluation(report, tmp_path / "out")
    assert "Source copy.db." in html_path.read_text("utf-8")
