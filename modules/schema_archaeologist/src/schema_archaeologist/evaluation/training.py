"""Training scoring models on benchmarks, with scikit-learn (ticket 007, 012).

Candidates are collected by running inference blind on each stripped benchmark and labelled
against its ground truth. Undeclared-but-valid Relationships are left out of training: they
are neither positives nor negatives. Leave-one-database-out training means a database is
never scored by a model fit on it.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sklearn.linear_model import LogisticRegression

from schema_archaeologist.application.analysis import Inference, Phases, infer
from schema_archaeologist.domain.features import (
    KEY_FEATURES,
    RELATIONSHIP_FEATURES,
    key_features,
    relationship_features,
)
from schema_archaeologist.domain.runs import RunConfig
from schema_archaeologist.domain.scoring import Coefficients, ScoringModel, TrainedOn
from schema_archaeologist.domain.sources import DataSource, new_data_source
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.evaluation.benchmarks import Benchmark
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
    """One benchmark's labelled candidates, plus what inference saw, for scoring later."""

    database: str
    sha256: str
    structure: SnapshotStructure
    inference: Inference
    keys: list[Example] = field(default_factory=list)
    relationships: list[Example] = field(default_factory=list)


def sqlite_source(name: str, path: Path) -> DataSource:
    return new_data_source(
        id=uuid4(),
        name=name,
        url=f"sqlite:///{path.as_posix()}",
        password_env=None,
        added_at=datetime.now(UTC),
    )


def collect(benchmark: Benchmark, path: Path, sha256: str, config: RunConfig) -> Collected:
    source = sqlite_source(benchmark.name, path)
    structure = SqlAlchemySchemaReader().read(source, None)
    phases = Phases(logging.LoggerAdapter(logger, {"benchmark": benchmark.name}, merge_extra=True))
    with DuckDbDataProbe().open(source, None) as probe:
        inference = infer(probe, structure, config, phases)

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
        database=benchmark.name, sha256=sha256, structure=structure, inference=inference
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


def _fit(examples: Sequence[Example], names: Sequence[str], what: str) -> Coefficients:
    labels = [e.label for e in examples]
    if len(set(labels)) < 2:
        raise TrainingError(f"{what} training data needs both true and false candidates.")
    regression = LogisticRegression(max_iter=5000, C=1.0)
    regression.fit([[e.features[n] for n in names] for e in examples], labels)
    return Coefficients(
        intercept=float(regression.intercept_[0]),
        weights={n: float(w) for n, w in zip(names, regression.coef_[0], strict=True)},
    )


def fit(collected: Sequence[Collected], version: str) -> ScoringModel:
    """A model fit on every collected benchmark; `trained_on` records which and their hashes."""
    return ScoringModel(
        version=version,
        kind="trained",
        trained_on=tuple(TrainedOn(database=c.database, sha256=c.sha256) for c in collected),
        keys=_fit([e for c in collected for e in c.keys], KEY_FEATURES, "Key"),
        relationships=_fit(
            [e for c in collected for e in c.relationships], RELATIONSHIP_FEATURES, "Relationship"
        ),
    )
