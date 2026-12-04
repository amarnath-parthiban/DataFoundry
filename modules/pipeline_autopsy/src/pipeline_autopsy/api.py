"""Pipeline Autopsy's public interface. Nothing outside the module imports anything else."""

from pathlib import Path

from pipeline_autopsy.evaluation.simulator import (
    Chinook,
    Scenario,
    ScenarioManifest,
    Truth,
    load_scenarios,
)
from pipeline_autopsy.evaluation.simulator import simulate as _simulate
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


__all__ = [
    "Chinook",
    "EventBatch",
    "EventParseError",
    "EventSource",
    "JobRun",
    "JsonlEventSource",
    "LineageEdge",
    "ReconstructionError",
    "RunEvent",
    "Scenario",
    "ScenarioManifest",
    "Truth",
    "WorkflowRun",
    "chinook",
    "load_scenarios",
    "read_workflow_run",
    "reconstruct",
    "simulate",
]
