"""The prompt for a Narration of an Investigation's top Suspects, and the checks its answer must
pass before it is kept as valid (ticket 208, rule 4).

The model sees only the top Suspects' Evidence, never row values: events are named by short
aliases ("e1"), absolute times and ids are left out, and numbers are rounded as shown. Its
answer is rejected if it does not parse into one statement per Suspect, names another leading
cause than the ranker's top Suspect, cites an event that is not that Suspect's, or quotes a
number its Suspect's Evidence does not hold. The ranking never changes.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pipeline_autopsy.reconstruction.workflow import NodeId
from pipeline_autopsy.root_cause.ranking import Suspect

PROMPT_VERSION = "2"
TOP = 3
_OBSERVATIONS = 3  # per Suspect, strongest first
MAX_SENTENCE = 200  # characters per sentence field; the schema caps it too, so it cannot run on
# One sentence, with no control characters: the text is printed to terminals, where escapes
# could act. It must end a sentence, so a sentence cut off at MAX_SENTENCE is rejected.
_SENTENCE = r"^[^\x00-\x1f\x7f-\x9f]*[.!?][\"')]*$"

NarrationFailure = Literal[
    "invalid_json", "unknown_citation", "number_mismatch", "contradicts_ranking", "timeout"
]

SYSTEM = """\
You explain the result of a root-cause investigation of a failed data pipeline run.
A deterministic ranker has already ranked the Suspects; its ranking is final. Never re-rank.

Write in English. Write exactly one statement per Suspect in the evidence, in rank order. In
"events", cite the event aliases (such as "e3") that support it, taken only from that Suspect's
own "events" list. Then write two short plain sentences, each at most 20 words and ending with
a full stop: "finding" says what deviated most from the healthy runs, mentioning at most two
observations; "consequence" says how it may relate to the failure. Do not repeat yourself.

Quote numbers only exactly as they appear in that Suspect's evidence. Do not compute new
numbers: no differences, ratios or percentages. Do not mention times, dates or ids.

Set "leading_cause" to the node of the rank 1 Suspect. Answer with JSON only.

