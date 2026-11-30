"""The `eval` harness: leave-one-database-out training and scoring on the benchmarks (ticket 008).

Inference runs once per stripped benchmark; it does not depend on the scoring model. Each
database is then scored by a fold model fit on every other database, so no database is
scored by a model trained on it. Metrics are exact-match, after joint selection, per database
and pooled. Calibration is over every scored Relationship candidate in the held-out folds.
"""

import hashlib
import logging
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict

from schema_archaeologist.application import events
from schema_archaeologist.application.analysis import Phases, algorithm_version, score_inference
from schema_archaeologist.domain import candidates
from schema_archaeologist.domain.names import tokens
from schema_archaeologist.domain.profiles import Containment, InclusionCandidate
from schema_archaeologist.domain.runs import RunConfig
from schema_archaeologist.domain.scoring import ScoredRelationship, ScoringModel
from schema_archaeologist.domain.selection import select
from schema_archaeologist.evaluation import training
from schema_archaeologist.evaluation.benchmarks import (
    Benchmark,
    PreparedDatabase,
    load_benchmark,
    prepare,
)
from schema_archaeologist.evaluation.metrics import (
    KeyId,
    RelationshipId,
    Score,
    key_id,
    relationship_id,
    score_keys,
    score_relationships,
)
from schema_archaeologist.evaluation.postgres import prepare_postgres, prepare_sqlite_copy
from schema_archaeologist.infrastructure.models import load_model

logger = logging.getLogger(__name__)

FailureClass = Literal[
    "coincidental overlap",
    "naming mismatch",
    "PK-to-PK",
    "transitive",
    "composite missed",
    "dirty data",
    "unclassified",
]
BASELINES = ("naming convention", "containment only")
# Below this name similarity, a candidate's names gave it no support.
_WEAK_NAME = 0.5
_TOO_FEW = "Leave-one-database-out needs at least two benchmarks."


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Miss(_Frozen):
    claim: Literal["key", "relationship"]
    error: Literal["false positive", "false negative"]
    subject: str
    failure_class: FailureClass


class DatabaseResult(_Frozen):
    database: str
    engine: str = "sqlite"
    stripped_sha256: str
    ground_truth_sha256: str
    latency_ms: int
    keys: Score
    relationships: Score
    baselines: dict[str, Score]
    misses: tuple[Miss, ...]
    fold_model_version: str


class ReliabilityBin(_Frozen):
    lower: float
    upper: float
    count: int
    mean_confidence: float
    positive_rate: float


class Calibration(_Frozen):
    count: int
    ece: float
    brier: float
    bins: tuple[ReliabilityBin, ...]


class Check(_Frozen):
    name: str
    threshold: float
    actual: float
    passed: bool


class EvaluationReport(_Frozen):
    schema_version: Literal[1] = 1
    id: UUID
    trace_id: str
    started_at: datetime
    algorithm_version: str
    config: RunConfig  # the shipped model's config; each fold swaps in its own model
    databases: tuple[DatabaseResult, ...]
    pooled_keys: Score
    pooled_relationships: Score
    pooled_baselines: dict[str, Score]
    calibration: Calibration
    pass_bar: tuple[Check, ...]
    passed: bool
    fold_models: dict[str, ScoringModel]


class EvaluationError(Exception):
    """The benchmarks given cannot be evaluated, for example fewer than two of them."""


def _describe_key(key: KeyId) -> str:
    return f"{key[0]} ({', '.join(sorted(key[1]))})"


def _describe_link(link: RelationshipId) -> str:
    pairs = sorted(link[2])
    left = ", ".join(d for d, _ in pairs)
    right = ", ".join(r for _, r in pairs)
    return f"{link[0]} ({left}) -> {link[1]} ({right})"


def _link_id(scored: ScoredRelationship) -> RelationshipId:
    c = scored.containment.candidate
    return relationship_id(
        c.dependent_asset, c.dependent_columns, c.referenced_asset, c.referenced_columns
    )


def naming_baseline(collected: training.Collected) -> set[RelationshipId]:
    """SchemaSpy-style: a single column whose name matches a Key column's name, or the Key's
    table name followed by it, with a compatible type."""
    predicted = set()
    for c in candidates.relationship_candidates(collected.structure, collected.inference.keys):
        if len(c.dependent_columns) != 1 or c.dependent_asset == c.referenced_asset:
            continue
        dependent = tokens(c.dependent_columns[0])
        referenced = tokens(c.referenced_columns[0])
        table = tokens(c.referenced_asset.partition(".")[2])
        if dependent in (referenced, table + referenced):
            predicted.add(relationship_id(*_parts(c)))
    return predicted


