"""The prompt for a Narration of why a Relationship was selected, and the checks its answer must
pass before it is kept (ticket 018, rule 4).

The model sees only the claim: its tables and columns, its confidence, its strongest features
with their push on the score, its strongest rivals and its observed counts. Evidence holds
statistics only, so no row value reaches the prompt. The answer is rejected if it does not parse
into two short sentences, quotes a number the claim does not hold, or writes a name (a word with
an underscore or an inner capital, such as `l_orderkey` or `InvoiceLine`) the claim does not
hold. The claim never changes.
"""

import json
import re
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ai import SENTENCE, matches, numbers_in, quoted_numbers, shown
from schema_archaeologist.domain.claims import InferredRelationship

PROMPT_VERSION = "1"
_FEATURES = 5  # strongest by the size of their push
_RIVALS = 2  # strongest by confidence
MAX_SENTENCE = 200  # characters per sentence field; the schema caps it too

NarrationFailure = Literal["invalid_json", "number_mismatch", "unknown_name", "timeout"]

SYSTEM = """\
You explain why a schema inference tool selected one Relationship: a column (or columns) of one
table that refers to a Key of another table, like a foreign key. A statistical model has already
scored and selected it; that decision is final. Never question or change it.

The evidence lists the model's strongest features. "value" is the feature, "push" how far it
moved the score: positive towards selecting the Relationship, negative away from it. The
features mean:
- containment: the share of the dependent values found in the referenced Key.
- name_similarity: how alike the dependent and referenced column names are.
- names_referenced_table: how much of the referenced table's name the column names spell out.
- key_coverage: how many of the referenced rows the dependent values cover.
- range_fit: how much of the dependent value range lies inside the referenced range.
- length_difference: how much the values' mean lengths differ.
- table_size_ratio: how much larger the dependent table is than the referenced one.
- dependent_uniqueness: how unique the dependent values are; a reference usually repeats.
- exact_type_match: whether the column types are the same.
- dependent_is_key: whether the dependent columns are a Key themselves.
- self_reference: whether the table refers to itself.
- most_specific: whether the referenced table is the most specific one the name fits.
Rivals are other Keys the same columns could have referred to, with their confidence and the
feature they lost most on.

Write in English, for a data engineer. Write two short plain sentences, each at most 25 words
and ending with a full stop: "reason" says which evidence most supports the Relationship,
naming at most two features; "contrast" says why it beat its strongest rival, or, if it has
none, what counted against it.

Quote numbers only exactly as they appear in the evidence. Do not compute new numbers: no
differences, ratios or percentages. Write table, column and feature names exactly as they
appear in the evidence. Answer with JSON only.

The shape and length of a good answer, for a made-up Relationship:
{"reason": "The order_id values are all found in orders, and the column name spells out the
table it refers to.", "contrast": "Its rival, payments (payment_id), had a confidence of 0.02
and lost most on name_similarity."}"""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Answer(_Frozen):
    """The JSON the model must answer with; its schema is sent as the response format."""

    reason: str = Field(min_length=1, max_length=MAX_SENTENCE, pattern=SENTENCE)
    contrast: str = Field(min_length=1, max_length=MAX_SENTENCE, pattern=SENTENCE)

    @property
    def text(self) -> str:
        return f"{self.reason} {self.contrast}"


class ClaimNarration(_Frozen):
    """One claim's Narration as checked: its text only when it passed every check. A rejected
    one keeps its failure class and a detail that names the number or name at fault, never
    the model's text."""

    claim_id: UUID
    valid: bool
    text: str | None = None
    failure: NarrationFailure | None = None
    detail: str | None = None
    latency_ms: int
    prompt_tokens: int | None = None
    response_tokens: int | None = None


class RunNarration(_Frozen):
    """The Narrations of a run's Relationships, and the model and prompt that wrote them."""

    model: str
    model_digest: str
    prompt_version: str
    temperature: float
    claims: tuple[ClaimNarration, ...]


