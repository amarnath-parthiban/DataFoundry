"""The front end's model: a pinned local Ollama model through `packages/ai` (ADR 0014)."""

from ai.ollama import DEFAULT_MODEL, DEFAULT_URL, OllamaNarrator

# An answer of MAX_ANSWER_STEPS Steps runs to about 1,000 tokens; past this cap it is cut off
# and fails to parse, as a runaway answer should.
MAX_ANSWER_TOKENS = 2048
TIMEOUT_S = 60.0


def request_model(
    model: str = DEFAULT_MODEL, *, url: str | None = None, timeout_s: float = TIMEOUT_S
) -> OllamaNarrator:
    """`model` on the Ollama server at `url`, checked against its pinned digest on first use."""
    return OllamaNarrator(
        model, url=url or DEFAULT_URL, timeout_s=timeout_s, max_tokens=MAX_ANSWER_TOKENS
    )
