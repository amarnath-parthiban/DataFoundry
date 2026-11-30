"""Names, features, hand scoring and training."""

import math
from importlib.resources import files
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sklearn.linear_model import LogisticRegression

from schema_archaeologist.domain.features import KEY_FEATURES, RELATIONSHIP_FEATURES
from schema_archaeologist.domain.names import NameIndex, tokens
from schema_archaeologist.domain.runs import RunConfig
from schema_archaeologist.domain.scoring import Coefficients, ScoringModel, score
from schema_archaeologist.evaluation import benchmarks, training
from schema_archaeologist.evaluation.benchmarks import PreparedDatabase
from schema_archaeologist.infrastructure.models import DEFAULT_MODEL, load_model


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("artist_id", ["artist", "id"]),
        ("ArtistId", ["artist", "id"]),
        ("customerID", ["customer", "id"]),
        ("o_custkey", ["o", "cust", "key"]),
        ("categories", ["category"]),
        ("InvoiceLines", ["invoice", "line"]),
        ("address2", ["address", "2"]),
    ],
)
def test_tokens(name: str, expected: list[str]) -> None:
    assert tokens(name) == expected


def test_similarity_handles_abbreviations_and_weighs_rare_tokens() -> None:
    index = NameIndex(["customer_id", "orders_id", "product_id", "o_custkey", "c_custkey", "id"])
    assert index.similarity("o_custkey", "customer_key") > 0.5
    assert index.similarity("artist_id", "artist_id") == 1.0
    # `id` is everywhere, so sharing only `id` says little.
    assert index.similarity("product_id", "customer_id") < 0.3
    assert index.similarity("", "x") == 0.0


@given(st.text(max_size=12), st.text(max_size=12))
def test_similarity_is_symmetric_and_bounded(a: str, b: str) -> None:
    index = NameIndex([a, b, "id"])
    assert 0.0 <= index.similarity(a, b) <= 1.0
    assert index.similarity(a, b) == pytest.approx(index.similarity(b, a))


def test_score_is_a_sigmoid_of_the_contributions() -> None:
    coefficients = Coefficients(intercept=-1.0, weights={"a": 2.0, "b": -0.5})
    result = score(coefficients, {"a": 1.0, "b": 2.0})
    assert result.contributions == {"a": 2.0, "b": -1.0}
    assert result.confidence == pytest.approx(0.5)
    with pytest.raises(ValueError, match="do not match"):
        score(coefficients, {"a": 1.0})


@given(st.floats(-800, 800))
def test_score_never_overflows(logit: float) -> None:
    confidence = score(Coefficients(intercept=logit, weights={}), {}).confidence
    assert 0.0 <= confidence <= 1.0


def test_shipped_prior_loads_with_its_hash_and_every_feature() -> None:
    model, sha256 = load_model()
    assert model.kind == "prior"
    assert model.trained_on == ()
    assert len(sha256) == 64
    assert set(model.keys.weights) == set(KEY_FEATURES)
    assert set(model.relationships.weights) == set(RELATIONSHIP_FEATURES)


def test_the_shipped_model_is_trained_on_every_benchmark_and_each_fold_model_on_the_others() -> (
    None
):
    shipped = Path(str(files("schema_archaeologist") / "scoring_models"))
    names = benchmarks.benchmark_names()
    model, _ = load_model(shipped / DEFAULT_MODEL)
    assert (model.kind, [t.database for t in model.trained_on]) == ("trained", names)
    for name in names:
        fold, _ = load_model(shipped / DEFAULT_MODEL.replace(".json", f"-without-{name}.json"))
        assert [t.database for t in fold.trained_on] == [n for n in names if n != name]
        assert fold.version == f"{model.version}-without-{name}"
        assert set(fold.relationships.weights) == set(RELATIONSHIP_FEATURES)


def test_a_prior_cannot_claim_training_data() -> None:
    model, _ = load_model()
    with pytest.raises(ValueError, match="prior has no training data"):
        ScoringModel.model_validate(
            {**model.model_dump(), "trained_on": [{"database": "x", "sha256": "0" * 64}]}
        )


def test_training_fits_a_model_that_hand_scoring_reproduces(
    tmp_path: Path, school: tuple[benchmarks.Benchmark, Path]
) -> None:
    prior, sha256 = load_model()
    config = RunConfig(model=prior, model_sha256=sha256)
    tpch = benchmarks.load_benchmark("tpch")
    collected = [
        training.collect(
            tpch, PreparedDatabase.sqlite("tpch", benchmarks.prepare(tpch, tmp_path)), config
        ),
        training.collect(school[0], PreparedDatabase.sqlite("school", school[1]), config),
    ]
    for c in collected:
        assert {e.label for e in c.relationships} == {True, False}
        assert any(e.label for e in c.keys)

    model = training.fit(collected, "test")
    assert model.kind == "trained"
    assert [t.database for t in model.trained_on] == ["tpch", "school"]

    examples = [e for c in collected for e in c.relationships]
    strength = training._strength([c.relationships for c in collected], RELATIONSHIP_FEATURES)
    regression = LogisticRegression(max_iter=5000, C=strength)
    regression.fit(
        [[e.features[n] for n in RELATIONSHIP_FEATURES] for e in examples],
        [e.label for e in examples],
    )
    expected = regression.predict_proba(
        [[e.features[n] for n in RELATIONSHIP_FEATURES] for e in examples]
    )[:, 1]
    actual = [score(model.relationships, e.features).confidence for e in examples]
    assert actual == pytest.approx(list(expected), abs=1e-9)
    assert all(math.isfinite(v) for e in examples for v in e.features.values())


def test_training_refuses_single_class_data() -> None:
    examples = [training.Example(features={n: 0.0 for n in KEY_FEATURES}, label=True)]
    with pytest.raises(training.TrainingError, match="both true and false"):
        training._fit([examples], KEY_FEATURES, "Key")


def test_regularisation_is_picked_by_leave_one_database_out() -> None:
    def database(shift: float) -> list[training.Example]:
        return [training.Example(features={"x": i + shift}, label=i >= 5) for i in range(10)]

    # One database cannot be held out against another: the default strength.
    assert training._strength([database(0.0)], ["x"]) == 1.0
    chosen = training._strength([database(0.0), database(0.5), database(1.0)], ["x"])
    assert chosen in training._STRENGTHS
