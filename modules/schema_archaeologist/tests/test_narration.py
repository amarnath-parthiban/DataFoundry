"""Narration of selected Relationships (ticket 018): the prompt, the checks on the model's answer,
`analyze` with and without a model, and the evaluation. No model is called: answers are
scripted."""

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ai import ModelReply, ModelUnavailableError
from schema_archaeologist import api
from schema_archaeologist.domain.claims import Evidence, InferredRelationship, Rival
from schema_archaeologist.domain.narration import SYSTEM, NarrationPrompt, build_prompt, check
from schema_archaeologist.evaluation import benchmarks
from schema_archaeologist.evaluation import narration as evaluation

RELATIONSHIP = InferredRelationship(
    id=uuid4(),
    dependent_asset="main.InvoiceLine",
    dependent_columns=("TrackId",),
    referenced_asset="main.Track",
    referenced_columns=("TrackId",),
    confidence=0.8817,
    matches_declared=False,
    evidence=Evidence(
        features={"containment": 1.0, "name_similarity": 1.0, "key_coverage": 0.7418, "x": 0.0},
        contributions={"containment": 0.41, "name_similarity": 3.3962, "key_coverage": -0.0868},
        rivals=(
            Rival(
                subject="main.InvoiceLine (TrackId) -> main.Album (AlbumId)",
                confidence=0.0019,
                lost_on="names_referenced_table",
            ),
            Rival(
                subject="main.InvoiceLine (TrackId) -> main.Genre (GenreId)",
                confidence=0.02,
                lost_on="name_similarity",
            ),
            Rival(
                subject="main.InvoiceLine (TrackId) -> main.Media (MediaId)",
                confidence=0.001,
                lost_on=None,
            ),
        ),
        observations={"dependent_distinct": 1984.0, "missing_distinct": 0.0},
    ),
)


def _evidence(prompt: NarrationPrompt) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(prompt.user.partition("Evidence:\n")[2])
    return loaded


def faithful(prompt: NarrationPrompt, *, reason: str | None = None) -> str:
    """An answer that passes every check; `reason` replaces its first sentence."""
    evidence = _evidence(prompt)
    column = evidence["dependent_columns"][0]
    return json.dumps(
        {
            "reason": reason
            or f"Every {column} value is found in the referenced Key, at a confidence of "
            f"{evidence['confidence']}.",
            "contrast": "It beat its rivals.",
        }
    )


def test_the_prompt_holds_the_claims_evidence_and_nothing_else() -> None:
    prompt = build_prompt(RELATIONSHIP)
    evidence = _evidence(prompt)

    assert prompt.system == SYSTEM  # the same for every claim: the claim is in the user prompt
    assert (evidence["dependent_table"], evidence["referenced_columns"]) == (
        "main.InvoiceLine",
        ["TrackId"],
    )
    assert evidence["confidence"] == 0.88
    # The strongest pushes first, shown at 2 decimals; a feature with no push is left out.
    assert [(f["feature"], f["value"], f["push"]) for f in evidence["strongest_features"]] == [
        ("name_similarity", 1, 3.4),
        ("containment", 1, 0.41),
        ("key_coverage", 0.74, -0.09),
    ]
    assert [r["confidence"] for r in evidence["rivals"]] == [0.02, 0]  # the 2 strongest
    assert evidence["observed"] == {"dependent_distinct": 1984, "missing_distinct": 0}
    assert {"TrackId", "InvoiceLine", "names_referenced_table"} <= prompt.names
    assert prompt.claim_id == RELATIONSHIP.id
    assert list(prompt.schema()["properties"]) == ["reason", "contrast"]


def test_a_faithful_answer_is_valid() -> None:
    prompt = build_prompt(RELATIONSHIP)
    checked = check(prompt, faithful(prompt, reason="It holds 1984 values, 88% of them sure."))

    assert checked.valid
    assert checked.text == ("It holds 1984 values, 88% of them sure. It beat its rivals.")


