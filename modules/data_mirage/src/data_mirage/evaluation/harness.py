"""Data Mirage's evaluation suite (ticket 106, CLAUDE.md rule 6).

Each benchmark is generated from its stripped copy with its ground truth (the declared Keys and
Relationships) as the blueprint, once per seed, and every run is held to a versioned pass bar.
A missed bar is reported as missed, never tuned away. There is no sealed holdout: the bar is
not fitted to these databases.
"""

import hashlib
import logging
import statistics
import tempfile
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from data_mirage.application.generation import data_mirage_version, generate_dataset
from data_mirage.application.ports import Generator
from data_mirage.domain.dp import generate_dp
from data_mirage.domain.generation import GenerationError, IntegrityError, generate
from data_mirage.domain.model import (
    RARE_COPY_MIN_HELD_OUT_ROWS,
    Blueprint,
    GenerationConfig,
    GeneratorName,
    Key,
    Relationship,
    SourceRef,
    SyntheticDataset,
)
from data_mirage.infrastructure.catalog import blueprint_tables, source_ref
from data_mirage.infrastructure.reader import DuckDbValueReader
from data_mirage.infrastructure.repositories import InMemoryDatasetRepository
from data_mirage.infrastructure.writer import SqliteDatasetWriter
from schema_archaeologist import api as sa

logger = logging.getLogger(__name__)


FailureClass = Literal[
    "unsupported_type", "integrity_violation", "fidelity_below_bar", "privacy_warning", "error"
]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PassBar(_Frozen):
    """Ticket 106's thresholds. Change `version` with any threshold."""

    # "2" (ticket 106, amended 2026-12-01): exact copies count only past the natural rare-copy
    # bound, and the distance share only for tables with enough held-out rows. "3" (amended
    # 2026-12-05): the rare-copy rate too counts only for tables with enough held-out rows.
    version: Literal["2", "3"] = "3"
    min_median_column_fidelity: float = 0.85
    min_median_pair_fidelity: float = 0.90
    copula_beats_baseline: bool = True  # on median pair fidelity
    rare_copy_within_bound: bool = True  # no table's rare-copy rate above its Wilson bound
    min_rare_copy_held_out_rows: int = RARE_COPY_MIN_HELD_OUT_ROWS  # 0 in version "2"
    max_dcr_share: float = 0.6
    min_dcr_held_out_rows: int = 100
    latency_targets_s: dict[str, float] = Field(default_factory=lambda: {"pagila": 60.0})


# Reported beside version "3" by the first release under it, then dropped (issue #51).
PASS_BAR_V2 = PassBar(version="2", min_rare_copy_held_out_rows=0)


class SeedResult(_Frozen):
    seed: int
    seconds: float
    phase_ms: dict[str, int] = Field(default_factory=dict)  # empty when the run failed (issue 65)
    # Measurements; None when the run failed before them or nothing was measurable.
    integrity_violations: int | None = None
    median_column_fidelity: float | None = None
    median_pair_fidelity: float | None = None
    baseline_median_pair_fidelity: float | None = None
    # A parent column against a child column across each Relationship (issue 55): reported,
    # not a bar until it has been measured.
    median_cross_pair_fidelity: float | None = None
    baseline_median_cross_pair_fidelity: float | None = None
    max_exact_copy_rate: float | None = None  # reported; no longer a bar
    max_rare_copy_excess: float | None = None  # every table's rare-copy rate minus its bound
    # Over tables with at least `min_rare_copy_held_out_rows` held-out rows: above 0 misses.
    max_assessed_rare_copy_excess: float | None = None
    max_dcr_share: float | None = None  # every table's, reported
    # Over tables with at least `min_dcr_held_out_rows` held-out rows: the one the bar reads.
    max_assessed_dcr_share: float | None = None
    # The distance attack's AUC over the same tables as the judged DCR share, reported only.
    max_assessed_membership_auc: float | None = None
    privacy_warnings: int | None = None
    unsupported_columns: int | None = None
    error_class: str | None = None
    failures: tuple[FailureClass, ...] = ()
    missed: tuple[str, ...] = ()  # the bars this run missed
    compared_missed: tuple[str, ...] | None = None  # under `compared_bar`, when there is one

    @property
    def passed(self) -> bool:
        return not self.missed


class Spread(_Frozen):
    mean: float
    low: float
    high: float


