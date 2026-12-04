"""Pipeline Autopsy's public interface. Nothing outside the module imports anything else."""

from pathlib import Path
from uuid import UUID

from sqlalchemy import create_engine

from pipeline_autopsy.application.ingest import IngestError
from pipeline_autopsy.application.ingest import ingest as _ingest
from pipeline_autopsy.application.ports import Store, StoredWorkflowRun, WorkflowRunRepository
from pipeline_autopsy.evaluation.simulator import (
    Chinook,
    Scenario,
    ScenarioManifest,
    Truth,
    load_scenarios,
)
from pipeline_autopsy.evaluation.simulator import simulate as _simulate
from pipeline_autopsy.infrastructure.repositories import (
    InMemoryWorkflowRunRepository,
    PostgresWorkflowRunRepository,
)
from pipeline_autopsy.infrastructure.tables import metadata
from pipeline_autopsy.ingestion.openlineage import EventParseError, RunEvent
from pipeline_autopsy.ingestion.source import EventBatch, EventSource, JsonlEventSource
from pipeline_autopsy.reconstruction.workflow import (
    JobRun,
    LineageEdge,
    ReconstructionError,
    WorkflowRun,
    reconstruct,
)
from schema_archaeologist import api as sa


def connect(database_url: str) -> Store:
    """Pipeline Autopsy's state in the PostgreSQL app database at `database_url`."""
    engine = create_engine(database_url)
    return Store(workflow_runs=PostgresWorkflowRunRepository(engine))


def in_memory() -> Store:
    """Pipeline Autopsy's state in memory, for evaluation and tests."""
    return Store(workflow_runs=InMemoryWorkflowRunRepository())


def chinook() -> Chinook:
    """Chinook as the pipeline's source, through Schema Archaeologist's benchmarks (ticket 207)."""
    return Chinook.load(sa.prepare_benchmark(sa.load_benchmark("chinook")))


def simulate(scenario_id: str, *, magnitude: str, seed: int, out: Path) -> Truth:
    """Run the pipeline healthy, then with the Failure scenario injected, into `out`."""
    manifest = load_scenarios()
    scenario = manifest.get(scenario_id)
    return _simulate(
        chinook(),
        scenario,
        magnitude=manifest.magnitude(magnitude),
        seed=seed,
        out=out,
        manifest_version=manifest.version,
    )


def read_workflow_run(path: Path) -> tuple[EventBatch, WorkflowRun]:
    """One JSONL file's events, validated, and the WorkflowRun they make."""
    batch = JsonlEventSource(path).read()
    return batch, reconstruct(batch.events)


def ingest(store: Store, path: Path, *, trace_id: str) -> StoredWorkflowRun:
    """Store the WorkflowRun in one OpenLineage JSONL file; an invalid file stores nothing."""
    return _ingest(JsonlEventSource(path), store.workflow_runs, trace_id=trace_id)


def get_workflow_run(store: Store, run_id: UUID) -> tuple[StoredWorkflowRun, WorkflowRun]:
    """A stored WorkflowRun and its job runs and LineageEdges, rebuilt from its events."""
    stored = store.workflow_runs.get(run_id)
    if stored is None:
        raise LookupError(f"No WorkflowRun {run_id}.")
    return stored, reconstruct(store.workflow_runs.events(run_id))


__all__ = [
    "Chinook",
    "EventBatch",
    "EventParseError",
    "EventSource",
    "IngestError",
    "JobRun",
    "JsonlEventSource",
    "LineageEdge",
    "ReconstructionError",
    "RunEvent",
    "Scenario",
    "ScenarioManifest",
    "Store",
    "StoredWorkflowRun",
    "Truth",
    "WorkflowRun",
    "WorkflowRunRepository",
    "chinook",
    "connect",
    "get_workflow_run",
    "in_memory",
    "ingest",
    "load_scenarios",
    "metadata",
    "read_workflow_run",
    "reconstruct",
    "simulate",
]
