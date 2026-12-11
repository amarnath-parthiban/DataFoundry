"""Ticket 405's front end with a fake model: what it is shown, what it may answer, and how each
answer is checked and recorded. No Ollama."""

import json
from dataclasses import dataclass, field
from typing import Any

import pytest

from ai import ModelReply, ModelUnavailableError, Prompt
from intent_compiler import api
from intent_compiler.application.ports import Sources
from intent_compiler.application.request import MAX_ANSWER_STEPS, RequestPrompt

LATE = {
    "source": "northwind",
    "steps": [
        {"name": "orders", "op": "read", "table": "public.orders"},
        {
            "name": "late",
            "op": "filter",
            "input": "orders",
            "where": "shipped_date > required_date",
        },
        {"name": "shown", "op": "select", "input": "late", "columns": ["order_id", "ship_country"]},
    ],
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
    schema = prompt.schema()
    intent = schema["anyOf"][0]["properties"]["intent"]
    read = intent["properties"]["steps"]["items"]["anyOf"][0]
    assert read["properties"]["table"] == {
        "enum": ["public.customers", "public.order_details", "public.orders"]
    }
    assert intent["properties"]["source"] == {"enum": ["northwind"]}
    assert intent["properties"]["steps"]["maxItems"] == MAX_ANSWER_STEPS
    assert len(intent["properties"]["steps"]["items"]["anyOf"]) == 13


def test_an_intent_answer_is_compiled_as_a_request_and_needs_approval(sources: Sources) -> None:
    store, found = _ask(sources, json.dumps({"answer": "intent", "intent": LATE}))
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
        1,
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
        json.dumps({"answer": "sql", "sql": "DELETE FROM orders"}),
        json.dumps({"answer": "refuse", "reason_class": "ambiguous", "reason": "No stop"}),
        json.dumps({"answer": "refuse", "reason_class": "ambiguous", "reason": "Bad\x1b[2J."}),
        json.dumps({"answer": "intent", "intent": LATE, "approved": True}),
    ],
)
def test_an_answer_off_the_schema_is_invalid_json_and_kept_to_classify(
    sources: Sources, text: str
) -> None:
    store, found = _ask(sources, text)
    assert (found.miss, found.attempt) == ("invalid_json", None)
    assert store.invocations[0].raw_answer == text


def test_an_intent_that_fails_a_pass_is_invalid_ir_and_stored_refused(sources: Sources) -> None:
    steps: list[dict[str, Any]] = [{"name": "orders", "op": "read", "table": "public.orders"}]
    steps.append({"name": "kept", "op": "select", "input": "orders", "columns": ["salary"]})
    text = json.dumps({"answer": "intent", "intent": {"source": "northwind", "steps": steps}})
    store, found = _ask(sources, text)
    assert found.miss == "invalid_ir"
    assert [i.code for i in found.issues] == ["unknown_column"]
    assert found.attempt.outcome == "refused"
    assert store.invocations[0].intent_id == found.attempt.intent_id
    assert store.invocations[0].raw_answer == text


def test_sql_in_an_expression_never_parses(sources: Sources) -> None:
    steps = [
        {"name": "orders", "op": "read", "table": "public.orders"},
        {"name": "f", "op": "filter", "input": "orders", "where": "1 = (SELECT 1)"},
    ]
    text = json.dumps({"answer": "intent", "intent": {"source": "northwind", "steps": steps}})
    _, found = _ask(sources, text)
    assert (found.miss, found.attempt) == ("invalid_ir", None)
    assert found.issues[0].code == "unsupported_expression"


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
