"""Exact-match precision, recall and F1 for Keys and Relationships (ticket 008).

A Key is (asset, column set): one extra column makes it wrong. A Relationship is (dependent
asset, referenced asset, column pairing): which column maps to which matters, the order the
pairs are listed in does not. A prediction on the undeclared-but-valid list is neutral.
"""

from collections.abc import Iterable, Mapping

from pydantic import BaseModel, ConfigDict, computed_field

from schema_archaeologist.domain.claims import ROLES
from schema_archaeologist.domain.structure import DeclaredRelationship
from schema_archaeologist.evaluation.benchmarks import (
    GroundTruth,
    Roles,
    TrueKey,
    UndeclaredButValid,
)

KeyId = tuple[str, frozenset[str]]
RelationshipId = tuple[str, str, frozenset[tuple[str, str]]]


def key_id(asset: str, columns: Iterable[str]) -> KeyId:
    return (asset, frozenset(columns))


def relationship_id(
    dependent_asset: str,
    dependent_columns: Iterable[str],
    referenced_asset: str,
    referenced_columns: Iterable[str],
) -> RelationshipId:
    pairs = frozenset(zip(dependent_columns, referenced_columns, strict=True))
    return (dependent_asset, referenced_asset, pairs)


def _declared_id(relationship: DeclaredRelationship) -> RelationshipId:
    return relationship_id(
        relationship.from_asset,
        relationship.from_columns,
        relationship.to_asset,
        relationship.to_columns,
    )


class Score(BaseModel):
    model_config = ConfigDict(frozen=True)

    true_positives: int
    false_positives: int
    false_negatives: int
    neutral: int = 0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def precision(self) -> float:
        predicted = self.true_positives + self.false_positives
        return self.true_positives / predicted if predicted else 0.0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def recall(self) -> float:
        actual = self.true_positives + self.false_negatives
        return self.true_positives / actual if actual else 0.0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def f1(self) -> float:
        total = self.precision + self.recall
        return 2 * self.precision * self.recall / total if total else 0.0

    def __add__(self, other: "Score") -> "Score":
        """Pooling sums the counts; it does not average the ratios."""
        return Score(
            true_positives=self.true_positives + other.true_positives,
            false_positives=self.false_positives + other.false_positives,
            false_negatives=self.false_negatives + other.false_negatives,
            neutral=self.neutral + other.neutral,
        )


def _score[T](predicted: set[T], truth: set[T], neutral: set[T]) -> tuple[Score, set[T], set[T]]:
    counted = predicted - (neutral - truth)
    score = Score(
        true_positives=len(counted & truth),
        false_positives=len(counted - truth),
        false_negatives=len(truth - predicted),
        neutral=len(predicted & (neutral - truth)),
    )
    return score, counted - truth, truth - predicted


def score_keys(
    predicted: Iterable[KeyId], truth: Iterable[TrueKey]
) -> tuple[Score, set[KeyId], set[KeyId]]:
    """The score, the false positives and the false negatives."""
    return _score(set(predicted), {key_id(k.asset, k.columns) for k in truth}, set())


def score_relationships(
    predicted: Iterable[RelationshipId],
    truth: GroundTruth,
    undeclared_but_valid: UndeclaredButValid,
) -> tuple[Score, set[RelationshipId], set[RelationshipId]]:
    """The score, the false positives and the false negatives."""
    return _score(
        set(predicted),
        {_declared_id(r) for r in truth.relationships},
        {_declared_id(n.relationship) for n in undeclared_but_valid.relationships},
    )


def score_roles(predicted: Mapping[str, str], truth: Roles) -> dict[str, Score]:
    """Per role, over the labelled tables: a table given another role is a false positive for
    that role and a false negative for its own. A table nobody labelled is not scored."""
    labels = {t.asset: t.role for t in truth.roles}
    given = {asset: role for asset, role in predicted.items() if asset in labels}
    return {
        role: _score(
            {a for a, r in given.items() if r == role},
            {a for a, r in labels.items() if r == role},
            set(),
        )[0]
        for role in ROLES
    }
