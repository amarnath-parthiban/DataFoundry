"""The shared checks on quoted numbers and sentences, and the Ollama adapter against a stand-in
server on a free local port. No model is called."""

import importlib
import json
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ai import SENTENCE, ModelUnavailableError, matches, numbers_in, quoted_numbers, shown
from ai import ollama as ollama_adapter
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
    for hidden in ("\u200b", "\u200f", "\u202a", "\u202e", "\u2066", "\u2069"):
        assert not re.fullmatch(SENTENCE, f"It{hidden} fits."), hex(ord(hidden))
    assert re.fullmatch(SENTENCE, "It fits \u2013 mostly.")  # a dash is not hidden


@dataclass(frozen=True)
class _Prompt:
    system: str = "Answer with JSON."
    user: str = "Evidence: {}"

    def schema(self) -> dict[str, Any]:
        return {"type": "object"}


class _Ollama(BaseHTTPRequestHandler):
    reply: ClassVar[Any] = {}
    digest = "d1"
    bodies: ClassVar[list[dict[str, Any]]] = []
    raw: ClassVar[bytes | None] = None  # a whole HTTP response to /api/chat, sent as it is

    def do_GET(self) -> None:
        self._send({"models": [{"name": "qwen3:8b", "digest": type(self).digest}]})

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        type(self).bodies.append(json.loads(self.rfile.read(length)))
        raw = type(self).raw
        if raw is None:
            self._send(type(self).reply)
        else:
            self.wfile.write(raw)

    def _send(self, body: Any) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def ollama() -> Iterator[str]:
    _Ollama.digest, _Ollama.raw, _Ollama.bodies = "d1", None, []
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


def _http(body: bytes, length: int | None = None) -> bytes:
    size = len(body) if length is None else length
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (size, body)


@pytest.mark.parametrize(
    "raw",
    [
        _http(b"not json"),
        _http(b"\xff\xfe"),  # not UTF-8
        _http(b"[]"),  # JSON, but not an object
        _http(b'{"message": 7}'),
        _http(b"{}", length=99),  # cut off: http.client.IncompleteRead
        b"not HTTP\r\n\r\n",  # http.client.BadStatusLine
    ],
)
def test_an_answer_the_adapter_cannot_read_means_the_model_is_unavailable(
    ollama: str, raw: bytes
) -> None:
    # The caller goes on without a model only on ModelUnavailableError (rule 11).
    _Ollama.raw = raw
    with pytest.raises(ModelUnavailableError):
        OllamaNarrator("qwen3:8b", url=ollama, pinned={"qwen3:8b": "d1"}).answer(_Prompt())


def test_a_token_count_that_is_not_a_number_is_left_out(ollama: str) -> None:
    _Ollama.reply = {"message": {"content": "{}"}, "prompt_eval_count": "9", "eval_count": True}
    reply = OllamaNarrator("qwen3:8b", url=ollama, pinned={"qwen3:8b": "d1"}).answer(_Prompt())

    assert (reply.text, reply.prompt_tokens, reply.response_tokens) == ("{}", None, None)


def test_the_adapter_never_goes_through_a_proxy(
    ollama: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")  # nothing listens there
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    adapter = importlib.reload(ollama_adapter)  # its opener is built under this environment
    _Ollama.reply = {"message": {"content": "{}"}}

    reply = adapter.OllamaNarrator("qwen3:8b", url=ollama, pinned={"qwen3:8b": "d1"}).answer(
        _Prompt()
    )

    assert reply.text == "{}"  # through a proxy, the request would have found nothing


def test_no_error_message_shows_the_urls_password(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(request: urllib.request.Request, timeout: float) -> None:
        raise urllib.error.URLError(ConnectionRefusedError())

    monkeypatch.setattr(ollama_adapter._OPENER, "open", refuse)
    narrator = OllamaNarrator(
        "qwen3:8b", url="http://me:secret@127.0.0.1:9", pinned={"qwen3:8b": "d1"}
    )
    with pytest.raises(ModelUnavailableError) as raised:
        narrator.answer(_Prompt())

    assert "http://127.0.0.1:9" in str(raised.value)
    assert "secret" not in str(raised.value)