The shape and length of a good statement, for a made-up Suspect:
{"suspect": "job:load_orders", "events": ["e7"], "finding": "Its output row count fell to 10
against a healthy median of 50.", "consequence": "The jobs that read its output got too few
rows."}"""


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AnswerStatement(_Strict):
    """Citations first and two short sentences joined afterwards (ticket 213): a model that
    has already cited has no list left to write into its prose, and a short field ends sooner."""

    suspect: NodeId
    events: tuple[str, ...] = Field(min_length=1)
    finding: str = Field(min_length=1, max_length=MAX_SENTENCE, pattern=_SENTENCE)
    consequence: str = Field(min_length=1, max_length=MAX_SENTENCE, pattern=_SENTENCE)

    @property
    def text(self) -> str:
        return f"{self.finding} {self.consequence}"


class Answer(_Strict):
    """The JSON the model must answer with; its schema is sent as the response format."""

    leading_cause: NodeId
    statements: tuple[AnswerStatement, ...] = Field(min_length=1)


class NarrationStatement(_Strict):
    """One validated statement about one Suspect, citing its ExecutionEvents."""

    suspect: NodeId
    text: str
    event_ids: tuple[UUID, ...] = Field(min_length=1)


@dataclass(frozen=True)
class NarrationPrompt:
    """What is sent to the model, and what its answer is checked against."""

    version: str
    system: str
    user: str
    top: tuple[NodeId, ...]  # rank order
    aliases: dict[str, UUID]  # "e1" -> ExecutionEvent id
    cited: dict[NodeId, frozenset[str]]  # the aliases each Suspect may cite
    numbers: dict[NodeId, tuple[float, ...]]  # the numbers each Suspect's statement may quote

    def schema(self) -> dict[str, Any]:
        """The Answer schema narrowed to this prompt: one statement per top Suspect, naming
        only top Suspects and known aliases. A model that honours it can still contradict the
        ranking, cite another Suspect's event or misquote a number; `check` catches those."""
        nodes = list(self.top)
        sentence = {"type": "string", "minLength": 1, "maxLength": MAX_SENTENCE}
        statement = {
            "type": "object",
            "properties": {  # in this order: the model writes them in it
                "suspect": {"type": "string", "enum": nodes},
                "events": {
                    "type": "array",
                    "items": {"type": "string", "enum": sorted(self.aliases)},
                    "minItems": 1,
                },
                "finding": sentence,
                "consequence": sentence,
            },
            "required": ["suspect", "events", "finding", "consequence"],
            "additionalProperties": False,
        }
        return {
            "type": "object",
            "properties": {
                "leading_cause": {"type": "string", "enum": nodes},
                "statements": {
                    "type": "array",
                    "items": statement,
                    "minItems": len(nodes),
                    "maxItems": len(nodes),
                },
            },
            "required": ["leading_cause", "statements"],
            "additionalProperties": False,
        }


@dataclass(frozen=True)
class NarrationCheck:
    """A checked answer: valid with its statements, or rejected with a failure class."""

    statements: tuple[NarrationStatement, ...]
    failure: NarrationFailure | None = None
    detail: str | None = None
    leading_cause: NodeId | None = None  # as answered, when the answer parsed

    @property
    def valid(self) -> bool:
        return self.failure is None

    @property
    def rejection_reason(self) -> str | None:
        return None if self.failure is None else f"{self.failure}: {self.detail}"


def build_prompt(counted: Sequence[Suspect], *, healthy_runs: int) -> NarrationPrompt:
    """The prompt for the top Suspects of `counted`, those at or above the threshold."""
    top = list(counted[:TOP])
    if not top:
        raise ValueError("No Suspect is at or above the threshold; there is nothing to narrate.")
    aliases: dict[UUID, str] = {}

    def alias(event_id: UUID) -> str:
        return aliases.setdefault(event_id, f"e{len(aliases) + 1}")

    blocks = []
    cited: dict[NodeId, frozenset[str]] = {}
    numbers: dict[NodeId, tuple[float, ...]] = {}
    header = {"healthy_runs_compared": healthy_runs}
    for suspect in top:
        observations = [
            _without_none(
                {
                    "metric": o.metric,
                    "subject": o.subject,
                    "observed": _number(o.observed),
                    "healthy_median": _number(o.healthy_median),
                    "robust_z": _number(o.deviation),
                    "score": _number(o.score),
                    "detail": o.detail,
                    "events": [alias(i) for i in o.event_ids],
                }
            )
            for o in suspect.evidence.observations[:_OBSERVATIONS]
        ]
        own = [alias(i) for i in suspect.evidence.event_ids]
        block = _without_none(
            {
                "rank": suspect.rank,
                "node": suspect.node,
                "failure_class": suspect.failure_class,
                "score": _number(suspect.score),
                "explained_by_earlier_upstream": list(suspect.evidence.explained_by) or None,
                "upstream_jobs": [
                    {"node": u.node, "state": u.state} for u in suspect.evidence.upstream
                ]
                or None,
                "observations": observations,
                "events": own,
            }
        )
        blocks.append(block)
        cited[suspect.node] = frozenset(own) | {a for o in observations for a in o["events"]}
        numbers[suspect.node] = _numbers_in(json.dumps(block)) + _numbers_in(json.dumps(header))
    order = ", ".join(s.node for s in top)
    user = (
        f"Write {len(top)} statements, one for each of these Suspects in this order: {order}.\n\n"
        "Evidence:\n" + json.dumps({**header, "suspects": blocks}, indent=1)
    )
    return NarrationPrompt(
        version=PROMPT_VERSION,
        system=SYSTEM,
        user=user,
        top=tuple(s.node for s in top),
        aliases={name: event_id for event_id, name in aliases.items()},
        cited=cited,
        numbers=numbers,
    )


def check(prompt: NarrationPrompt, response: str | None) -> NarrationCheck:
    """Check a model's answer against the prompt it was given; None means it timed out."""
    if response is None:
        return NarrationCheck((), "timeout", "the model did not answer in time")
    try:
        answer = Answer.model_validate_json(response)
    except ValidationError as error:
        first = error.errors()[0]  # where and what kind, never the model's text
        where = ".".join(str(part) for part in first["loc"]) or "answer"
        return NarrationCheck((), "invalid_json", f"{first['type']} at {where}")
    leading = answer.leading_cause

    def rejected(failure: NarrationFailure, detail: str) -> NarrationCheck:
        return NarrationCheck((), failure, detail, leading)

    if leading != prompt.top[0]:
        return rejected("contradicts_ranking", f"leading cause is not the rank 1 {prompt.top[0]}")
    suspects = [statement.suspect for statement in answer.statements]
    unknown = [s for s in suspects if s not in prompt.top]
    if unknown:
        return rejected("unknown_citation", f"cites {unknown[0]}, not a top Suspect")
    if sorted(suspects) != sorted(prompt.top):
        return rejected("invalid_json", "not one statement per top Suspect")
    statements = []
    by_rank = sorted(answer.statements, key=lambda s: prompt.top.index(s.suspect))
    for statement in by_rank:
        foreign = [e for e in statement.events if e not in prompt.cited[statement.suspect]]
        if foreign:
            return rejected("unknown_citation", f"{statement.suspect} cites {foreign[0]}")
        allowed = prompt.numbers[statement.suspect]
        for quoted, percent in _quoted(statement.text):
            if not _matches(quoted, percent, allowed):
                return rejected(
                    "number_mismatch",
                    f"{statement.suspect} quotes {quoted}{'%' if percent else ''},"
                    " not in its Evidence",
                )
        statements.append(
            NarrationStatement(
                suspect=statement.suspect,
                text=statement.text,
                event_ids=tuple(dict.fromkeys(prompt.aliases[e] for e in statement.events)),
            )
        )
    return NarrationCheck(tuple(statements), leading_cause=leading)


# A number not glued to a word or a dot: "e12" and "v1.2" are names, not numbers.
_NUMBER = re.compile(r"(?<![\w.])-?(\d+(?:\.\d+)?)(%?)")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")


def _quoted(text: str) -> list[tuple[str, bool]]:
    return [(m.group(1), m.group(2) == "%") for m in _NUMBER.finditer(_THOUSANDS.sub("", text))]


def _numbers_in(text: str) -> tuple[float, ...]:
    return tuple(float(quoted) for quoted, _ in _quoted(text))


def _matches(quoted: str, percent: bool, allowed: Sequence[float]) -> bool:
    """The quoted number is an allowed one, rounded to as many decimals as it is written with
    (and times 100 if it is a percentage). Signs are ignored: "dropped 7.1" quotes -7.1."""
    decimals = len(quoted.partition(".")[2])
    value = float(quoted)
    scale = 100.0 if percent else 1.0
    return any(abs(round(abs(v) * scale, decimals) - value) < 1e-9 for v in allowed)


def _number(value: float | None) -> float | int | None:
    if value is None:
        return None
    return int(value) if float(value).is_integer() else round(value, 2)


def _without_none(values: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}