class DatabaseResult(_Frozen):
    database: str
    engine: Literal["sqlite", "postgresql"]
    source_sha256: str  # identifies the benchmark copy: the versioned dataset
    tables: int
    keys: int
    relationships: int
    seeds: tuple[SeedResult, ...]
    summary: dict[str, Spread]  # per measurement, over the seeds that measured it
    passed: bool  # every seed met every bar
    compared_passed: bool | None = None  # the same under `compared_bar`


class MirageEvaluation(_Frozen):
    schema_version: Literal[1] = 1
    data_mirage_version: str
    # As on SyntheticDataset; None in records from before it was kept.
    code_commit: str | None = None
    config: GenerationConfig  # the seed field is replaced by each run's seed
    pass_bar: PassBar
    compared_bar: PassBar | None = None  # an earlier version, judged on the same runs
    trace_id: str
    started_at: datetime
    databases: tuple[DatabaseResult, ...]


class _FixedCatalog:
    """A blueprint fixed in advance: the benchmark's ground truth, not an AnalysisRun's."""

    def __init__(self, source: SourceRef, blueprint: Blueprint) -> None:
        self._loaded = (source, blueprint)

    def load(self, run_id: UUID) -> tuple[SourceRef, Blueprint]:
        return self._loaded


def generator_for(name: GeneratorName) -> Generator:
    """The built-in generator, the experimental DP one (ADR 0013), or SDV's adapter, imported
    only when asked for (ADR 0011)."""
    if name == "dp":
        return generate_dp
    if name != "sdv":
        return generate
    try:
        from data_mirage.infrastructure.sdv_generator import generate_with_sdv
    except ImportError as error:
        raise GenerationError(
            "The sdv generator needs the optional sdv extra: uv sync --extra sdv."
        ) from error
    return generate_with_sdv


def evaluate(
    names: Sequence[str],
    *,
    seeds: Sequence[int],
    trace_id: str,
    code_commit: str | None = None,
    server_url: str | None = None,
    cache: Path | None = None,
    bar: PassBar | None = None,
    generator: GeneratorName = "gaussian_copula",
    compared_bar: PassBar | None = None,
    epsilon: float | None = None,
) -> MirageEvaluation:
    """Prepare each named benchmark (downloading pinned files on first use) and evaluate it.
    PostgreSQL dumps need `server_url`, a maintenance database URL; each gets its own database
    there. The others are SQLite files. Each run is also judged against `compared_bar`, if
    given, so two bar versions can be reported side by side."""
    bar = bar or PassBar()
    generator_for(generator)  # fails here, not once per run, without the sdv extra
    config = GenerationConfig(generator=generator, epsilon=epsilon)  # and without an epsilon
    started_at = datetime.now(UTC)
    results = []
    for name in names:
        benchmark = sa.load_benchmark(name)
        truth = benchmark.ground_truth
        keys, relationships = _ground_truth(
            [(k.asset, k.columns) for k in truth.keys],
            [(r.from_asset, r.from_columns, r.to_asset, r.to_columns) for r in truth.relationships],
        )
        if benchmark.source.kind == "postgres_dump":
            if not server_url:
                raise GenerationError(f"{name} is a PostgreSQL dump: it needs a server URL.")
            prepared = sa.prepare_postgres(benchmark, server_url, cache)
            source, password = prepared.source, prepared.password
            digest = prepared.sha256
            engine: Literal["sqlite", "postgresql"] = "postgresql"
        else:
            path = sa.prepare_benchmark(benchmark, cache)
            adapters = sa.in_memory()
            source = sa.add_source(adapters, name=name, url=f"sqlite:///{path.as_posix()}")
            password = None
            engine = "sqlite"
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        results.append(
            evaluate_source(
                name,
                source,
                password,
                keys,
                relationships,
                seeds=seeds,
                trace_id=trace_id,
                bar=bar,
                source_sha256=digest,
                engine=engine,
                generator=generator,
                compared_bar=compared_bar,
                epsilon=epsilon,
            )
        )
    return MirageEvaluation(
        data_mirage_version=data_mirage_version(),
        code_commit=code_commit,
        config=config,
        pass_bar=bar,
        compared_bar=compared_bar,
        trace_id=trace_id,
        started_at=started_at,
        databases=tuple(results),
    )


def _ground_truth(
    keys: Sequence[tuple[str, tuple[str, ...]]],
    relationships: Sequence[tuple[str, tuple[str, ...], str, tuple[str, ...]]],
) -> tuple[tuple[Key, ...], tuple[Relationship, ...]]:
    # Ground truth lists each table's primary key first, as reflection reads it.
    seen: set[str] = set()
    made_keys = []
    for table, columns in keys:
        made_keys.append(Key(table=table, columns=columns, primary=table not in seen))
        seen.add(table)
    made_links = tuple(
        Relationship(child=c, child_columns=cc, parent=p, parent_columns=pc)
        for c, cc, p, pc in relationships
    )
    return tuple(made_keys), made_links


