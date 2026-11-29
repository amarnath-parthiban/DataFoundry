"""Verdicts: a person's accept or reject on a claim (GLOSSARY.md, ticket 010).

A Verdict is its own append-only record and never changes the claim or its score. The latest
Verdict on a subject counts, and later claims in the same DataSource with the same
`subject_key` show it.
"""

from collections.abc import Iterable
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

VERDICT_SCHEMA_VERSION: Literal[1] = 1

Decision = Literal["accept", "reject"]


class Verdict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = VERDICT_SCHEMA_VERSION
    id: UUID
    # The claim it was made on, that claim's run and DataSource, and its subject.
    claim_id: UUID
    run_id: UUID
    data_source_id: UUID
    subject_key: str
    decision: Decision
    note: str | None = Field(default=None, max_length=2000)
    decided_by: str = Field(min_length=1)
    decided_at: datetime


def latest_by_subject(verdicts: Iterable[Verdict]) -> dict[str, Verdict]:
    """The Verdict that counts for each subject: the one decided last (ties: highest ID)."""
    latest: dict[str, Verdict] = {}
    for verdict in verdicts:
        current = latest.get(verdict.subject_key)
        if current is None or (verdict.decided_at, verdict.id.int) > (
            current.decided_at,
            current.id.int,
        ):
            latest[verdict.subject_key] = verdict
    return latest