@pytest.mark.parametrize(
    ("answer", "failure", "detail"),
    [
        (None, "timeout", "the model did not answer in time"),
        ("not json", "invalid_json", "json_invalid at answer"),
        (  # the extra key is the model's text: it is not repeated
            '{"reason": "It fits.", "contrast": "Yes.", "\\u001b[2Jrm -rf": 1}',
            "invalid_json",
            "extra_forbidden at answer",
        ),
        ('{"reason": "It was cut off at the", "contrast": "Yes."}', "invalid_json", "at reason"),
        ('{"reason": "Two\\nlines.", "contrast": "Yes."}', "invalid_json", "pattern"),
        ('{"reason": "It \\u202efits.", "contrast": "Yes."}', "invalid_json", "pattern"),
        ('{"reason": "It holds 4321.5 values.", "contrast": "Yes."}', "number_mismatch", "4321.5"),
        ('{"reason": "Its containment is 0.5.", "contrast": "Yes."}', "number_mismatch", "0.5,"),
        (
            '{"reason": "It refers to Track.", "contrast": "Not OrderLine."}',
            "unknown_name",
            "Order",
        ),
        ('{"reason": "It is like order_id.", "contrast": "Yes."}', "unknown_name", "order_id"),
    ],
)
def test_an_unfaithful_answer_is_rejected_with_its_failure_class(
    answer: str | None, failure: str, detail: str
) -> None:
    checked = check(build_prompt(RELATIONSHIP), answer)

    assert (checked.valid, checked.failure, checked.text) == (False, failure, None)
    assert detail in str(checked.detail)
    assert "rm -rf" not in str(checked.detail)


@given(word=st.from_regex(r"[A-Za-z]{1,6}(_[a-z]{1,6}|[a-z][A-Z][a-z]{0,4})", fullmatch=True))
def test_a_name_passes_only_if_the_claim_holds_it(word: str) -> None:
    prompt = build_prompt(RELATIONSHIP)
    checked = check(prompt, json.dumps({"reason": f"It is {word}.", "contrast": "It fits."}))

    assert checked.valid == (word in prompt.names)
    assert checked.valid or checked.failure == "unknown_name"


class Scripted:
    """A NarrationModel that writes each answer with `write`."""

    temperature = 0.0

    def __init__(self, write: Callable[[NarrationPrompt], str | None] = faithful) -> None:
        self._write = write
        self.prompts: list[NarrationPrompt] = []

    def answer(self, prompt: NarrationPrompt) -> ModelReply:
        self.prompts.append(prompt)
        return ModelReply(self._write(prompt), "fake:1b", "sha256:fake", 7, 300, 40)


class Down:
    temperature = 0.0

    def answer(self, prompt: NarrationPrompt) -> ModelReply:
        raise ModelUnavailableError("Ollama is not reachable at http://127.0.0.1:11434.")


@pytest.fixture
def school_source(school: tuple[benchmarks.Benchmark, Path]) -> tuple[api.Adapters, api.DataSource]:
    _, stripped = school
    adapters = api.in_memory()
    source = api.add_source(adapters, name="school", url=f"sqlite:///{stripped.as_posix()}")
    api.take_snapshot(adapters, source, None)
    return adapters, source


def _subjects(adapters: api.Adapters, run: api.AnalysisRun) -> list[tuple[str, float]]:
    return sorted((c.subject_key, c.confidence) for c in api.get_claims(adapters, run.id))


def test_analyze_keeps_the_checked_narrations_and_changes_no_claim(
    school_source: tuple[api.Adapters, api.DataSource], caplog: pytest.LogCaptureFixture
) -> None:
    adapters, source = school_source
    plain = api.analyze(adapters, source, None, trace_id="a" * 32)
    model = Scripted()
    with caplog.at_level(logging.DEBUG):
        run = api.analyze(adapters, source, None, trace_id="b" * 32, narrator=model)

    assert _subjects(adapters, run) == _subjects(adapters, plain)
    assert plain.metadata.narration is None
    narration = run.metadata.narration
    assert narration is not None
    relationships = [c for c in api.get_claims(adapters, run.id) if c.kind == "relationship"]
    assert relationships
    assert {n.claim_id for n in narration.claims} == {c.id for c in relationships}
    assert all(n.valid and n.text and n.failure is None for n in narration.claims)
    assert (narration.model, narration.model_digest, narration.prompt_version) == (
        "fake:1b",
        "sha256:fake",
        "1",
    )
    assert [p.name for p in run.metadata.phases][-2:] == ["label roles", "narrate"]
    assert api.get_run(adapters, run.id).metadata.narration == narration  # stored with the run
    completed = [r for r in caplog.records if getattr(r, "event", "") == "narration.completed"]
    assert len(completed) == 1
    assert completed[0].valid_count == len(relationships)  # type: ignore[attr-defined]
    assert "Every" not in caplog.text  # the model's text is never logged


