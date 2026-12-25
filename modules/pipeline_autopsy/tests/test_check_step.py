"""The optional check step: its facet, and the Evidence that it gives (ticket 218)."""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pipeline_autopsy import api
from pipeline_autopsy.anomaly_detection.detectors import Observation, blind_detectors, detect
from pipeline_autopsy.evaluation.harness import evaluate
from pipeline_autopsy.evaluation.simulator import load_scenarios, run_pipeline
from pipeline_autopsy.ingestion.openlineage import (
    BROKEN_REFERENCES,
    BROKEN_REFERENCES_SCHEMA,
    RunEvent,
    broken_references,
)

CONFIG = api.InvestigationConfig()
CLAIM = "finding:orphaned_values:warehouse.sales(TrackId)->staging.tracks(TrackId)"
STANDARD = {"outputStatistics", "dataQualityMetrics"}


def _facet(**missing: int) -> dict[str, Any]:
    """A facet with one claim per keyword: the referring column, and its values without a match."""
    return {
        "_producer": "urn:test",
        "_schemaURL": BROKEN_REFERENCES_SCHEMA,
        "findings": [
            {
                "claim": CLAIM.replace("sales(TrackId)", f"sales({column})"),
                "distinctCount": 100,
                "missingCount": count,
            }
            for column, count in missing.items()
        ],
    }


def _with(run: api.WorkflowRun, facet: object, *, only: bool = False) -> api.WorkflowRun:
    """The run as if a check step had put `facet` on join_sales' output; `only` drops the rest."""
    jobs = []
    for job in run.job_runs:
        outputs = tuple(
            replace(
                dataset,
                io_facets=({} if only else dataset.io_facets)
                | ({BROKEN_REFERENCES: facet} if job.name == "join_sales" else {}),
            )
            for dataset in job.outputs
        )
        jobs.append(replace(job, outputs=outputs))
    return replace(run, job_runs=tuple(jobs))


def _claims(failing: api.WorkflowRun, healthy: list[api.WorkflowRun]) -> list[Observation]:
    found = detect(failing, healthy, CONFIG)
    return [
        observation
        for observations in found.values()
        for observation in observations
        if observation.metric.startswith("finding:")
    ]


def _without_the_facet(event: RunEvent) -> dict[str, Any]:
    dumped = event.model_dump(mode="json")
    for output in dumped["outputs"]:
        output["outputFacets"].pop(BROKEN_REFERENCES, None)
    return dumped


def test_the_step_adds_its_facet_to_each_join_and_changes_nothing_else(
    chinook: api.Chinook, checked: dict[str, list[RunEvent]]
) -> None:
    plain = run_pipeline(chinook, day=8, seed=0)

    assert [_without_the_facet(e) for e in checked["healthy"]] == [
        e.model_dump(mode="json") for e in plain
    ]
    outputs = {o.name: set(o.outputFacets) for e in checked["healthy"] for o in e.outputs}
    assert {name for name, facets in outputs.items() if BROKEN_REFERENCES in facets} == {
        "warehouse.sales",
        "reporting.revenue_by_country",
    }
    assert all(facets - {BROKEN_REFERENCES} == STANDARD for facets in outputs.values())


def test_the_facet_names_the_broken_relationship_with_counts_only(
    checked: dict[str, list[RunEvent]],
) -> None:
    def findings(events: list[RunEvent]) -> list[dict[str, Any]]:
        (sales,) = [o for e in events for o in e.outputs if o.name == "warehouse.sales"]
        facet = sales.outputFacets[BROKEN_REFERENCES]
        assert set(facet) == {"_producer", "_schemaURL", "findings"}
        return list(facet["findings"])

    assert findings(checked["healthy"]) == []
    broken = {found["claim"]: found for found in findings(checked["broken"])}
    assert CLAIM in broken
    for found in broken.values():
        assert set(found) == {"claim", "distinctCount", "missingCount"}
        assert 1 <= found["missingCount"] <= found["distinctCount"]
        assert "1000" not in found["claim"]  # a broken id is the old one plus 100000


def test_evidence_names_the_claim_and_cites_the_checked_job(
    chinook: api.Chinook, healthy: list[api.WorkflowRun], checked: dict[str, list[RunEvent]]
) -> None:
    failing = api.reconstruct(tuple(checked["broken"]))

    (observation,) = [
        o for o in _claims(failing, [_with(run, _facet()) for run in healthy]) if o.metric == CLAIM
    ]

    join = next(job for job in failing.job_runs if job.name == "join_sales")
    assert observation.detector == "broken_references"
    assert observation.subject == "dataset:duckdb://autopsy/warehouse.sales"
    assert observation.observed is not None
    assert observation.observed > 0
    assert (observation.healthy_median, observation.score) == (0, 1.0)
    assert set(observation.event_ids) <= set(join.event_ids)


