"""Pipeline Autopsy's public interface. Nothing outside the module imports anything else."""

from collections.abc import Callable
from pathlib import Path
from uuid import UUID

from sqlalchemy import create_engine

from ai import ModelReply, ModelUnavailableError
from ai.ollama import DEFAULT_MODEL, OllamaNarrator
from pipeline_autopsy.anomaly_detection.detectors import InvestigationConfig, Observation
from pipeline_autopsy.application.incidents import incidents as _incidents
from pipeline_autopsy.application.ingest import IngestError
from pipeline_autopsy.application.ingest import ingest as _ingest
from pipeline_autopsy.application.investigate import investigate as _investigate
from pipeline_autopsy.application.narrate import NarrationError
from pipeline_autopsy.application.narrate import narrate as _narrate
from pipeline_autopsy.application.plan_recovery import plan_recovery as _plan_recovery
from pipeline_autopsy.application.ports import (
    Decision,
    Investigation,
    ModelInvocation,
    Narration,
    NarrationModel,
    RecoveryPlan,
    Store,
    StoredWorkflowRun,
    SuspectVerdict,
    WorkflowRunRepository,
)
from pipeline_autopsy.application.report import InvestigationReport, ReportNode
from pipeline_autopsy.application.report import build_report as _build_report
from pipeline_autopsy.application.verdict import record_verdict as _record_verdict
from pipeline_autopsy.evaluation.harness import (
    AutopsyEvaluation,
    PassBar,
    write_autopsy_evaluation,
)
from pipeline_autopsy.evaluation.harness import evaluate as _evaluate
from pipeline_autopsy.evaluation.narration import (
    NarrationEvaluation,
    NarrationPassBar,
    write_narration_evaluation,
)
from pipeline_autopsy.evaluation.narration import evaluate_narration as _evaluate_narration
from pipeline_autopsy.evaluation.simulator import (
    Chinook,
    Scenario,
    ScenarioManifest,
    Truth,
    load_scenarios,
)
from pipeline_autopsy.evaluation.simulator import simulate as _simulate
from pipeline_autopsy.infrastructure.report import write_investigation_report
from pipeline_autopsy.infrastructure.repositories import (
    InMemoryInvestigationRepository,
    InMemoryNarrationRepository,
    InMemoryRecoveryPlanRepository,
    InMemorySuspectVerdictRepository,
    InMemoryWorkflowRunRepository,
    PostgresInvestigationRepository,
    PostgresNarrationRepository,
    PostgresRecoveryPlanRepository,
    PostgresSuspectVerdictRepository,
    PostgresWorkflowRunRepository,
)
from pipeline_autopsy.infrastructure.tables import metadata
from pipeline_autopsy.ingestion.openlineage import EventParseError, RunEvent
from pipeline_autopsy.ingestion.source import (
    EventBatch,
    EventSource,
    JsonlEventSource,
    split_by_workflow_run,
)
from pipeline_autopsy.reconstruction.workflow import (
    JobRun,
    LineageEdge,
    ReconstructionError,
    WorkflowRun,
    reconstruct,
)
from pipeline_autopsy.root_cause.incidents import WINDOW_RUNS, Incident, IncidentMember
from pipeline_autopsy.root_cause.narration import NarrationStatement
from pipeline_autopsy.root_cause.ranking import Evidence, InvestigationError, Suspect
from pipeline_autopsy.root_cause.recovery import UNCHECKED, RecoveryStep
from schema_archaeologist import api as sa


def connect(database_url: str) -> Store:
    """Pipeline Autopsy's state in the PostgreSQL app database at `database_url`."""
    # A failed statement's error, which the CLI logs, must not quote a Verdict's note or name.
    engine = create_engine(database_url, hide_parameters=True)
    return Store(
        workflow_runs=PostgresWorkflowRunRepository(engine),
        investigations=PostgresInvestigationRepository(engine),
        narrations=PostgresNarrationRepository(engine),
        suspect_verdicts=PostgresSuspectVerdictRepository(engine),
        recovery_plans=PostgresRecoveryPlanRepository(engine),
    )


