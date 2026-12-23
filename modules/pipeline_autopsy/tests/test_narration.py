"""Narration of an Investigation's top Suspects: the prompt, the checks on the model's answer
and the `narrate` use case (ticket 208). No model is called: answers are scripted. The Ollama
adapter and the shared number checks are tested in `packages/ai`."""

import json
import logging
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from pipeline_autopsy import api
from pipeline_autopsy.evaluation.narration import evaluate_narration
from pipeline_autopsy.evaluation.simulator import Injection, load_scenarios, run_pipeline
from pipeline_autopsy.root_cause.narration import NarrationPrompt, build_prompt, check
from pipeline_autopsy.root_cause.ranking import above, rank

ALEMBIC_INI = Path(__file__).parents[3] / "alembic.ini"
CONFIG = api.InvestigationConfig()
KILLED = Injection("job_error", "job:ingest_tracks", 0.25, seed=0)


@pytest.fixture
def prompt(chinook: api.Chinook, healthy: list[api.WorkflowRun]) -> NarrationPrompt:
    failing = api.reconstruct(tuple(run_pipeline(chinook, day=8, seed=0, injection=KILLED)))
    return build_prompt(above(rank(failing, healthy, CONFIG), CONFIG), healthy_runs=len(healthy))


def faithful(prompt: NarrationPrompt, *, text: str = "It deviated from the healthy runs.") -> str:
    """An answer that passes every check; `text` is its finding."""
    return json.dumps(
        {
            "leading_cause": prompt.top[0],
            "statements": [
                {
                    "suspect": node,
                    "events": sorted(prompt.cited[node])[:1],
                    "finding": text,
                    "consequence": "That may explain the failure.",
                }
                for node in prompt.top
            ],
        }
    )


def _edit(answer: str, change: Any) -> str:
    loaded = json.loads(answer)
    change(loaded)
    return json.dumps(loaded)


def test_the_prompt_holds_the_top_suspects_evidence_and_no_ids_or_times(
    prompt: NarrationPrompt,
) -> None:
    assert prompt.top[0] == "job:ingest_tracks"
    assert 1 <= len(prompt.top) <= 3
    assert all(str(event_id) not in prompt.user for event_id in prompt.aliases.values())
    assert "T0" not in prompt.user
    assert "+00:00" not in prompt.user
    assert prompt.schema()["properties"]["statements"]["maxItems"] == len(prompt.top)


def test_a_faithful_answer_is_valid_and_cites_the_real_event_ids(prompt: NarrationPrompt) -> None:
    checked = check(prompt, faithful(prompt))

    assert checked.valid
    assert [s.suspect for s in checked.statements] == list(prompt.top)
    first = checked.statements[0]
    assert set(first.event_ids) <= set(prompt.aliases.values())
    assert first.text == "It deviated from the healthy runs. That may explain the failure."
    assert checked.leading_cause == prompt.top[0]


def test_the_schema_asks_for_citations_before_the_sentences(prompt: NarrationPrompt) -> None:
    statement = prompt.schema()["properties"]["statements"]["items"]

    assert list(statement["properties"]) == ["suspect", "events", "finding", "consequence"]


def test_quoted_numbers_must_be_in_the_suspects_evidence(prompt: NarrationPrompt) -> None:
    # The top Suspect's score is 1 (a job error); 7 healthy runs were compared.
    quoted = "It scored 1, 100%, against 7 healthy runs."
    assert check(prompt, faithful(prompt, text=quoted)).valid
    rejected = check(prompt, faithful(prompt, text="Its row count fell by 4321.5."))
    assert (rejected.failure, rejected.valid) == ("number_mismatch", False)
    assert "4321.5" in str(rejected.rejection_reason)


@pytest.mark.parametrize(
    ("change", "failure"),
    [
        (lambda a: a.update(leading_cause="job:report"), "contradicts_ranking"),
        (lambda a: a["statements"][0].update(suspect="job:nowhere"), "unknown_citation"),
        (lambda a: a["statements"][0].update(events=["e999"]), "unknown_citation"),
        (lambda a: a["statements"].pop(), "invalid_json"),
        (lambda a: a.update(extra=1), "invalid_json"),
        (lambda a: a["statements"][0].update(finding="\x1b[2Jcleared."), "invalid_json"),
        # the citations written into the prose instead of ending the sentence (ticket 213)
        (lambda a: a["statements"][0].update(consequence="It failed. events: e1"), "invalid_json"),
        (lambda a: a["statements"][0].update(finding="Rows fell." + " e1," * 60), "invalid_json"),
    ],
)
def test_an_unfaithful_answer_is_rejected_with_its_failure_class(
    prompt: NarrationPrompt, change: Any, failure: str
) -> None:
    checked = check(prompt, _edit(faithful(prompt), change))

    assert (checked.valid, checked.failure, checked.statements) == (False, failure, ())


def test_unparsable_and_missing_answers_are_rejected(prompt: NarrationPrompt) -> None:
    assert check(prompt, "{not json").failure == "invalid_json"
    assert check(prompt, None).failure == "timeout"


class Scripted:
    """A NarrationModel that answers from a function of the prompt."""

    temperature = 0.0
    model = "scripted"

    def __init__(self, answer: Any) -> None:
        self._answer = answer
        self.calls = 0

    def answer(self, prompt: NarrationPrompt) -> api.ModelReply:
        self.calls += 1
        return api.ModelReply(self._answer(prompt), "scripted", "sha256:abc", 12, 100, 50)