def _parts(c: InclusionCandidate) -> tuple[str, tuple[str, ...], str, tuple[str, ...]]:
    return c.dependent_asset, c.dependent_columns, c.referenced_asset, c.referenced_columns


def _classify_link(
    link: RelationshipId,
    error: Literal["false positive", "false negative"],
    benchmark: Benchmark,
    name_similarity: dict[RelationshipId, float],
) -> FailureClass:
    truth = benchmark.ground_truth
    if error == "false negative":
        if len(link[2]) > 1:
            return "composite missed"
        if link in name_similarity and name_similarity[link] < _WEAK_NAME:
            return "naming mismatch"
        return "unclassified"
    dependent = {d for d, _ in link[2]}
    if key_id(link[0], dependent) in {key_id(k.asset, k.columns) for k in truth.keys}:
        return "PK-to-PK"
    edges = {
        (r.from_asset, frozenset(r.from_columns), r.to_asset, frozenset(r.to_columns))
        for r in truth.relationships
    }
    referenced = {r for _, r in link[2]}
    for start, cols, middle, middle_cols in edges:
        if (start, cols) == (link[0], frozenset(dependent)) and any(
            e[0] == middle
            and e[1] == middle_cols
            and (e[2], e[3]) == (link[1], frozenset(referenced))
            for e in edges
        ):
            return "transitive"
    if name_similarity.get(link, 0.0) < _WEAK_NAME:
        return "coincidental overlap"
    return "unclassified"


def _calibration(pairs: Sequence[tuple[float, bool]], bins: int = 10) -> Calibration:
    rows = []
    ece = 0.0
    for i in range(bins):
        lower, upper = i / bins, (i + 1) / bins
        inside = [(p, y) for p, y in pairs if lower <= p < upper or (i == bins - 1 and p == upper)]
        if inside:
            mean = sum(p for p, _ in inside) / len(inside)
            rate = sum(y for _, y in inside) / len(inside)
            ece += len(inside) / len(pairs) * abs(mean - rate)
        else:
            mean = rate = 0.0
        rows.append(
            ReliabilityBin(
                lower=lower,
                upper=upper,
                count=len(inside),
                mean_confidence=mean,
                positive_rate=rate,
            )
        )
    brier = sum((p - y) ** 2 for p, y in pairs) / len(pairs) if pairs else 0.0
    return Calibration(count=len(pairs), ece=ece, brier=brier, bins=tuple(rows))


def _pass_bar(
    keys: Score,
    links: Score,
    baselines: dict[str, Score],
    calibration: Calibration,
    databases: Sequence[DatabaseResult],
) -> tuple[Check, ...]:
    def check(name: str, threshold: float, actual: float, at_most: bool = False) -> Check:
        passed = actual <= threshold if at_most else actual >= threshold
        return Check(name=name, threshold=threshold, actual=actual, passed=passed)

    worst = min((d.relationships.f1 for d in databases), default=0.0)
    return (
        check("Relationship recall", 0.85, links.recall),
        check("Relationship precision", 0.80, links.precision),
        check("Key recall", 0.85, keys.recall),
        check("ECE", 0.10, calibration.ece, at_most=True),
        *(
            Check(
                name=f"Relationship F1 beats {name} baseline",
                threshold=score.f1,
                actual=links.f1,
                passed=links.f1 > score.f1,
            )
            for name, score in baselines.items()
        ),
        check("Lowest per-database Relationship F1", 0.60, worst),
    )


def _model_sha256(model: ScoringModel) -> str:
    return hashlib.sha256(model.model_dump_json().encode()).hexdigest()


