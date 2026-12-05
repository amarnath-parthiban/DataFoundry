"""The shared checks on quoted numbers and sentences, and the Ollama adapter against a stand-in
server on a free local port. No model is called."""

import json
import re
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ai import SENTENCE, ModelUnavailableError, matches, numbers_in, quoted_numbers, shown
from ai.ollama import OllamaNarrator


@given(
    value=st.floats(min_value=-1e6, max_value=1e6, allow_nan=False),
    decimals=st.integers(min_value=0, max_value=2),
)
def test_any_evidence_number_quoted_at_fewer_decimals_matches(value: float, decimals: int) -> None:
    as_shown = round(value, 2)  # as the prompt shows it
    quoted = f"{abs(round(as_shown, decimals)):.{decimals}f}"

    assert matches(quoted, False, (as_shown,))
    assert not matches(f"{abs(as_shown) + 1.5:.1f}", False, (as_shown,))


def test_numbers_glued_to_names_are_not_numbers_and_percentages_are_marked() -> None:
    assert quoted_numbers("e12 and v1.2 rose by 1,204 rows, or 45%.") == [
        ("1204", False),
        ("45", True),
    ]
    assert numbers_in('{"score": 0.91, "runs": 7}') == (0.91, 7.0)
    assert matches("91", True, (0.91,))
    assert (shown(3.0), shown(0.123), shown(None)) == (3, 0.12, None)


def test_a_sentence_ends_with_a_stop_and_holds_no_control_character() -> None:
    assert re.fullmatch(SENTENCE, 'It said "done."')
    assert not re.fullmatch(SENTENCE, "It was cut off at the")
    assert not re.fullmatch(SENTENCE, "Two\nlines.")


@dataclass(frozen=True)
class _Prompt:
    system: str = "Answer with JSON."
    user: str = "Evidence: {}"

    def schema(self) -> dict[str, Any]:
        return {"type": "object"}


class _Ollama(BaseHTTPRequestHandler):
    reply: ClassVar[dict[str, Any]] = {}
    digest = "d1"
    bodies: ClassVar[list[dict[str, Any]]] = []

    def do_GET(self) -> None:
        self._send({"models": [{"name": "qwen3:8b", "digest": type(self).digest}]})

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        type(self).bodies.append(json.loads(self.rfile.read(length)))
        self._send(type(self).reply)

    def _send(self, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def ollama() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), _Ollama)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


def test_the_adapter_asks_the_pinned_model_at_temperature_0(ollama: str) -> None:
    _Ollama.digest = "d1"
    _Ollama.reply = {"message": {"content": "{}"}, "prompt_eval_count": 9, "eval_count": 3}
    _Ollama.bodies = []
    prompt = _Prompt()

    reply = OllamaNarrator("qwen3:8b", url=ollama, pinned={"qwen3:8b": "d1"}).answer(prompt)

    assert (reply.text, reply.digest, reply.prompt_tokens, reply.response_tokens) == (
        "{}",
        "d1",
        9,
        3,
    )
    (body,) = _Ollama.bodies
    assert (body["options"]["temperature"], body["think"], body["stream"]) == (0.0, False, False)
    assert body["format"] == prompt.schema()
    assert [m["content"] for m in body["messages"]] == [prompt.system, prompt.user]


def test_the_adapter_refuses_an_unpinned_or_changed_model_and_a_dead_server(ollama: str) -> None:
    _Ollama.digest = "changed"
    with pytest.raises(ModelUnavailableError, match="not a pinned model"):
        OllamaNarrator("llama3:70b", url=ollama, pinned={"qwen3:8b": "d1"})
    with pytest.raises(ModelUnavailableError, match="pinned digest"):
        OllamaNarrator("qwen3:8b", url=ollama, pinned={"qwen3:8b": "d1"}).answer(_Prompt())
    with pytest.raises(ModelUnavailableError, match="not reachable"):
        OllamaNarrator("qwen3:8b", url="http://127.0.0.1:9", pinned={"qwen3:8b": "d1"}).answer(
            _Prompt()
        )