class Down:
    temperature = 0.0

    def answer(self, prompt: NarrationPrompt) -> api.ModelReply:
        raise api.ModelUnavailableError("Ollama is not reachable.")


def _investigation(
    store: api.Store, chinook: api.Chinook, tmp_path: Path, *, seed: int = 0
) -> api.Investigation:
    def ingest(name: str, events: list[api.RunEvent]) -> api.StoredWorkflowRun:
        path = tmp_path / name
        path.write_text("".join(e.model_dump_json() + "\n" for e in events), encoding="utf-8")
        return api.ingest(store, path, trace_id="a" * 32)

    for day in range(1, 8):
        ingest(f"healthy-{day}.jsonl", run_pipeline(chinook, day=day, seed=seed))
    killed = Injection("job_error", "job:ingest_tracks", 0.25, seed=seed)
    failing = ingest("failing.jsonl", run_pipeline(chinook, day=8, seed=seed, injection=killed))
    return api.investigate(store, failing.id, trace_id="b" * 32)


def test_narrate_stores_the_invocation_and_narration_and_logs_no_text(
    chinook: api.Chinook, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = api.in_memory()
    found = _investigation(store, chinook, tmp_path)
    caplog.set_level(logging.INFO)

    narration = api.narrate(store, found.id, Scripted(faithful), trace_id="c" * 32)

    assert narration.valid
    assert narration.investigation_id == found.id
    assert store.narrations.get(narration.id) == narration
    invocation = store.narrations.invocation(narration.model_invocation_id)
    assert invocation is not None
    assert (invocation.model_digest, invocation.temperature, invocation.valid) == (
        "sha256:abc",
        0.0,
        True,
    )
    assert api.get_investigation(store, found.id) == found  # the ranking is unchanged
    assert "deviated from the healthy runs" not in caplog.text
    assert [getattr(r, "event", None) for r in caplog.records][-1] == "narration.completed"


def test_a_rejected_answer_is_stored_as_failed(chinook: api.Chinook, tmp_path: Path) -> None:
    store = api.in_memory()
    found = _investigation(store, chinook, tmp_path)
    wrong = Scripted(lambda p: _edit(faithful(p), lambda a: a.update(leading_cause="job:report")))

    narration = api.narrate(store, found.id, wrong, trace_id="c" * 32)

    assert (narration.valid, narration.statements) == (False, ())
    assert str(narration.rejection_reason).startswith("contradicts_ranking")
    invocation = store.narrations.invocation(narration.model_invocation_id)
    assert invocation is not None
    assert invocation.response is not None


def test_with_the_model_down_narrate_stores_nothing(chinook: api.Chinook, tmp_path: Path) -> None:
    store = api.in_memory()
    found = _investigation(store, chinook, tmp_path)

    with pytest.raises(api.ModelUnavailableError):
        api.narrate(store, found.id, Down(), trace_id="c" * 32)
    with pytest.raises(LookupError):
        api.narrate(store, found.workflow_run_id, Down(), trace_id="c" * 32)


def test_the_evaluation_scores_validity_and_agreement(chinook: api.Chinook) -> None:
    def half_wrong(prompt: NarrationPrompt) -> str:
        answer = faithful(prompt)
        if "invoice" in prompt.top[0]:
            return _edit(answer, lambda a: a.update(leading_cause="job:report"))
        return answer

    report = evaluate_narration(
        chinook,
        load_scenarios(),
        Scripted(half_wrong),
        trace_id="d" * 32,
        code_commit="f" * 40,
        seeds=(0,),
        scenarios=["row-drop-invoices", "row-drop-sales"],
    )
    assert report.code_commit == "f" * 40

    assert len(report.cases) + report.skipped == 4
    assert report.failures.get("contradicts_ranking", 0) == sum(
        not case.valid for case in report.cases
    )
    assert report.validity == report.agreement
    assert report.passed == (report.validity >= 0.95)


def test_the_holdout_uses_its_own_seeds_and_magnitudes(chinook: api.Chinook) -> None:
    report = evaluate_narration(
        chinook,
        load_scenarios(),
        Scripted(faithful),
        trace_id="d" * 32,
        holdout=True,
        scenarios=["row-drop-invoices"],
    )

    assert report.holdout
    assert {case.seed for case in report.cases} == {301, 302, 303}
    assert {case.magnitude_name for case in report.cases} == {"holdout-low", "holdout-high"}


@pytest.mark.postgres
def test_postgres_stores_narrations_it_cannot_change(
    postgres_url: str, chinook: api.Chinook, tmp_path: Path
) -> None:
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.upgrade(config, "head")
    store = api.connect(postgres_url)
    found = _investigation(store, chinook, tmp_path, seed=2)

    narration = api.narrate(store, found.id, Scripted(faithful), trace_id="c" * 32)

    assert store.narrations.get(narration.id) == narration
    engine = create_engine(postgres_url)
    try:
        for table in ("narration", "model_invocation"):
            with engine.begin() as connection, pytest.raises(DBAPIError, match="append-only"):
                connection.execute(text(f"DELETE FROM {table}"))  # noqa: S608
    finally:
        engine.dispose()
