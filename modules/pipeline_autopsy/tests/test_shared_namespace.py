"""Two Workflows in one OpenLineage namespace, as two DAGs of one Airflow are: their runs, Verdicts
and Incidents never mix."""

import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from pipeline_autopsy import api
from pipeline_autopsy.evaluation.simulator import (
    NAMESPACE,
    WORKFLOW_JOB,
    Injection,
    run_pipeline,
)
from pipeline_autopsy.ingestion.openlineage import dump_event

ALEMBIC_INI = Path(__file__).parents[3] / "alembic.ini"
REPORT = "job:build_revenue_report"


def _ingest(
    store: api.Store, chinook: api.Chinook, folder: Path, job: str, day: int, seed: int, fail: bool
) -> uuid.UUID:
    injection = Injection("job_error", REPORT, 0.25, seed=seed) if fail else None
    events = run_pipeline(chinook, day=day, seed=seed, injection=injection)
    path = folder / f"{job}-{day}.jsonl"
    text = "".join(dump_event(event) + "\n" for event in events)
    path.write_text(text.replace(f'"{WORKFLOW_JOB}"', f'"{job}"'), encoding="utf-8")
    run = api.ingest(store, path, trace_id="a" * 32)
    assert (run.namespace, run.job_name) == (NAMESPACE, job)
    assert store.workflow_runs.get(run.id) == run  # the job name is read back
    return run.id


def _keeps_workflows_apart(store: api.Store, chinook: api.Chinook, folder: Path) -> None:
    orders = [
        _ingest(store, chinook, folder, "orders_daily", day, 401, day > 6) for day in range(1, 9)
    ]
    billing = [
        _ingest(store, chinook, folder, "billing_daily", day, 402, day > 5) for day in range(1, 7)
    ]

    first, second = (api.investigate(store, run, trace_id="b" * 32) for run in orders[6:])
    other = api.investigate(store, billing[5], trace_id="b" * 32)
    assert first.healthy_run_ids == second.healthy_run_ids == tuple(orders[:6])
    assert other.healthy_run_ids == tuple(billing[:5])

    judged = [
        api.record_verdict(store, found.id, REPORT, "accept", decided_by="ana")
        for found in (first, other)
    ]
    assert api.build_report(store, second.id).history == (judged[0],)

    found = [
        (i.job_name, [m.position for m in i.members])
        for i in api.incidents(store, NAMESPACE)
        if i.job_name in ("orders_daily", "billing_daily")
    ]
    assert sorted(found) == [("billing_daily", [5]), ("orders_daily", [6, 7])]


def test_two_workflows_in_one_namespace_never_mix(chinook: api.Chinook, tmp_path: Path) -> None:
    _keeps_workflows_apart(api.in_memory(), chinook, tmp_path)


def test_a_workflow_does_not_borrow_healthy_runs_from_another(
    chinook: api.Chinook, tmp_path: Path
) -> None:
    store = api.in_memory()
    for day in range(1, 7):
        _ingest(store, chinook, tmp_path, "orders_daily", day, 401, False)
    failing = _ingest(store, chinook, tmp_path, "billing_daily", 7, 402, True)
    with pytest.raises(api.InvestigationError, match="found 0"):
        api.investigate(store, failing, trace_id="b" * 32)


@pytest.mark.postgres
def test_postgres_keeps_two_workflows_apart(
    postgres_url: str, chinook: api.Chinook, tmp_path: Path
) -> None:
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    _keeps_workflows_apart(api.connect(postgres_url), chinook, tmp_path)
