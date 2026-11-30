"""Training scoring models on benchmarks, with scikit-learn (ticket 007, 012).

Candidates are collected by running inference blind on each stripped benchmark and labelled
against its ground truth. Undeclared-but-valid Relationships are left out of training: they
are neither positives nor negatives. Leave-one-database-out training means a database is
never scored by a model fit on it.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

from sklearn.linear_model import LogisticRegression

from schema_archaeologist.application.analysis import Inference, Phases, check_declared, infer
from schema_archaeologist.domain.features import (
    KEY_FEATURES,
    RELATIONSHIP_FEATURES,
    key_features,
    relationship_features,
)
from schema_archaeologist.domain.profiles import Containment, KeyCheck
from schema_archaeologist.domain.runs import RunConfig
from schema_archaeologist.domain.scoring import Coefficients, ScoringModel, TrainedOn
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.evaluation.benchmarks import Benchmark, PreparedDatabase
from schema_archaeologist.evaluation.metrics import key_id, relationship_id
from schema_archaeologist.infrastructure.probe import DuckDbDataProbe
from schema_archaeologist.infrastructure.reflection import SqlAlchemySchemaReader

logger = logging.getLogger(__name__)


@dataclass
class Example:
    features: dict[str, float]
    label: bool


@dataclass
class Collected:
    """One benchmark's labelled candidates, plus what inference saw, for scoring later. The
    declared checks are empty on a stripped benchmark; a dirty variant keeps one declaration."""

    database: str
    sha256: str
    structure: SnapshotStructure
    inference: Inference
    keys: list[Example] = field(default_factory=list)
    relationships: list[Example] = field(default_factory=list)
    declared_key_checks: list[KeyCheck] = field(default_factory=list)
    declared_containments: list[Containment] = field(default_factory=list)


def collect(benchmark: Benchmark, database: PreparedDatabase, config: RunConfig) -> Collected:
    """Run inference blind on a stripped benchmark and label its candidates."""
    structure = SqlAlchemySchemaReader().read(database.source, database.password)
    phases = Phases(logging.LoggerAdapter(logger, {"benchmark": benchmark.name}, merge_extra=True))
    with DuckDbDataProbe().open(database.source, database.password) as probe:
        inference = infer(probe, structure, config, phases)
        key_checks, containments = check_declared(probe, structure)

    truth = benchmark.ground_truth
    true_keys = {key_id(k.asset, k.columns) for k in truth.keys}
    true_links = {
        relationship_id(r.from_asset, r.from_columns, r.to_asset, r.to_columns)
        for r in truth.relationships
    }
    neutral = {
        relationship_id(n.from_asset, n.from_columns, n.to_asset, n.to_columns)
        for n in (entry.relationship for entry in benchmark.undeclared_but_valid.relationships)
    }
    context = inference.feature_context(structure)
    references = inference.key_references()
    collected = Collected(
        database=benchmark.name,
        sha256=database.sha256,
        structure=structure,
        inference=inference,
        declared_key_checks=key_checks,
        declared_containments=containments,
    )
    for key in inference.keys:
        collected.keys.append(
            Example(
                features=key_features(context, key, references),
                label=key_id(key.asset, key.columns) in true_keys,
            )
        )
    for containment in inference.containments:
        c = containment.candidate
        identity = relationship_id(
            c.dependent_asset, c.dependent_columns, c.referenced_asset, c.referenced_columns
        )
        if identity in neutral:
            continue
        collected.relationships.append(
            Example(
                features=relationship_features(context, containment),
                label=identity in true_links,
            )
        )
    return collected


class TrainingError(Exception):
    """The training data cannot fit a model, for example when it has a single class."""


def _fit(
    examples: Sequence[Example], names: Sequence[str], what: str, drop: str | None = None
) -> Coefficients:
    labels = [e.label for e in examples]
    if len(set(labels)) < 2:
        raise TrainingError(f"{what} training data needs both true and false candidates.")
    used = [n for n in names if n != drop]
    regression = LogisticRegression(max_iter=5000, C=1.0)
    regression.fit([[e.features[n] for n in used] for e in examples], labels)
    weights = dict(zip(used, (float(w) for w in regression.coef_[0]), strict=True))
    return Coefficients(
        intercept=float(regression.intercept_[0]),
        weights={n: weights.get(n, 0.0) for n in names},
    )


def fit(collected: Sequence[Collected], version: str, drop: str | None = None) -> ScoringModel:
    """A model fit on every collected benchmark; `trained_on` records which and their hashes.

    `drop` names one feature to leave out (ablation): it is not fit, and its weight is 0."""
    if drop is not None and drop not in (*KEY_FEATURES, *RELATIONSHIP_FEATURES):
        raise TrainingError(f"Unknown feature {drop!r}.")
    return ScoringModel(
        version=version,
        kind="trained",
        trained_on=tuple(TrainedOn(database=c.database, sha256=c.sha256) for c in collected),
        keys=_fit([e for c in collected for e in c.keys], KEY_FEATURES, "Key", drop),
        relationships=_fit(
            [e for c in collected for e in c.relationships],
            RELATIONSHIP_FEATURES,
            "Relationship",
            drop,
        ),
    )