@dataclass(frozen=True)
class NarrationPrompt:
    """What is sent to the model, and what its answer is checked against."""

    version: str
    system: str
    user: str
    claim_id: UUID
    numbers: tuple[float, ...]  # what the answer may quote
    names: frozenset[str]  # what the answer may name

    def schema(self) -> dict[str, Any]:
        sentence = {"type": "string", "minLength": 1, "maxLength": MAX_SENTENCE}
        return {
            "type": "object",
            "properties": {"reason": sentence, "contrast": sentence},
            "required": ["reason", "contrast"],
            "additionalProperties": False,
        }


@dataclass(frozen=True)
class NarrationCheck:
    """A checked answer: valid with its text, or rejected with a failure class."""

    text: str | None
    failure: NarrationFailure | None = None
    detail: str | None = None

    @property
    def valid(self) -> bool:
        return self.failure is None


def build_prompt(relationship: InferredRelationship) -> NarrationPrompt:
    evidence = relationship.evidence
    pushes = sorted(evidence.contributions.items(), key=lambda item: (-abs(item[1]), item[0]))
    block: dict[str, Any] = {
        "dependent_table": relationship.dependent_asset,
        "dependent_columns": list(relationship.dependent_columns),
        "referenced_table": relationship.referenced_asset,
        "referenced_columns": list(relationship.referenced_columns),
        "confidence": shown(relationship.confidence),
        "matches_a_declared_constraint": relationship.matches_declared,
        "strongest_features": [
            {"feature": name, "value": shown(evidence.features.get(name)), "push": shown(push)}
            for name, push in pushes[:_FEATURES]
        ],
        "rivals": [
            {
                "relationship": rival.subject,
                "confidence": shown(rival.confidence),
                "lost_most_on": rival.lost_on,
            }
            for rival in sorted(evidence.rivals, key=lambda r: -r.confidence)[:_RIVALS]
        ],
    }
    if evidence.observations:
        block["observed"] = {name: shown(value) for name, value in evidence.observations.items()}
    shown_block = json.dumps(block, indent=1)
    return NarrationPrompt(
        version=PROMPT_VERSION,
        system=SYSTEM,
        user=f"Explain why this Relationship was selected.\n\nEvidence:\n{shown_block}",
        claim_id=relationship.id,
        numbers=numbers_in(shown_block),
        names=frozenset(_WORD.findall(shown_block)),
    )


def check(prompt: NarrationPrompt, response: str | None) -> NarrationCheck:
    """Check a model's answer against the prompt it was given; None means it timed out."""
    if response is None:
        return NarrationCheck(None, "timeout", "the model did not answer in time")
    try:
        answer = Answer.model_validate_json(response)
    except ValidationError as error:
        first = error.errors()[0]  # where and what kind, never the model's text
        loc = first["loc"]
        # An extra field's loc is a key the model wrote: name only the fields we defined.
        where = str(loc[0]) if loc and loc[0] in Answer.model_fields else "answer"
        return NarrationCheck(None, "invalid_json", f"{first['type']} at {where}")
    text = answer.text
    for quoted, percent in quoted_numbers(text):
        if not matches(quoted, percent, prompt.numbers):
            return NarrationCheck(
                None,
                "number_mismatch",
                f"quotes {quoted}{'%' if percent else ''}, not in its Evidence",
            )
    for word in _WORD.findall(text):
        if _looks_like_a_name(word) and word not in prompt.names:
            return NarrationCheck(None, "unknown_name", f"names {word}, not in its Evidence")
    return NarrationCheck(text)


_WORD = re.compile(r"[A-Za-z0-9_]+")
_INNER_CAPITAL = re.compile(r"[a-z][A-Z]")


def _looks_like_a_name(word: str) -> bool:
    """An identifier, not an English word: it has an underscore or an inner capital. A plain
    word such as `Track` or `orders` cannot be told from prose, so it is not checked."""
    return "_" in word or _INNER_CAPITAL.search(word) is not None
