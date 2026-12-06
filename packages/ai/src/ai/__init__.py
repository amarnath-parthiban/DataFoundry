"""What DataFoundry's modules share to ask a local language model and check its answer (ADR 0014,
`docs/AI_ENGINEERING.md`).

The model never decides anything. Each module builds its own prompt from Evidence it already
holds and keeps an answer only if it passes that module's checks. This package holds what those
checks have in common, the reply and error types, and in `ai.ollama` the adapter for a local
Ollama server. It imports only the standard library.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

__all__ = [
    "SENTENCE",
    "ModelReply",
    "ModelUnavailableError",
    "Prompt",
    "matches",
    "numbers_in",
    "quoted_numbers",
    "shown",
]

# One sentence, with no control characters: the text is printed to terminals, where escapes
# could act. Nor zero-width or bidirectional marks (U+200B-U+200F, U+202A-U+202E,
# U+2066-U+2069), which hide or reorder what a reader sees. It must end a sentence, so a
# sentence cut off at a length cap is rejected.
SENTENCE = r"^[^\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]*[.!?][\"')]*$"


@dataclass(frozen=True)
class ModelReply:
    """A model's raw answer and what it cost."""

    text: str | None  # None on a timeout
    model: str
    digest: str
    latency_ms: int
    prompt_tokens: int | None = None
    response_tokens: int | None = None


class ModelUnavailableError(RuntimeError):
    """The model server cannot be reached, or the model is not the pinned one."""


class Prompt(Protocol):
    """What a model is asked, and the JSON schema its answer must follow."""

    @property
    def system(self) -> str: ...

    @property
    def user(self) -> str: ...

    def schema(self) -> dict[str, Any]: ...


# A number not glued to a word or a dot: "e12" and "v1.2" are names, not numbers.
_NUMBER = re.compile(r"(?<![\w.])-?(\d+(?:\.\d+)?)(%?)")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")


def quoted_numbers(text: str) -> list[tuple[str, bool]]:
    """Each number written in `text`, as written, and whether it is a percentage."""
    return [(m.group(1), m.group(2) == "%") for m in _NUMBER.finditer(_THOUSANDS.sub("", text))]


def numbers_in(text: str) -> tuple[float, ...]:
    """The numbers written in `text`, such as a prompt's Evidence: what an answer may quote."""
    return tuple(float(quoted) for quoted, _ in quoted_numbers(text))


def matches(quoted: str, percent: bool, allowed: Sequence[float]) -> bool:
    """The quoted number is an allowed one, rounded to as many decimals as it is written with
    (and times 100 if it is a percentage). Signs are ignored: "dropped 7.1" quotes -7.1."""
    decimals = len(quoted.partition(".")[2])
    value = float(quoted)
    scale = 100.0 if percent else 1.0
    return any(abs(round(abs(v) * scale, decimals) - value) < 1e-9 for v in allowed)


def shown(value: float | None) -> float | int | None:
    """A number as a prompt shows it: a whole number as an integer, any other rounded to 2
    decimals."""
    if value is None:
        return None
    return int(value) if float(value).is_integer() else round(value, 2)
