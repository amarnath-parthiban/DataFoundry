"""Ticket 405's front end with a fake model: what it is shown, what it may answer, and how each
answer is checked and recorded. No Ollama."""

import json
from dataclasses import dataclass, field
from typing import Any

import pytest

from ai import ModelReply, ModelUnavailableError, Prompt
from intent_compiler import api
from intent_compiler.application.ports import Sources
from intent_compiler.application.request import MAX_SQL, RequestPrompt

LATE = {
    "answer": "sql",
    "sql": "SELECT order_id, ship_country FROM orders WHERE shipped_date > required_date",
    "output": "rows",
    "title": "",
}


@dataclass
class FakeModel:
    text: str | None
    model: str = "qwen3:8b"
    digest: str = "d" * 64
    temperature: float = 0.0
    prompts: list[Prompt] = field(default_factory=list)

    def answer(self, prompt: Prompt) -> ModelReply:
        self.prompts.append(prompt)
        return ModelReply(self.text, self.model, self.digest, 1200, 1400, 90)


class DownModel(FakeModel):
    def answer(self, prompt: Prompt) -> ModelReply:
        raise ModelUnavailableError("Ollama at http://127.0.0.1:11434 is not reachable.")


def _ask(sources: Sources, text: str | None, request: str = "Which orders were late?") -> Any:
    store = api.in_memory()
    found = api.compile_request(
        store, sources, FakeModel(text), request, source="northwind", trace_id="t"
    )
    return store, found


def test_the_prompt_shows_tables_columns_and_keys_but_no_values(sources: Sources) -> None:
    prompt = RequestPrompt("Which orders were late?", sources.source("northwind"))  # type: ignore[arg-type]
    assert "public.orders: order_id integer not null" in prompt.user
    assert prompt.user.endswith("Request: Which orders were late?")
    assert "Switzerland" not in prompt.user + prompt.system  # a value in the fixture's rows
    sql = prompt.schema()["anyOf"][0]
    assert sql["properties"]["sql"]["maxLength"] == MAX_SQL
    assert sql["properties"]["output"] == {"enum": ["rows", "csv", "parquet", "page"]}


def test_a_sql_answer_is_compiled_as_a_request_and_needs_approval(sources: Sources) -> None:
    store, found = _ask(sources, json.dumps(LATE))
    assert found.miss is None
    attempt = found.attempt
    assert attempt.plan is not None
    assert attempt.plan.approval_needed
    record = store.intent(attempt.intent_id)
    assert (record.origin, record.request) == ("request", "Which orders were late?")
    invocation = store.invocations[0]
    assert (invocation.outcome, invocation.intent_id, invocation.raw_answer) == (
        "intent",
        attempt.intent_id,
        None,
    )
    assert (invocation.prompt_version, invocation.latency_ms, invocation.answer_tokens) == (
        3,
        1200,
        90,
    )


def test_a_refusal_is_recorded_with_its_class(sources: Sources) -> None:
    answer = {"answer": "refuse", "reason_class": "ambiguous", "reason": "Late by how much?"}
    store, found = _ask(sources, json.dumps(answer))
    assert (found.reason_class, found.reason, found.attempt) == (
        "ambiguous",
        "Late by how much?",
        None,
    )
    assert store.invocations[0].outcome == "refuse"
    assert store.invocations[0].reason_class == "ambiguous"


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        json.dumps({"answer": "sql", "sql": "SELECT 1"}),  # no output
        json.dumps({**LATE, "output": "email"}),
        json.dumps({"answer": "refuse", "reason_class": "ambiguous", "reason": "No stop"}),
        json.dumps({"answer": "refuse", "reason_class": "ambiguous", "reason": "Bad\x1b[2J."}),
        json.dumps({**LATE, "approved": True}),
    ],
)
def test_an_answer_off_the_schema_is_invalid_json_and_kept_to_classify(
    sources: Sources, text: str
) -> None:
    store, found = _ask(sources, text)
    assert (found.miss, found.attempt) == ("invalid_json", None)
    assert store.invocations[0].raw_answer == text


def test_an_intent_that_fails_a_pass_is_invalid_ir_and_stored_refused(sources: Sources) -> None:
    text = json.dumps({**LATE, "output": "csv", "title": "../late"})
    store, found = _ask(sources, text)
    assert found.miss == "invalid_ir"
    assert [i.code for i in found.issues] == ["invalid_export_folder"]
    assert found.attempt.outcome == "refused"
    assert store.invocations[0].intent_id == found.attempt.intent_id
    assert store.invocations[0].raw_answer == text


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT order_id FROM orders WHERE abs(freight) > 1",
        "SELECT order_id FROM orders WHERE julianday() - julianday() > 1",
    ],
)
def test_a_function_outside_the_language_never_parses(sources: Sources, sql: str) -> None:
    text = json.dumps({**LATE, "sql": sql})
    _, found = _ask(sources, text)
    assert (found.miss, found.attempt) == ("invalid_ir", None)
    assert found.issues[0].code == "unsupported_expression"


@pytest.mark.parametrize(
    ("sql", "part"),
    [
        ("DELETE FROM orders", "a delete"),
        ("SELECT order_id FROM orders; DROP TABLE orders", "more than one statement"),
        ("SELECT salary FROM orders", "an unknown column"),
        ("SELECT order_id FROM orders WHERE freight > (SELECT 1)", "a subquery"),
    ],
)
def test_sql_that_does_not_fit_names_the_part_and_makes_nothing(
    sources: Sources, sql: str, part: str
) -> None:
    text = json.dumps({**LATE, "sql": sql})
    store, found = _ask(sources, text)
    assert (found.miss, found.attempt) == ("not_lifted", None)
    assert part in found.issues[0].message
    assert store.invocations[0].failure_class == f"not_lifted: {part}"
    assert store.invocations[0].raw_answer == text


def test_a_file_asked_for_is_in_the_plan(sources: Sources) -> None:
    _, found = _ask(sources, json.dumps({**LATE, "output": "csv", "title": "late_orders"}))
    assert found.attempt.plan.intent.steps[-1].folder == "late_orders"
    assert found.attempt.plan.approval_needed


def test_a_timeout_is_recorded_and_makes_nothing(sources: Sources) -> None:
    store, found = _ask(sources, None)
    assert (found.miss, found.attempt) == ("timeout", None)
    assert store.invocations[0].failure_class == "timeout"


def test_with_ollama_down_or_no_source_nothing_is_stored(sources: Sources) -> None:
    store = api.in_memory()
    with pytest.raises(ModelUnavailableError):
        api.compile_request(
            store, sources, DownModel(None), "Late orders?", source="northwind", trace_id="t"
        )
    model = FakeModel("{}")
    with pytest.raises(api.IntentRefusedError, match="unregistered_source"):
        api.compile_request(store, sources, model, "Late orders?", source="crm", trace_id="t")
    with pytest.raises(api.IntentRefusedError, match="invalid_request"):
        api.compile_request(store, sources, model, "x" * 2001, source="northwind", trace_id="t")
    assert model.prompts == []
    assert store.invocations == []  # type: ignore[attr-defined]