def in_memory() -> Store:
    """Pipeline Autopsy's state in memory, for evaluation and tests."""
    return Store(
        workflow_runs=InMemoryWorkflowRunRepository(),
        investigations=InMemoryInvestigationRepository(),
        narrations=InMemoryNarrationRepository(),
        suspect_verdicts=InMemorySuspectVerdictRepository(),
        recovery_plans=InMemoryRecoveryPlanRepository(),
    )


def chinook(source: Path | None = None) -> Chinook:
    """Chinook as the pipeline's source, through Schema Archaeologist's benchmarks (ticket 207),
    or `source`: a SQLite file with Chinook's tables, such as a Data Mirage copy read as a
    file (ticket 219)."""
    if source is not None:
        return Chinook.load(source, name=f"file {source.name}")  # never reads as "chinook"
    return Chinook.load(sa.prepare_benchmark(sa.load_benchmark("chinook")))


def simulate(
    scenario_id: str,
    *,
    magnitude: str,
    seed: int,
    out: Path,
    source: Path | None = None,
    check_step: bool = False,
    workflow: str = "chinook_daily",
) -> Truth:
    """Run the pipeline healthy, then with the Failure scenario injected, into `out`. With
    `check_step`, Schema Archaeologist analyses each join's tables (ticket 218)."""
    manifest = load_scenarios(workflow)
    scenario = manifest.get(scenario_id)
    return _simulate(
        chinook(source),
        scenario,
        magnitude=manifest.magnitude(magnitude),
        seed=seed,
        out=out,
        manifest_version=manifest.version,
        check_step=check_step,
        workflow=workflow,
    )


