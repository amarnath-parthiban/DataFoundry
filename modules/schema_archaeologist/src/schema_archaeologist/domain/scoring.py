"""The scoring model: logistic regression over named features, applied by hand.

The domain scores with a dot product and a sigmoid from the model file's coefficients; scikit-
learn is only used to train them (ticket 012). Each feature's contribution to the logit is kept
as Evidence.
"""

import math
from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from schema_archaeologist.domain.candidates import KeyCandidate
from schema_archaeologist.domain.profiles import Containment

MODEL_SCHEMA_VERSION: Literal[1] = 1


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TrainedOn(_Frozen):
    database: str
    sha256: str


class Coefficients(_Frozen):
    intercept: float
    weights: dict[str, float]


class ScoringModel(_Frozen):
    schema_version: Literal[1] = MODEL_SCHEMA_VERSION
    version: str
    # "prior": hand-set weights, trained on nothing. "trained": fit on `trained_on`.
    kind: Literal["prior", "trained"]
    trained_on: tuple[TrainedOn, ...]
    notes: str = ""
    keys: Coefficients
    relationships: Coefficients

    @model_validator(mode="after")
    def _prior_means_untrained(self) -> "ScoringModel":
        if (self.kind == "prior") != (not self.trained_on):
            raise ValueError("a prior has no training data; a trained model lists it")
        return self


class Score(_Frozen):
    confidence: float
    features: dict[str, float]
    contributions: dict[str, float]
    # The model's confidence, when a reject Verdict lowered `confidence` (ticket 017).
    original_confidence: float | None = None


def _sigmoid(logit: float) -> float:
    if logit >= 0:
        return 1 / (1 + math.exp(-logit))
    exp = math.exp(logit)
    return exp / (1 + exp)


def score(coefficients: Coefficients, features: Mapping[str, float]) -> Score:
    if set(features) != set(coefficients.weights):
        raise ValueError(
            f"features {sorted(features)} do not match the model's {sorted(coefficients.weights)}"
        )
    contributions = {name: coefficients.weights[name] * value for name, value in features.items()}
    return Score(
        confidence=_sigmoid(coefficients.intercept + sum(contributions.values())),
        features=dict(features),
        contributions=contributions,
    )


class ScoredKey(_Frozen):
    key: KeyCandidate
    score: Score


class ScoredRelationship(_Frozen):
    containment: Containment
    score: Score