def evaluate_prepared(
    prepared: Sequence[tuple[Benchmark, Path | PreparedDatabase]], *, trace_id: str
) -> EvaluationReport:
    """Leave-one-database-out over already stripped benchmarks (a Path is a SQLite file)."""
    if len(prepared) < 2:
        raise EvaluationError(_TOO_FEW)
    started_at = datetime.now(UTC)
    shipped, shipped_sha = load_model()
    config = RunConfig(model=shipped, model_sha256=shipped_sha)
    log = logging.LoggerAdapter(logger, {}, merge_extra=True)

    databases = [
        d if isinstance(d, PreparedDatabase) else PreparedDatabase.sqlite(b.name, d)
        for b, d in prepared
    ]
    collected, inference_ms = [], []
    for (benchmark, _), database in zip(prepared, databases, strict=True):
        started = time.perf_counter()
        collected.append(training.collect(benchmark, database, config))
        inference_ms.append((time.perf_counter() - started) * 1000)

    results, pairs, folds = [], [], {}
    for index, ((benchmark, _), held_out) in enumerate(zip(prepared, collected, strict=True)):
        version = f"{algorithm_version()}-without-{benchmark.name}"
        model = training.fit([c for c in collected if c is not held_out], version)
        folds[benchmark.name] = model
        started = time.perf_counter()
        scored = score_inference(held_out.inference, held_out.structure, model, Phases(log))
        selection = select(
            scored.keys,
            scored.relationships,
            held_out.structure,
            min_key_confidence=config.min_key_confidence,
            min_relationship_confidence=config.min_relationship_confidence,
        )
        latency = inference_ms[index] + (time.perf_counter() - started) * 1000

        truth, neutral = benchmark.ground_truth, benchmark.undeclared_but_valid
        key_score, key_fp, key_fn = score_keys(
            [key_id(k.asset, k.columns) for k in selection.keys], truth.keys
        )
        link_score, link_fp, link_fn = score_relationships(
            [
                relationship_id(
                    r.dependent_asset, r.dependent_columns, r.referenced_asset, r.referenced_columns
                )
                for r in selection.relationships
            ],
            truth,
            neutral,
        )
        true_links = {
            relationship_id(r.from_asset, r.from_columns, r.to_asset, r.to_columns)
            for r in truth.relationships
        }
        neutral_links = {
            relationship_id(n.from_asset, n.from_columns, n.to_asset, n.to_columns)
            for n in (entry.relationship for entry in neutral.relationships)
        } - true_links
        similarity = {
            _link_id(s): s.score.features["name_similarity"] for s in scored.relationships
        }
        pairs += [
            (s.score.confidence, _link_id(s) in true_links)
            for s in scored.relationships
            if _link_id(s) not in neutral_links
        ]
        misses = [
            Miss(
                claim="key",
                error="false positive",
                subject=_describe_key(k),
                failure_class="unclassified",
            )
            for k in sorted(key_fp, key=_describe_key)
        ] + [
            Miss(
                claim="key",
                error="false negative",
                subject=_describe_key(k),
                failure_class="composite missed" if len(k[1]) > 1 else "unclassified",
            )
            for k in sorted(key_fn, key=_describe_key)
        ]
        errors: tuple[tuple[Literal["false positive", "false negative"], set[RelationshipId]], ...]
        errors = (("false positive", link_fp), ("false negative", link_fn))
        for error, links in errors:
            misses += [
                Miss(
                    claim="relationship",
                    error=error,
                    subject=_describe_link(link),
                    failure_class=_classify_link(link, error, benchmark, similarity),
                )
                for link in sorted(links, key=_describe_link)
            ]
        baselines = {
            "naming convention": score_relationships(naming_baseline(held_out), truth, neutral)[0],
            "containment only": score_relationships(
                [_link_id_of(c) for c in held_out.inference.containments], truth, neutral
            )[0],
        }
        result = DatabaseResult(
            database=benchmark.name,
            engine=databases[index].engine,
            stripped_sha256=held_out.sha256,
            ground_truth_sha256=hashlib.sha256(truth.model_dump_json().encode()).hexdigest(),
            latency_ms=round(latency),
            keys=key_score,
            relationships=link_score,
            baselines=baselines,
            misses=tuple(misses),
            fold_model_version=version,
        )
        results.append(result)
        log.info(
            "Fold %s: Relationship F1 %.2f, Key recall %.2f",
            benchmark.name,
            link_score.f1,
            key_score.recall,
            extra={
                "event": events.EVAL_FOLD_COMPLETED,
                "database": benchmark.name,
                "relationship_f1": link_score.f1,
                "key_recall": key_score.recall,
                "latency_ms": result.latency_ms,
            },
        )

    pooled_keys = sum((r.keys for r in results[1:]), results[0].keys)
    pooled_links = sum((r.relationships for r in results[1:]), results[0].relationships)
    pooled_baselines = {
        name: sum((r.baselines[name] for r in results[1:]), results[0].baselines[name])
        for name in BASELINES
    }
    calibration = _calibration(pairs)
    checks = _pass_bar(pooled_keys, pooled_links, pooled_baselines, calibration, results)
    report = EvaluationReport(
        id=uuid4(),
        trace_id=trace_id,
        started_at=started_at,
        algorithm_version=algorithm_version(),
        config=config,
        databases=tuple(results),
        pooled_keys=pooled_keys,
        pooled_relationships=pooled_links,
        pooled_baselines=pooled_baselines,
        calibration=calibration,
        pass_bar=checks,
        passed=all(c.passed for c in checks),
        fold_models=folds,
    )
    log.info(
        "Evaluation %s: pass bar %s",
        report.id,
        "met" if report.passed else "missed",
        extra={
            "event": events.EVAL_COMPLETED,
            "report_id": str(report.id),
            "passed": report.passed,
        },
    )
    return report