def evaluate(
    *,
    trace_id: str,
    code_commit: str | None = None,
    holdout: bool = False,
    source: Path | None = None,
    check_step: bool = False,
    workflow: str = "chinook_daily",
    progress: Callable[[str], None] | None = None,
) -> AutopsyEvaluation:
    """Ticket 206's evaluation on the simulated Chinook pipeline: every Failure scenario at
    each magnitude and seed, healthy controls and baselines, against the pass bar. `holdout`
    scores the sealed seeds and magnitudes instead, once per release. `source` runs it on a
    SQLite file with Chinook's tables instead of the benchmark (ticket 219), and `check_step`
    gives every run a Schema Archaeologist check step (ticket 218). `workflow` picks the
    simulated pipeline; each has its own scenarios and results."""
    return _evaluate(
        chinook(source),
        load_scenarios(workflow),
        trace_id=trace_id,
        code_commit=code_commit,
        holdout=holdout,
        check_step=check_step,
        progress=progress,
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


def investigate(
    store: Store,
    run_id: UUID,
    *,
    trace_id: str,
    code_commit: str | None = None,
    config: InvestigationConfig | None = None,
) -> Investigation:
    """Rank a stored WorkflowRun's nodes against the Workflow's last 30 earlier COMPLETE
    runs, without those that have an accepted Suspect, and store the Investigation. Raises
    InvestigationError with fewer than 5 healthy runs."""
    return _investigate(
        run_id,
        store.workflow_runs,
        store.investigations,
        store.suspect_verdicts,
        trace_id=trace_id,
        code_commit=code_commit,
        config=config,
    )


def incidents(
    store: Store, namespace: str, *, window_runs: int = WINDOW_RUNS
) -> tuple[Incident, ...]:
    """The Workflow's investigated failures grouped into Incidents: same top Suspect node and
    failure class, each within `window_runs` consecutive runs of the one before (ticket 215).
    Computed on demand; nothing is stored."""
    return _incidents(namespace, store.workflow_runs, store.investigations, window_runs=window_runs)


def build_report(store: Store, investigation_id: UUID) -> InvestigationReport:
    """A stored Investigation with its WorkflowRun's lineage, for `investigation.json` and the
    offline page (`write_investigation_report`)."""
    return _build_report(
        investigation_id,
        store.workflow_runs,
        store.investigations,
        store.suspect_verdicts,
        store.recovery_plans,
    )


def plan_recovery(store: Store, investigation_id: UUID, *, trace_id: str) -> RecoveryPlan:
    """Store a RecoveryPlan for the Investigation's top Suspect: which Jobs to fix and rerun, in
    dependency order, from fixed rules (ticket 214). It is advice that nobody has checked
    (`UNCHECKED`), and nothing carries it out. With no Suspect it has no steps and says why."""
    return _plan_recovery(
        investigation_id,
        store.workflow_runs,
        store.investigations,
        store.recovery_plans,
        trace_id=trace_id,
    )


def record_verdict(
    store: Store,
    investigation_id: UUID,
    node: str,
    decision: Decision,
    *,
    decided_by: str,
    note: str | None = None,
) -> SuspectVerdict:
    """A person's Verdict on the Investigation's Suspect at `node` (ticket 217). The
    Investigation and its ranking never change, and `eval` never counts a Verdict; a later
    Investigation of the same node and class shows it as history only."""
    return _record_verdict(
        investigation_id,
        node,
        decision,
        store.workflow_runs,
        store.investigations,
        store.suspect_verdicts,
        decided_by=decided_by,
        note=note,
    )


def narrator(model: str = DEFAULT_MODEL, *, url: str | None = None) -> NarrationModel:
    """The local Ollama model, pinned by digest; `url` defaults to 127.0.0.1:11434."""
    return OllamaNarrator(model) if url is None else OllamaNarrator(model, url=url)


def narrate(
    store: Store, investigation_id: UUID, model: NarrationModel, *, trace_id: str
) -> Narration:
    """Ask `model` to explain the Investigation's top 3 Suspects, check its answer, and store
    the ModelInvocation and the Narration, valid or not. The ranking never changes. Raises
    NarrationError when no Suspect counts, and ModelUnavailableError, storing nothing, when the
    model cannot be asked (rule 11)."""
    return _narrate(
        investigation_id, store.investigations, store.narrations, model, trace_id=trace_id
    )


def evaluate_narration(
    model: NarrationModel,
    *,
    trace_id: str,
    code_commit: str | None = None,
    holdout: bool = False,
    scenarios: list[str] | None = None,
    progress: Callable[[str], None] | None = None,
) -> NarrationEvaluation:
    """Ticket 208's evaluation: narrate the 126 benchmark cases with `model` and score validity
    and agreement against the pass bar; with `holdout`, ticket 213's 126 held-out cases.
    Local only: it needs Ollama."""
    return _evaluate_narration(
        chinook(),
        load_scenarios(),
        model,
        trace_id=trace_id,
        code_commit=code_commit,
        holdout=holdout,
        scenarios=scenarios,
        progress=progress,
    )


def list_investigations(store: Store) -> tuple[Investigation, ...]:
    """Every stored Investigation, newest first (issue #210)."""
    return store.investigations.list()


def get_investigation(store: Store, investigation_id: UUID) -> Investigation:
    found = store.investigations.get(investigation_id)
    if found is None:
        raise LookupError(f"No Investigation {investigation_id}.")
    return found


__all__ = [
    "UNCHECKED",
    "WINDOW_RUNS",
    "AutopsyEvaluation",
    "Chinook",
    "Decision",
    "EventBatch",
    "EventParseError",
    "EventSource",
    "Evidence",
    "Incident",
    "IncidentMember",
    "IngestError",
    "Investigation",
    "InvestigationConfig",
    "InvestigationError",
    "InvestigationReport",
    "JobRun",
    "JsonlEventSource",
    "LineageEdge",
    "ModelInvocation",
    "ModelReply",
    "ModelUnavailableError",
    "Narration",
    "NarrationError",
    "NarrationEvaluation",
    "NarrationModel",
    "NarrationPassBar",
    "NarrationStatement",
    "Observation",
    "PassBar",
    "ReconstructionError",
    "RecoveryPlan",
    "RecoveryStep",
    "ReportNode",
    "RunEvent",
    "Scenario",
    "ScenarioManifest",
    "Store",
    "StoredWorkflowRun",
    "Suspect",
    "SuspectVerdict",
    "Truth",
    "WorkflowRun",
    "WorkflowRunRepository",
    "build_report",
    "chinook",
    "connect",
    "evaluate",
    "evaluate_narration",
    "get_investigation",
    "get_workflow_run",
    "in_memory",
    "incidents",
    "ingest",
    "investigate",
    "list_investigations",
    "load_scenarios",
    "metadata",
    "narrate",
    "narrator",
    "plan_recovery",
    "read_workflow_run",
    "reconstruct",
    "record_verdict",
    "simulate",
    "split_by_workflow_run",
    "write_autopsy_evaluation",
    "write_investigation_report",
    "write_narration_evaluation",
]
