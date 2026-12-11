"""The adapter for a local Ollama server (rule 8, ticket 208).

Only the standard library is used. The model is pinned by digest: the server's copy must be the
one named here, or nothing is asked. Requests go only to the configured URL, never through a
proxy. Any answer the adapter cannot use raises `ModelUnavailableError`, so the caller can go on
without a model (rule 11).
"""

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from ai import ModelReply, ModelUnavailableError, Prompt

DEFAULT_URL = "http://127.0.0.1:11434"
# No proxy, whatever HTTP_PROXY or the system settings say: a prompt holds source names, and a
# proxy would see them.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
# Chosen by the evaluations in docs/AI_ENGINEERING.md; a new pin needs a new run of each.
PINNED = {
    "qwen3:8b": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
    "gemma3:12b": "b92b218582c521ba287f38f1d6057dcd3c6cbff036f13cac97b5d861f5e58ec3",
}
DEFAULT_MODEL = "qwen3:8b"
# Above the longest answer either module's schema allows (Pipeline Autopsy's: 3 statements of 2
# sentences of at most 200 characters, about 400 tokens), so it only stops a runaway answer
# sooner; that one fails to parse. Intent Compiler's answers are longer and ask for more.
MAX_TOKENS = 512


class OllamaNarrator:
    """Asks one pinned model at temperature 0 with the prompt's schema as the response format."""

    temperature = 0.0

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        *,
        url: str = DEFAULT_URL,
        timeout_s: float = 120.0,
        pinned: dict[str, str] | None = None,
        max_tokens: int = MAX_TOKENS,
    ) -> None:
        pins = PINNED if pinned is None else pinned
        if model not in pins:
            raise ModelUnavailableError(
                f"{model} is not a pinned model; pinned: {', '.join(sorted(pins))}."
            )
        self.model = model
        self.digest = pins[model]
        self._url = url.rstrip("/")
        self._shown_url = _without_credentials(self._url)  # what error messages show
        self._timeout_s = timeout_s
        self._max_tokens = max_tokens
        self._checked = False

    def answer(self, prompt: Prompt) -> ModelReply:
        self._check_pin()
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": prompt.system},
                {"role": "user", "content": prompt.user},
            ],
            "stream": False,
            "think": False,
            "format": prompt.schema(),
            "options": {
                "temperature": self.temperature,
                "seed": 0,
                "num_predict": self._max_tokens,
            },
        }
        started = time.perf_counter()
        try:
            reply = self._call("/api/chat", body, self._timeout_s)
        except TimeoutError:
            return ModelReply(None, self.model, self.digest, _since(started))
        message = reply.get("message", {})
        if not isinstance(message, dict):
            raise ModelUnavailableError(f"Ollama at {self._shown_url} sent no message.")
        return ModelReply(
            text=str(message.get("content", "")),
            model=self.model,
            digest=self.digest,
            latency_ms=_since(started),
            prompt_tokens=_count(reply.get("prompt_eval_count")),
            response_tokens=_count(reply.get("eval_count")),
        )

    def _check_pin(self) -> None:
        if self._checked:
            return
        try:
            models = self._call("/api/tags", None, 10.0).get("models")
        except TimeoutError:
            raise ModelUnavailableError(f"Ollama at {self._shown_url} did not answer.") from None
        if not isinstance(models, list):
            raise ModelUnavailableError(f"Ollama at {self._shown_url} listed no models.")
        found = {
            m["name"]: m.get("digest")
            for m in models
            if isinstance(m, dict) and isinstance(m.get("name"), str)
        }
        if self.model not in found:
            raise ModelUnavailableError(
                f"Ollama has no {self.model}; pull it with `ollama pull {self.model}`."
            )
        if found[self.model] != self.digest:
            raise ModelUnavailableError(
                f"Ollama's {self.model} is not the pinned digest {self.digest[:12]}."
            )
        self._checked = True

    def _call(self, path: str, body: dict[str, Any] | None, timeout_s: float) -> dict[str, Any]:
        request = urllib.request.Request(  # noqa: S310 - the URL is configured, not user input
            self._url + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with _OPENER.open(request, timeout=timeout_s) as response:
                loaded = json.loads(response.read())
        except urllib.error.HTTPError as error:
            raise ModelUnavailableError(f"Ollama answered HTTP {error.code}.") from None
        except urllib.error.URLError as error:
            if isinstance(error.reason, TimeoutError):
                raise TimeoutError from None
            raise ModelUnavailableError(
                f"Ollama is not reachable at {self._shown_url}; start it, or skip narration."
            ) from None
        except TimeoutError:
            raise
        except (OSError, http.client.HTTPException):  # the connection dropped mid-answer
            raise ModelUnavailableError(
                f"Ollama at {self._shown_url} closed the connection."
            ) from None
        except ValueError:  # not JSON, or not UTF-8
            raise ModelUnavailableError(f"Ollama at {self._shown_url} sent no JSON.") from None
        if not isinstance(loaded, dict):
            raise ModelUnavailableError(f"Ollama at {self._shown_url} sent no JSON object.")
        return loaded


def _since(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def _count(value: object) -> int | None:
    """A token count, if the server sent one."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _without_credentials(url: str) -> str:
    """The URL without any `user:password@`, so no error message prints a secret."""
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(parts._replace(netloc=parts.netloc.rpartition("@")[2]))