def test_a_claim_counts_only_above_every_healthy_check(healthy: list[api.WorkflowRun]) -> None:
    past = [_with(run, _facet(TrackId=5 + day % 2)) for day, run in enumerate(healthy)]

    assert _claims(_with(healthy[0], _facet(TrackId=6)), past) == []
    (raised,) = _claims(_with(healthy[0], _facet(TrackId=60)), past)
    assert (raised.observed, raised.healthy_median) == (60, 5)
    # A claim no healthy check made is compared with 0, beside the one they all made.
    both = _claims(_with(healthy[0], _facet(TrackId=6, InvoiceId=20)), past)
    assert [(o.metric.count("InvoiceId"), o.healthy_median) for o in both] == [(1, 0)]


def test_without_enough_checked_healthy_runs_a_claim_is_not_compared(
    healthy: list[api.WorkflowRun],
) -> None:
    few = [_with(run, _facet()) for run in healthy[:4]] + healthy[4:]

    assert _claims(_with(healthy[0], _facet(TrackId=60)), few) == []
    assert _claims(_with(healthy[0], _facet(TrackId=60)), healthy) == []


def test_the_facet_alone_is_an_input_for_broken_references(
    healthy: list[api.WorkflowRun],
) -> None:
    past = [_with(run, _facet(), only=True) for run in healthy]
    none = [_with(run, None, only=True) for run in healthy]

    assert "broken_references" not in blind_detectors(past[0], past, CONFIG)
    assert "broken_references" in blind_detectors(past[0], past[:4], CONFIG)
    assert "broken_references" in blind_detectors(none[0], none, CONFIG)


@pytest.mark.parametrize(
    "facet",
    [
        None,
        "text",
        {},
        _facet(TrackId=0),
        _facet(TrackId=10**400),  # more than a float holds
        _facet(**{f"c{i}": 1 for i in range(1001)}),
        _facet() | {"_schemaURL": BROKEN_REFERENCES_SCHEMA.replace("1-0-0", "2-0-0")},
        _facet() | {"findings": [{"claim": "a row value", "distinctCount": 1, "missingCount": 1}]},
        {name: value for name, value in _facet().items() if name != "_schemaURL"},
    ],
)
def test_a_malformed_facet_or_another_version_is_no_input(
    facet: object, healthy: list[api.WorkflowRun]
) -> None:
    assert broken_references({BROKEN_REFERENCES: facet}) is None
    assert detect(_with(healthy[0], facet), healthy, CONFIG) == detect(healthy[0], healthy, CONFIG)


_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(),
    lambda inner: st.lists(inner) | st.dictionaries(st.text(), inner),
)


@given(findings=_JSON)
def test_any_json_in_the_facet_is_read_or_ignored(findings: object) -> None:
    facet = broken_references({BROKEN_REFERENCES: _facet() | {"findings": findings}})

    assert facet is None or all(f.missingCount >= 1 for f in facet.findings)


def test_an_evaluation_says_that_its_runs_had_the_step(
    chinook: api.Chinook, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pipeline_autopsy.evaluation import simulator

    calls: list[tuple[str, ...]] = []

    def check(connection: object, tables: tuple[str, ...], *_: object, **__: object) -> object:
        calls.append(tables)
        return _facet()

    monkeypatch.setattr(simulator, "check_references", check)
    scenarios = load_scenarios()
    manifest = scenarios.model_copy(
        update={"magnitudes": {"severe": 0.75}, "scenarios": (scenarios.get("broken-refs-sales"),)}
    )

    off = evaluate(chinook, manifest, trace_id="a" * 32, seeds=(0,))
    assert calls == []
    on = evaluate(chinook, manifest, trace_id="a" * 32, seeds=(0,), check_step=True)

    assert (off.check_step, on.check_step) == (False, True)
    assert len(calls) == 2 * (7 + 5 + 1)  # both joins, in every healthy, control and failing run
    assert calls[0][-1] == "warehouse.sales"
    says = "with a Schema Archaeologist check step in every run"
    for name, report in (("off", off), ("on", on)):
        _, page = api.write_autopsy_evaluation(report, tmp_path / name)
        assert (says in page.read_text("utf-8")) == report.check_step
