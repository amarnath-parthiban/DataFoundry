"""RecoveryPlans (ticket 214, option A): unchecked advice read from one stored Investigation."""

import logging
import random
import uuid
from pathlib import Path
from typing import get_args

import pytest
from alembic import command
from alembic.config import Config
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from pipeline_autopsy import api
from pipeline_autopsy.anomaly_detection.detectors import FailureClass
from pipeline_autopsy.evaluation.simulator import Injection, run_pipeline
from pipeline_autopsy.ingestion.openlineage import dump_event
from pipeline_autopsy.root_cause.recovery import recovery_steps

ALEMBIC_INI = Path(__file__).parents[3] / "alembic.ini"
INGEST = "job:ingest_invoices"
CLASSES: tuple[FailureClass, ...] = get_args(FailureClass)


def _edges(*pairs: tuple[str, str]) -> list[api.LineageEdge]:
    return [api.LineageEdge(upstream, downstream) for upstream, downstream in pairs]


@st.composite
def _lineages(draw: st.DrawFn) -> tuple[list[api.LineageEdge], set[str], str]:
    """An acyclic lineage: each Job reads some earlier outputs and maybe a source, and writes one
    dataset. Names are shuffled, so that their order says nothing about the dependencies."""
    count = draw(st.integers(1, 7))
    names = draw(st.permutations([f"{index}" for index in range(count)]))
    edges, sources = [], []
    for index, name in enumerate(names):
        reads = draw(st.sets(st.integers(0, index - 1))) if index else set()
        edges += [(f"dataset:w/{names[read]}", f"job:{name}") for read in reads]
        if draw(st.booleans()):
            edges.append(("dataset:s/landing", f"job:{name}"))
            sources = ["dataset:s/landing"]
        edges.append((f"job:{name}", f"dataset:w/{name}"))
    jobs = {f"job:{name}" for name in names}
    return _edges(*edges), jobs, draw(st.sampled_from(sorted(jobs) + sources))


def _after(edges: list[api.LineageEdge], node: str) -> set[str]:
    """Every node downstream of `node`, by brute force."""
    found = {edge.downstream for edge in edges if edge.upstream == node}
    while more := {e.downstream for e in edges if e.upstream in found} - found:
        found |= more
    return found


@given(_lineages(), st.sampled_from(CLASSES), st.randoms(use_true_random=False), st.data())
def test_a_plan_names_the_suspect_and_the_jobs_after_it_in_dependency_order(
    lineage: tuple[list[api.LineageEdge], set[str], str],
    failure_class: FailureClass,
    shuffler: random.Random,
    data: st.DataObject,
) -> None:
    edges, jobs, suspect = lineage
    ran = data.draw(st.sets(st.sampled_from(sorted(jobs))))

    steps, reason = recovery_steps(suspect, failure_class, edges, ran)

    named = [step.job for step in steps]
    assert reason is None
    assert len(named) == len(set(named))
    # In the graph, and exactly the Suspect and what is downstream of it.
    assert set(named) == (_after(edges, suspect) | {suspect}) & jobs
    for index, job in enumerate(named):  # no Job before one it depends on
        assert not _after(edges, job) & set(named[:index])
    shuffled = [*edges, edges[0]]
    shuffler.shuffle(shuffled)
    assert recovery_steps(suspect, failure_class, shuffled, ran) == (steps, reason)


def test_every_failure_class_has_its_own_first_step() -> None:
    first = {c: recovery_steps("job:a", c, [], {"job:a"})[0] for c in CLASSES}

    assert all(len(steps) == 1 and steps[0].job == "job:a" for steps in first.values())
    assert len({steps[0].action for steps in first.values()}) == len(CLASSES) == 6


def test_a_source_dataset_is_recovered_at_each_job_that_reads_it() -> None:
    edges = _edges(
        ("dataset:s/x", "job:b"),
        ("job:b", "dataset:w/b"),
        ("dataset:w/b", "job:a"),
        ("dataset:s/x", "job:a"),
        ("job:a", "dataset:w/a"),
        ("dataset:w/a", "job:c"),
    )

    steps, _ = recovery_steps("dataset:s/x", "schema_change", edges, {"job:a", "job:b"})

    assert [step.job for step in steps] == ["job:b", "job:a", "job:c"]
    assert steps[0].action == steps[1].action  # both read the changed schema
    assert "Fix the mapping in this Job" in steps[0].action
    assert "it has no job run" in steps[2].action


def test_no_suspect_no_class_or_no_order_means_no_plan() -> None:
    assert recovery_steps(None, None, [], set()) == ((), "The Investigation found no anomaly.")
    steps, reason = recovery_steps("job:a", None, _edges(("job:a", "dataset:x")), {"job:a"})
    assert (steps, reason) == ((), "The top Suspect has no failure class.")
    cycle = _edges(("job:a", "dataset:x"), ("dataset:x", "job:a"))
    steps, reason = recovery_steps("job:a", "job_error", cycle, {"job:a"})
    assert steps == ()
    assert reason is not None
    assert "cycle" in reason