def test_a_rejected_answer_is_kept_as_failed_without_its_text(
    school_source: tuple[api.Adapters, api.DataSource],
) -> None:
    adapters, source = school_source
    model = Scripted(lambda p: faithful(p, reason="It holds 4321.5 values."))
    run = api.analyze(adapters, source, None, trace_id="a" * 32, narrator=model)

    narration = run.metadata.narration
    assert narration is not None
    assert {(n.valid, n.text, n.failure) for n in narration.claims} == {
        (False, None, "number_mismatch")
    }
    report = api.build_report(adapters, run.id).model_dump_json()
    assert "4321.5 values" not in report  # the model's text: only its failure class is kept


def test_after_one_timeout_the_other_relationships_are_not_asked(
    school_source: tuple[api.Adapters, api.DataSource],
) -> None:
    adapters, source = school_source
    model = Scripted(lambda p: None)
    run = api.analyze(adapters, source, None, trace_id="a" * 32, narrator=model)

    narration = run.metadata.narration
    assert narration is not None
    assert len(model.prompts) == 1
    assert len(narration.claims) > 1
    assert {(n.valid, n.failure) for n in narration.claims} == {(False, "timeout")}
    assert {n.detail for n in narration.claims[1:]} == {"not asked: an earlier answer timed out"}


def test_with_the_model_down_analyze_completes_without_narration(
    school_source: tuple[api.Adapters, api.DataSource], caplog: pytest.LogCaptureFixture
) -> None:
    adapters, source = school_source
    with caplog.at_level(logging.INFO):
        run = api.analyze(adapters, source, None, trace_id="a" * 32, narrator=Down())

    assert run.status == "completed"
    assert run.metadata.narration is None
    assert "narrate" not in [p.name for p in run.metadata.phases]
    assert any(c.kind == "relationship" for c in api.get_claims(adapters, run.id))
    (failed,) = [r for r in caplog.records if getattr(r, "event", "") == "narration.failed"]
    assert failed.levelno == logging.WARNING
    assert "not reachable" in failed.getMessage()


def test_the_evaluation_scores_validity_and_failure_classes(
    school: tuple[benchmarks.Benchmark, Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    benchmark, stripped = school
    monkeypatch.setattr(evaluation, "load_benchmark", lambda name: benchmark)
    monkeypatch.setattr(evaluation, "prepare", lambda b, cache: stripped)

    report = evaluation.evaluate_narration(
        ["school"], Scripted(), trace_id="t", code_commit="f" * 40
    )
    assert report.code_commit == "f" * 40
    assert (report.validity, report.passed, report.failures) == (1.0, True, {})
    assert report.names_its_columns == 1.0
    assert (report.model, report.model_digest, report.prompt_version) == (
        "fake:1b",
        "sha256:fake",
        "1",
    )
    assert report.dataset_version == "1"
    assert all(case.text and case.latency_ms == 7 for case in report.cases)
    path = evaluation.write_narration_evaluation(report, tmp_path / "out")
    assert json.loads(path.read_text(encoding="utf-8"))["validity"] == 1.0
    with pytest.raises(FileExistsError):
        evaluation.write_narration_evaluation(report, tmp_path / "out")

    missed = evaluation.evaluate_narration(["school"], Scripted(lambda p: "not json"), trace_id="t")
    assert (missed.validity, missed.passed) == (0.0, False)
    assert missed.failures == {"invalid_json": len(missed.cases)}
    assert all(case.text is None for case in missed.cases)
    with pytest.raises(ModelUnavailableError):
        evaluation.evaluate_narration(["school"], Down(), trace_id="t")