def evaluate_source(
    name: str,
    source: sa.DataSource,
    password: str | None,
    keys: Sequence[Key],
    relationships: Sequence[Relationship],
    *,
    seeds: Sequence[int],
    trace_id: str,
    bar: PassBar,
    source_sha256: str,
    engine: Literal["sqlite", "postgresql"],
    generator: GeneratorName = "gaussian_copula",
    compared_bar: PassBar | None = None,
    epsilon: float | None = None,
    with_baseline: bool = True,
) -> DatabaseResult:
    """Generate `source` once per seed with the given Keys and Relationships, and assess each
    run against the bar. Without `with_baseline`, the bar on beating it is not judged: that
    is for timing a run, never for an evaluation."""
    structure = sa.take_snapshot(sa.in_memory(), source, password).snapshot.structure
    blueprint = Blueprint(
        tables=blueprint_tables(structure), keys=tuple(keys), relationships=tuple(relationships)
    )
    catalog = _FixedCatalog(source_ref(source), blueprint)
    runs = []
    with tempfile.TemporaryDirectory(prefix="datafoundry-mirage-eval-") as work:
        for seed in seeds:
            runs.append(
                _run(
                    name,
                    catalog,
                    lambda _: password,
                    seed,
                    Path(work) / f"{name}-{seed}.sqlite",
                    trace_id,
                    bar,
                    generator,
                    compared_bar,
                    epsilon,
                    with_baseline,
                )
            )
    measured = (
        "seconds",
        "median_column_fidelity",
        "median_pair_fidelity",
        "baseline_median_pair_fidelity",
        "median_cross_pair_fidelity",
        "baseline_median_cross_pair_fidelity",
        "max_exact_copy_rate",
        "max_rare_copy_excess",
        "max_assessed_rare_copy_excess",
        "max_dcr_share",
        "max_assessed_dcr_share",
        "max_assessed_membership_auc",
    )
    summary = {
        field: Spread(mean=statistics.fmean(values), low=min(values), high=max(values))
        for field in measured
        if (values := [v for r in runs if (v := getattr(r, field)) is not None])
    }
    return DatabaseResult(
        database=name,
        engine=engine,
        source_sha256=source_sha256,
        tables=len(blueprint.tables),
        keys=len(blueprint.keys),
        relationships=len(blueprint.relationships),
        seeds=tuple(runs),
        summary=summary,
        passed=all(r.passed for r in runs),
        compared_passed=None if compared_bar is None else all(not r.compared_missed for r in runs),
    )


def _run(
    name: str,
    catalog: _FixedCatalog,
    password_of: Callable[[str | None], str | None],
    seed: int,
    data_path: Path,
    trace_id: str,
    bar: PassBar,
    generator: GeneratorName,
    compared_bar: PassBar | None,
    epsilon: float | None,
    with_baseline: bool,
) -> SeedResult:
    started = time.perf_counter()
    try:
        made = generate_dataset(
            catalog=catalog,
            reader=DuckDbValueReader(),
            generator=generator_for(generator),
            writer=SqliteDatasetWriter(),
            datasets=InMemoryDatasetRepository(),
            dataset_id=uuid4(),
            run_id=uuid4(),  # no AnalysisRun: the blueprint is the ground truth
            password_of=password_of,
            config=GenerationConfig(seed=seed, generator=generator, epsilon=epsilon),
            target=str(data_path),
            record_path=data_path.with_suffix(".json"),
            trace_id=trace_id,
            with_baseline=with_baseline,
        )
    except IntegrityError as error:
        return SeedResult(
            seed=seed,
            seconds=time.perf_counter() - started,
            error_class=type(error).__name__,
            failures=("integrity_violation",),
            missed=("integrity",),
            compared_missed=None if compared_bar is None else ("integrity",),
        )
    except Exception as error:  # reported per run, so one database cannot hide the others
        logger.warning("Evaluation run failed", extra={"error_class": type(error).__name__})
        return SeedResult(
            seed=seed,
            seconds=time.perf_counter() - started,
            error_class=type(error).__name__,
            failures=("error",),
            missed=("generation",),
            compared_missed=None if compared_bar is None else ("generation",),
        )
    seconds = time.perf_counter() - started
    assessed = assess(made.dataset, seconds, bar, name)
    compared = None if compared_bar is None else assess(made.dataset, seconds, compared_bar, name)
    return assessed.model_copy(
        update={
            "phase_ms": made.phase_ms,
            "compared_missed": None if compared is None else compared.missed,
        }
    )