def _investigated(
    store: api.Store, chinook: api.Chinook, tmp_path: Path, *, seed: int = 0, offset: int = 0
) -> tuple[uuid.UUID, uuid.UUID]:
    """Seven healthy days, one on which the invoices' Job fails, then a calm one: the
    Investigations of the last two."""
    found = []
    for day in range(offset + 1, offset + 10):
        failing = Injection("job_error", INGEST, 0.25, seed=seed) if day == offset + 8 else None
        events = run_pipeline(chinook, day=day, seed=seed, injection=failing)
        path = tmp_path / f"day-{day}.jsonl"
        path.write_text("".join(dump_event(event) + "\n" for event in events), encoding="utf-8")
        run = api.ingest(store, path, trace_id="a" * 32)
        if day >= offset + 8:
            found.append(api.investigate(store, run.id, trace_id="a" * 32).id)
    return found[0], found[1]


def _plans_and_keeps_the_investigation(
    store: api.Store, failed: uuid.UUID, calm: uuid.UUID
) -> None:
    before = api.get_investigation(store, failed)
    assert api.build_report(store, failed).recovery_plan is None

    first = api.plan_recovery(store, failed, trace_id="b" * 32)
    second = api.plan_recovery(store, failed, trace_id="c" * 32)

    assert (first.node, first.failure_class, first.no_plan_reason) == (INGEST, "job_error", None)
    # The failed run holds no event of the last two: they come from the last healthy run.
    assert [step.job for step in first.steps] == [
        INGEST,
        "job:join_sales",
        "job:build_revenue_report",
    ]
    assert ["no job run" in step.action for step in first.steps] == [False, True, True]
    assert second.steps == first.steps
    assert store.recovery_plans.for_investigation(failed) == (first, second)
    assert api.build_report(store, failed).recovery_plan == second
    assert api.get_investigation(store, failed) == before  # rule 10

    none = api.plan_recovery(store, calm, trace_id="b" * 32)
    assert (none.node, none.steps) == (None, ())
    assert none.no_plan_reason == "The Investigation found no anomaly."
    with pytest.raises(LookupError, match="No Investigation"):
        api.plan_recovery(store, uuid.uuid4(), trace_id="b" * 32)


def test_a_plan_is_stored_beside_an_unchanged_investigation(
    chinook: api.Chinook, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = api.in_memory()
    failed, calm = _investigated(store, chinook, tmp_path)

    with caplog.at_level(logging.INFO):
        _plans_and_keeps_the_investigation(store, failed, calm)

    records = [r for r in caplog.records if getattr(r, "event", "") == "recovery_plan.recorded"]
    assert [record.__dict__["steps"] for record in records] == [3, 3, 0]
    assert "ingest_invoices" not in "".join(str(record.__dict__) for record in records)


def test_the_report_says_nobody_has_checked_the_plan(chinook: api.Chinook, tmp_path: Path) -> None:
    store = api.in_memory()
    failed, calm = _investigated(store, chinook, tmp_path)

    def page(investigation_id: uuid.UUID, name: str) -> tuple[str, str]:
        written = api.write_investigation_report(
            api.build_report(store, investigation_id), tmp_path / name
        )
        return written[0].read_text("utf-8"), written[1].read_text("utf-8")

    assert f"autopsy recovery-plan {failed}" in page(failed, "before")[1]
    plan = api.plan_recovery(store, failed, trace_id="b" * 32)
    api.plan_recovery(store, calm, trace_id="b" * 32)

    json_text, html = page(failed, "after")
    assert '"checked": false' in json_text
    assert api.UNCHECKED in html
    assert html.count("<li><span") == len(plan.steps) == 3
    assert "No plan. The Investigation found no anomaly." in page(calm, "calm")[1]

    hostile = plan.steps[0].model_copy(update={"job": "job:<script>x"})
    tampered = api.build_report(store, failed).model_copy(
        update={"recovery_plan": plan.model_copy(update={"steps": (hostile,)})}
    )
    _, path = api.write_investigation_report(tampered, tmp_path / "hostile")
    assert "<script" not in path.read_text("utf-8")


@pytest.mark.postgres
def test_postgres_keeps_plans_it_cannot_change(
    postgres_url: str, chinook: api.Chinook, tmp_path: Path
) -> None:
    """On days after every other test's runs, so they never join their healthy history."""
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    store = api.connect(postgres_url)
    _plans_and_keeps_the_investigation(
        store, *_investigated(store, chinook, tmp_path, seed=5, offset=300)
    )

    engine = create_engine(postgres_url)
    try:
        for statement in (
            "UPDATE recovery_plan SET node = 'changed'",
            "DELETE FROM recovery_plan",
            "TRUNCATE recovery_plan",
        ):
            with engine.begin() as connection, pytest.raises(DBAPIError, match="append-only"):
                connection.execute(text(statement))
    finally:
        engine.dispose()
