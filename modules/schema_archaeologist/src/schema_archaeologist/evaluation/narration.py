"""The Narration evaluation (ticket 018, rule 6): analyze each named benchmark in memory with the
shipped scoring model and a narrator, exactly as `analyze --narrate` does, and score the
Narration of every selected Relationship.

The dataset is versioned by `DATASET_VERSION`: the benchmarks' pinned files, stripped of their
declarations, and the shipped scoring model of this release. Chinook and TPC-H on SQLite are the
development set the prompt is tuned on; the PostgreSQL benchmarks are scored once per prompt
version and never tuned on. Each case is expected to pass every check; validity is the share
that does. It runs locally, never in CI: it needs Ollama and a GPU.
"""

import re
import statistics
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ai import ModelUnavailableError
from report_kit.decisions import RateDecision, decide
from schema_archaeologist.application.analysis import algorithm_version, analyze
from schema_archaeologist.application.catalog import Adapters, take_snapshot
from schema_archaeologist.application.ports import NarrationModel
from schema_archaeologist.domain.claims import InferredRelationship
from schema_archaeologist.domain.narration import PROMPT_VERSION, NarrationFailure
from schema_archaeologist.evaluation.benchmarks import PreparedDatabase, load_benchmark, prepare
from schema_archaeologist.evaluation.postgres import prepare_postgres
from schema_archaeologist.infrastructure.catalog_reader import SourceSchemaReader
from schema_archaeologist.infrastructure.models import load_model
from schema_archaeologist.infrastructure.probe import DuckDbDataProbe
from schema_archaeologist.infrastructure.repositories import (
    InMemoryDataSourceRepository,
    InMemoryRunRepository,
    InMemorySnapshotRepository,
    InMemoryVerdictRepository,
)

# Change it with what a case is drawn from: the benchmarks' preparation or the shipped model.
DATASET_VERSION = "1"
DEVELOPMENT_SET = ("chinook", "tpch")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class NarrationPassBar(_Frozen):
    """Ticket 018's bar, the validity bar of ticket 208. Change `version` with any threshold."""

    version: Literal["1"] = "1"
    min_validity: float = 0.95


class NarrationCase(_Frozen):
    benchmark: str
    relationship: str  # as the report describes it
    valid: bool
    failure: NarrationFailure | None
    detail: str | None  # names the number or name at fault
    text: str | None  # only when valid: it passed every check
    names_its_columns: bool  # a valid text names every dependent column
    latency_ms: int
    prompt_tokens: int | None
    response_tokens: int | None


class NarrationEvaluation(_Frozen):
    trace_id: str
    created_at: datetime
    dataset_version: str
    engine: str
    benchmarks: tuple[str, ...]
    algorithm_version: str
    # As on RunMetadata; None in records from before it was kept.
    code_commit: str | None = None
    scoring_model_version: str
    model: str
    model_digest: str
    prompt_version: str
    temperature: float
    bar: NarrationPassBar
    cases: tuple[NarrationCase, ...]
    validity: float
    names_its_columns: float  # the share of valid cases that do; not in the bar
    median_latency_ms: float
    failures: dict[str, int]
    passed: bool
    # Each rate's interval against its bar; empty in records written before it existed.
    decisions: tuple[RateDecision, ...] = ()


def evaluate_narration(
    names: Sequence[str],
    model: NarrationModel,
    *,
    trace_id: str,
    code_commit: str | None = None,
    engine: Literal["sqlite", "postgresql"] = "sqlite",
    server_url: str | None = None,
    cache: Path | None = None,
    bar: NarrationPassBar | None = None,
    progress: Callable[[str], None] | None = None,
) -> NarrationEvaluation:
    """Raises ModelUnavailableError when the model cannot be asked at all."""
    bar = bar or NarrationPassBar()
    scoring_model, model_sha256 = load_model()
    cases: list[NarrationCase] = []
    digest, model_name = "", ""
    for name in names:
        benchmark = load_benchmark(name)
        if engine == "postgresql":
            if not server_url:
                raise ValueError("PostgreSQL benchmarks need a server URL.")
            database = prepare_postgres(benchmark, server_url, cache)
        else:
            database = PreparedDatabase.sqlite(name, prepare(benchmark, cache))
        adapters = Adapters(
            sources=InMemoryDataSourceRepository(),
            snapshots=InMemorySnapshotRepository(),
            reader=SourceSchemaReader(),
            probe=DuckDbDataProbe(),
            runs=InMemoryRunRepository(),
            verdicts=InMemoryVerdictRepository(),
            model=scoring_model,
            model_sha256=model_sha256,
        )
        take_snapshot(adapters, database.source, database.password)
        run = analyze(
            adapters, database.source, database.password, trace_id=trace_id, narrator=model
        )
        relationships = {
            c.id: c for c in adapters.runs.claims(run.id) if isinstance(c, InferredRelationship)
        }
        narration = run.metadata.narration
        if narration is None:
            if relationships:  # `analyze` went on without the model, as it must
                raise ModelUnavailableError("The model could not be asked; see the warning.")
            continue
        digest, model_name = narration.model_digest, narration.model
        for narrated in narration.claims:
            relationship = relationships[narrated.claim_id]
            cases.append(
                NarrationCase(
                    benchmark=name,
                    relationship=relationship.describe(),
                    valid=narrated.valid,
                    failure=narrated.failure,
                    detail=narrated.detail,
                    text=narrated.text,
                    names_its_columns=narrated.text is not None
                    and _names_its_columns(narrated.text, relationship),
                    latency_ms=narrated.latency_ms,
                    prompt_tokens=narrated.prompt_tokens,
                    response_tokens=narrated.response_tokens,
                )
            )
            if progress:
                progress(
                    f"{name} {relationship.describe()}: "
                    + ("valid" if narrated.valid else f"{narrated.failure} ({narrated.detail})")
                )
    valid = [case for case in cases if case.valid]
    validity = _share(case.valid for case in cases)
    return NarrationEvaluation(
        trace_id=trace_id,
        created_at=datetime.now(UTC),
        dataset_version=DATASET_VERSION,
        engine=engine,
        benchmarks=tuple(names),
        algorithm_version=algorithm_version(),
        code_commit=code_commit,
        scoring_model_version=scoring_model.version,
        model=model_name or getattr(model, "model", type(model).__name__),
        model_digest=digest,
        prompt_version=PROMPT_VERSION,
        temperature=model.temperature,
        bar=bar,
        cases=tuple(cases),
        validity=validity,
        names_its_columns=_share(case.names_its_columns for case in valid),
        median_latency_ms=statistics.median(c.latency_ms for c in cases) if cases else 0.0,
        failures=dict(Counter(case.failure for case in cases if case.failure is not None)),
        passed=bool(cases) and validity >= bar.min_validity,
        decisions=(decide("Validity", validity, len(cases), bar.min_validity),),
    )


def write_narration_evaluation(report: NarrationEvaluation, directory: Path) -> Path:
    """`narration_evaluation.json` in a new directory."""
    directory.mkdir(parents=True, exist_ok=False)
    path = directory / "narration_evaluation.json"
    path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def _names_its_columns(text: str, relationship: InferredRelationship) -> bool:
    """Every dependent column, as a whole word in any case: the text is about this claim."""
    words = {word.lower() for word in re.findall(r"\w+", text)}
    return all(column.lower() in words for column in relationship.dependent_columns)


def _share(flags: Iterable[bool]) -> float:
    values = list(flags)
    return sum(values) / len(values) if values else 0.0
