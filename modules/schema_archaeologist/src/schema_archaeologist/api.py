"""Schema Archaeologist's public interface. Nothing outside the module imports anything else."""

from pathlib import Path

from sqlalchemy import Engine, create_engine

from ai import ModelReply, ModelUnavailableError
from ai.ollama import OllamaNarrator
from schema_archaeologist.application.analysis import (
    analyze,
    get_claims,
    get_roles,
    get_run,
    list_runs,
)
from schema_archaeologist.application.catalog import (
    Adapters,
    SnapshotResult,
    add_source,
    diff_snapshots,
    get_snapshot,
    get_source,
    list_snapshots,
    list_sources,
    mark_source,
    readable_source,
    take_snapshot,
)
from schema_archaeologist.application.export import export_run
from schema_archaeologist.application.graph import schema_graph
from schema_archaeologist.application.ports import DataProbe, NarrationModel, SchemaReader
from schema_archaeologist.application.report import (
    RunDiff,
    RunReport,
    build_report,
    diff_runs,
    run_document,
)
from schema_archaeologist.application.verdicts import record_verdict
from schema_archaeologist.domain.claims import (
    AssetRole,
    Claim,
    Finding,
    InferredKey,
    InferredRelationship,
    InferredRole,
)
from schema_archaeologist.domain.errors import CatalogError, ProductionSourceError
from schema_archaeologist.domain.export import Export, ExportFormat, render
from schema_archaeologist.domain.graph import SchemaGraph
from schema_archaeologist.domain.profiles import ColumnProfile
from schema_archaeologist.domain.runs import AnalysisRun, RunConfig
from schema_archaeologist.domain.sources import DataSource, SourceKind
from schema_archaeologist.domain.structure import SchemaSnapshot, SnapshotStructure
from schema_archaeologist.domain.types import TypeFamily, type_family
from schema_archaeologist.domain.verdicts import Decision, Verdict
from schema_archaeologist.evaluation.benchmarks import (
    RETIRED_HOLDOUTS,
    SEALED_HOLDOUT,
    benchmark_dir,
    benchmark_names,
    load_benchmark,
    rebuildable,
)
from schema_archaeologist.evaluation.benchmarks import prepare as prepare_benchmark
from schema_archaeologist.evaluation.dirty import prepare_dirty
from schema_archaeologist.evaluation.harness import (
    EvaluationError,
    EvaluationReport,
    HoldoutReport,
    Parity,
    engine_parity,
    evaluate,
    evaluate_holdout,
    file_parity,
    write_evaluation,
)
from schema_archaeologist.evaluation.narration import (
    DEVELOPMENT_SET,
    NarrationEvaluation,
    evaluate_narration,
    write_narration_evaluation,
)
from schema_archaeologist.evaluation.postgres import prepare_postgres
from schema_archaeologist.infrastructure.catalog_reader import SourceSchemaReader
from schema_archaeologist.infrastructure.local_state import open_state, state_copies
from schema_archaeologist.infrastructure.models import load_model
from schema_archaeologist.infrastructure.probe import DuckDbDataProbe
from schema_archaeologist.infrastructure.report import (
    write_diff,
    write_document,
    write_html_report,
    write_json_report,
)
from schema_archaeologist.infrastructure.repositories import (
    InMemoryDataSourceRepository,
    InMemoryRunRepository,
    InMemorySnapshotRepository,
    InMemoryVerdictRepository,
    SqlDataSourceRepository,
    SqlRunRepository,
    SqlSnapshotRepository,
    SqlVerdictRepository,
)
from schema_archaeologist.infrastructure.shadow import validate_on_shadow
from schema_archaeologist.infrastructure.tables import metadata


def connect(database_url: str) -> Adapters:
    """The default adapters: PostgreSQL app state at `database_url`, each source kind's reader."""
    # A failed statement's error, which the CLI logs, must not quote a Verdict's note or name.
    return _sql_adapters(create_engine(database_url, hide_parameters=True))


def connect_file(path: Path) -> Adapters:
    """The same adapters over local app state: one SQLite file, made on first use (ADR 0026)."""
    return _sql_adapters(open_state(path))


def _sql_adapters(engine: Engine) -> Adapters:
    model, model_sha256 = load_model()
    return Adapters(
        sources=SqlDataSourceRepository(engine),
        snapshots=SqlSnapshotRepository(engine),
        reader=SourceSchemaReader(),
        probe=DuckDbDataProbe(),
        runs=SqlRunRepository(engine),
        verdicts=SqlVerdictRepository(engine),
        model=model,
        model_sha256=model_sha256,
    )


def in_memory(reader: SchemaReader | None = None, probe: DataProbe | None = None) -> Adapters:
    """Adapters with in-memory app state, for evaluation and tests."""
    model, model_sha256 = load_model()
    return Adapters(
        sources=InMemoryDataSourceRepository(),
        snapshots=InMemorySnapshotRepository(),
        reader=reader or SourceSchemaReader(),
        probe=probe or DuckDbDataProbe(),
        runs=InMemoryRunRepository(),
        verdicts=InMemoryVerdictRepository(),
        model=model,
        model_sha256=model_sha256,
    )


# Chosen by ticket 018's evaluation of the pinned models; a change needs a new run.
NARRATION_MODEL = "qwen3:8b"


def narrator(model: str = NARRATION_MODEL, *, url: str | None = None) -> NarrationModel:
    """The local Ollama model, pinned by digest; `url` defaults to 127.0.0.1:11434."""
    return OllamaNarrator(model) if url is None else OllamaNarrator(model, url=url)


__all__ = [
    "DEVELOPMENT_SET",
    "NARRATION_MODEL",
    "RETIRED_HOLDOUTS",
    "SEALED_HOLDOUT",
    "Adapters",
    "AnalysisRun",
    "AssetRole",
    "CatalogError",
    "Claim",
    "ColumnProfile",
    "DataSource",
    "Decision",
    "EvaluationError",
    "EvaluationReport",
    "Export",
    "ExportFormat",
    "Finding",
    "HoldoutReport",
    "InferredKey",
    "InferredRelationship",
    "InferredRole",
    "ModelReply",
    "ModelUnavailableError",
    "NarrationEvaluation",
    "NarrationModel",
    "Parity",
    "ProductionSourceError",
    "RunConfig",
    "RunDiff",
    "RunReport",
    "SchemaGraph",
    "SchemaSnapshot",
    "SnapshotResult",
    "SnapshotStructure",
    "SourceKind",
    "TypeFamily",
    "Verdict",
    "add_source",
    "analyze",
    "benchmark_dir",
    "benchmark_names",
    "build_report",
    "connect",
    "connect_file",
    "diff_runs",
    "diff_snapshots",
    "engine_parity",
    "evaluate",
    "evaluate_holdout",
    "evaluate_narration",
    "export_run",
    "file_parity",
    "get_claims",
    "get_roles",
    "get_run",
    "get_snapshot",
    "get_source",
    "in_memory",
    "list_runs",
    "list_snapshots",
    "list_sources",
    "load_benchmark",
    "load_model",
    "mark_source",
    "metadata",
    "narrator",
    "prepare_benchmark",
    "prepare_dirty",
    "prepare_postgres",
    "readable_source",
    "rebuildable",
    "record_verdict",
    "render",
    "run_document",
    "schema_graph",
    "state_copies",
    "take_snapshot",
    "type_family",
    "validate_on_shadow",
    "write_diff",
    "write_document",
    "write_evaluation",
    "write_html_report",
    "write_json_report",
    "write_narration_evaluation",
]