def _link_id_of(containment: Containment) -> RelationshipId:
    return relationship_id(*_parts(containment.candidate))


Engine = Literal["sqlite", "postgresql"]


def evaluate(
    names: Sequence[str],
    *,
    trace_id: str,
    cache: Path | None = None,
    engine: Engine = "sqlite",
    server_url: str | None = None,
) -> EvaluationReport:
    """Prepare each named benchmark (downloading pinned files on first use) and evaluate.

    With `engine="postgresql"`, each benchmark gets its own database on the server whose
    maintenance database URL is `server_url`."""
    if len(names) < 2:
        raise EvaluationError(_TOO_FEW)
    benchmarks = [load_benchmark(name) for name in names]
    if engine == "postgresql":
        if not server_url:
            raise EvaluationError("PostgreSQL benchmarks need a server URL.")
        prepared: list[tuple[Benchmark, Path | PreparedDatabase]] = [
            (b, prepare_postgres(b, server_url, cache)) for b in benchmarks
        ]
    else:
        prepared = [(b, prepare(b, cache)) for b in benchmarks]
    return evaluate_prepared(prepared, trace_id=trace_id)


class Parity(_Frozen):
    """The Keys and Relationships one benchmark gets on each engine, schema names dropped."""

    database: str
    postgresql: tuple[str, ...]
    sqlite: tuple[str, ...]

    @property
    def identical(self) -> bool:
        return self.postgresql == self.sqlite


def _unqualified(asset: str) -> str:
    return asset.partition(".")[2]


def engine_parity(name: str, *, server_url: str, cache: Path | None = None) -> Parity:
    """Analyze a benchmark on PostgreSQL and on its SQLite copy with the shipped model (ticket
    008: the same database must give identical Keys and Relationships on both engines)."""
    benchmark = load_benchmark(name)
    shipped, sha256 = load_model()
    config = RunConfig(model=shipped, model_sha256=sha256)
    log = logging.LoggerAdapter(logger, {}, merge_extra=True)
    claims: dict[str, tuple[str, ...]] = {}
    for engine, database in (
        ("postgresql", prepare_postgres(benchmark, server_url, cache)),
        ("sqlite", prepare_sqlite_copy(benchmark, server_url, cache)),
    ):
        collected = training.collect(benchmark, database, config)
        scored = score_inference(collected.inference, collected.structure, shipped, Phases(log))
        selection = select(
            scored.keys,
            scored.relationships,
            collected.structure,
            min_key_confidence=config.min_key_confidence,
            min_relationship_confidence=config.min_relationship_confidence,
        )
        claims[engine] = tuple(
            sorted(
                [f"key {_unqualified(k.asset)} ({', '.join(k.columns)})" for k in selection.keys]
                + [
                    f"relationship {_unqualified(r.dependent_asset)} "
                    f"({', '.join(r.dependent_columns)}) -> {_unqualified(r.referenced_asset)} "
                    f"({', '.join(r.referenced_columns)})"
                    for r in selection.relationships
                ]
            )
        )
    return Parity(database=name, postgresql=claims["postgresql"], sqlite=claims["sqlite"])


def write_evaluation(report: EvaluationReport, directory: Path) -> Path:
    """`evaluation.json` and each fold model file, in a new directory. Returns the JSON path."""
    directory.mkdir(parents=True, exist_ok=False)
    for database, model in report.fold_models.items():
        name = f"sa-model-{report.algorithm_version}-without-{database}.json"
        (directory / name).write_text(model.model_dump_json(indent=2) + "\n", encoding="utf-8")
    path = directory / "evaluation.json"
    path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path
