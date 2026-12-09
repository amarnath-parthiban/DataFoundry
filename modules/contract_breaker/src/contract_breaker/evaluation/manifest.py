"""Ticket 308's versioned defect catalogue, `defects.json`, as typed records."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MANIFEST_PATH = Path(__file__).with_name("defects.json")


class Defect(BaseModel):
    # Written and read as the manifest's `class`.
    model_config = ConfigDict(frozen=True, serialize_by_alias=True, validate_by_name=True)

    id: str
    split: Literal["development", "holdout", "known_miss"]
    # Ticket 303's six classes; a known miss is outside them.
    class_: Literal[
        "server_error",
        "response_schema",
        "undocumented_response",
        "input_validation",
        "stateful",
        "own_check",
        "business_rule",
        "specific_value",
        "authorization",
    ] = Field(alias="class")
    operation: str  # method and path template
    check: str | None  # the check expected to name it; None when no check could
    injection: str
    baseline_expected: bool  # plain `st run` with its defaults is expected to find it
    shortest_steps: int  # requests in the shortest reproduction, the failing one included
    source: str  # a key of the manifest's sources


class Manifest(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: int
    written: str
    notes: str
    sources: dict[str, str]
    defects: tuple[Defect, ...]


def load_manifest() -> Manifest:
    return Manifest.model_validate(json.loads(MANIFEST_PATH.read_text(encoding="utf-8")))
