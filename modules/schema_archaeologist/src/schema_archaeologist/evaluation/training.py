"""Training scoring models on benchmarks, with scikit-learn (ticket 007, 012).

Candidates are collected by running inference blind on each stripped benchmark and labelled
against its ground truth. Undeclared-but-valid Relationships are left out of training: they
are neither positives nor negatives. Leave-one-database-out training means a database is
never scored by a model fit on it.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from schema_archaeologist.application.analysis import Inference, Phases, check_declared, infer
from schema_archaeologist.domain.features import (
    KEY_FEATURES,
    RELATIONSHIP_FEATURES,
    key_features,
    relationship_features,
)
from schema_archaeologist.domain.profiles import Containment, KeyCheck
from schema_archaeologist.domain.roles import ROLE_FEATURES
from schema_archaeologist.domain.runs import RunConfig
from schema_archaeologist.domain.scoring import Coefficients, ScoringModel, TrainedOn
from schema_archaeologist.domain.structure import SnapshotStructure
from schema_archaeologist.evaluation.benchmarks import Benchmark, PreparedDatabase
from schema_archaeologist.evaluation.metrics import key_id, relationship_id
from schema_archaeologist.infrastructure.catalog_reader import SourceSchemaReader
from schema_archaeologist.infrastructure.probe import DuckDbDataProbe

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
    prepared: PreparedDatabase | None = None  # for the Findings that read the data again
    keys: list[Example] = field(default_factory=list)
    relationships: list[Example] = field(default_factory=list)
    declared_key_checks: list[KeyCheck] = field(default_factory=list)
    declared_containments: list[Containment] = field(default_factory=list)


def collect(benchmark: Benchmark, database: PreparedDatabase, config: RunConfig) -> Collected:
    """Run inference blind on a stripped benchmark and label its candidates."""
    structure = SourceSchemaReader().read(database.source, database.password)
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
        prepared=database,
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


# Regularisation strengths tried; each fit picks one by leave-one-database-out log loss over
# its own training databases, so no database's score informs the choice for its own fold.
_STRENGTHS = (0.1, 0.3, 1.0, 3.0, 10.0, 30.0)


def _strength(examples: Sequence[Sequence[Example]], used: Sequence[str]) -> float:
    """The strength with the lowest log loss when each training database is held out in
    turn, each database weighing the same however many candidates it has; 1.0 when fewer than
    two databases can be held out with both classes left to train on."""
    losses = dict.fromkeys(_STRENGTHS, 0.0)
    folds = 0
    for held_out, test in enumerate(examples):
        train = [e for i, database in enumerate(examples) if i != held_out for e in database]
        if not test or len({e.label for e in train}) < 2:
            continue
        folds += 1
        for strength in _STRENGTHS:
            regression = LogisticRegression(max_iter=5000, C=strength)
            regression.fit([[e.features[n] for n in used] for e in train], [e.label for e in train])
            predicted = regression.predict_proba([[e.features[n] for n in used] for e in test])
            losses[strength] += log_loss(
                [e.label for e in test], predicted[:, 1], labels=[False, True]
            )
    if folds < 2:
        return 1.0
    return min(_STRENGTHS, key=lambda strength: losses[strength])


def _fit(
    examples: Sequence[Sequence[Example]], names: Sequence[str], what: str, drop: str | None = None
) -> Coefficients:
    """`examples` holds one sequence per training database."""
    flat = [e for database in examples for e in database]
    labels = [e.label for e in flat]
    if len(set(labels)) < 2:
        raise TrainingError(f"{what} training data needs both true and false candidates.")
    used = [n for n in names if n != drop]
    rows = [[e.features[n] for n in used] for e in flat]
    regression = LogisticRegression(max_iter=5000, C=_strength(examples, used))
    regression.fit(rows, labels)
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
        keys=_fit([c.keys for c in collected], KEY_FEATURES, "Key", drop),
        relationships=_fit(
            [c.relationships for c in collected],
            RELATIONSHIP_FEATURES,
            "Relationship",
            drop,
        ),
    )


def classify_roles(
    examples: Sequence[tuple[Mapping[str, float], str]],
    features: Mapping[str, Mapping[str, float]],
) -> dict[str, str]:
    """Each table's role from a multinomial logistic regression over standardised role features,
    fit on `examples` (ticket 016). For evaluation only: `analyze` labels roles by rules."""
    if not features:
        return {}
    classifier = make_pipeline(StandardScaler(), LogisticRegression(max_iter=5000))
    classifier.fit([[f[n] for n in ROLE_FEATURES] for f, _ in examples], [r for _, r in examples])
    assets = sorted(features)
    predicted = classifier.predict([[features[a][n] for n in ROLE_FEATURES] for a in assets])
    return dict(zip(assets, (str(p) for p in predicted), strict=True))