def _median(values: Sequence[float]) -> float | None:
    return statistics.median(values) if values else None


def assess(dataset: SyntheticDataset, seconds: float, bar: PassBar, database: str) -> SeedResult:
    """One run's measurements, the bars it missed, and why."""
    copula, baseline = dataset.fidelity, dataset.baseline_fidelity
    column = _median([c.score for c in copula.columns])
    pair = _median([p.score for p in copula.pairs])
    baseline_pair = _median([p.score for p in baseline.pairs]) if baseline else None
    risk = dataset.privacy_risk.tables
    exact = max((t.exact_copy_rate for t in risk), default=None)
    excesses = [
        (round(t.rare_copy_rate - t.rare_copy_bound, 6), t.held_out_rows)
        for t in risk
        if t.rare_copy_rate is not None and t.rare_copy_bound is not None
    ]
    excess = max((e for e, _ in excesses), default=None)
    assessed_excess = max(
        (e for e, held in excesses if held is not None and held >= bar.min_rare_copy_held_out_rows),
        default=None,
    )
    dcr = max((t.dcr_share for t in risk if t.dcr_share is not None), default=None)
    assessed = max(
        (
            t.dcr_share
            for t in risk
            if t.dcr_share is not None
            and t.held_out_rows is not None
            and t.held_out_rows >= bar.min_dcr_held_out_rows
        ),
        default=None,
    )
    violations = sum(c.violations for c in dataset.checks)
    unsupported = sum(
        method == "not_generated" for t in dataset.tables for method in t.columns.values()
    )

    missed: list[str] = []
    failures: list[FailureClass] = []
    if violations:
        missed.append("integrity")
        failures.append("integrity_violation")
    fidelity = [
        ("median_column_fidelity", column is not None and column < bar.min_median_column_fidelity),
        ("median_pair_fidelity", pair is not None and pair < bar.min_median_pair_fidelity),
        (
            "copula_beats_baseline",
            bar.copula_beats_baseline
            and pair is not None
            and baseline_pair is not None
            and pair <= baseline_pair,
        ),
    ]
    missed += [label for label, miss in fidelity if miss]
    if any(miss for _, miss in fidelity):
        failures.append("fidelity_below_bar")
    privacy = [
        (
            "rare_copy_rate",
            bar.rare_copy_within_bound and assessed_excess is not None and assessed_excess > 0,
        ),
        ("dcr_share", assessed is not None and assessed > bar.max_dcr_share),
    ]
    missed += [label for label, miss in privacy if miss]
    if any(miss for _, miss in privacy):
        failures.append("privacy_warning")
    target = bar.latency_targets_s.get(database)
    if target is not None and seconds > target:
        missed.append("latency")
    if unsupported:
        failures.append("unsupported_type")  # a class, not a bar: those columns stay null

    return SeedResult(
        seed=dataset.config.seed,
        seconds=round(seconds, 3),
        integrity_violations=violations,
        median_column_fidelity=column,
        median_pair_fidelity=pair,
        baseline_median_pair_fidelity=baseline_pair,
        median_cross_pair_fidelity=_median([p.score for p in copula.cross_pairs]),
        baseline_median_cross_pair_fidelity=(
            _median([p.score for p in baseline.cross_pairs]) if baseline else None
        ),
        max_exact_copy_rate=exact,
        max_rare_copy_excess=excess,
        max_assessed_rare_copy_excess=assessed_excess,
        max_dcr_share=dcr,
        max_assessed_dcr_share=assessed,
        max_assessed_membership_auc=max(
            (
                t.membership_auc
                for t in risk
                if t.membership_auc is not None
                and t.held_out_rows is not None
                and t.held_out_rows >= bar.min_dcr_held_out_rows
            ),
            default=None,
        ),
        privacy_warnings=len(dataset.privacy_risk.warnings),
        unsupported_columns=unsupported,
        failures=tuple(failures),
        missed=tuple(missed),
    )


def write_mirage_evaluation(report: MirageEvaluation, directory: Path) -> Path:
    """`mirage_evaluation.json`, the whole report. It holds scores and counts only."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "mirage_evaluation.json"
    path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    return path
