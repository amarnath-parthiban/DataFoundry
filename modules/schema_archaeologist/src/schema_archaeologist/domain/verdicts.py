"""Verdicts: a person's accept or reject on a claim (GLOSSARY.md, tickets 010 and 017).

A Verdict is its own append-only record and never changes the stored claim. The latest Verdict
on a subject counts, and later claims in the same DataSource with the same `subject_key` show
it. In later runs of that DataSource, a candidate whose latest Verdict is a reject is lowered
just below its kind's selection threshold, so it is not selected again. The scoring model never
sees a Verdict.
"""

import math
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from schema_archaeologist.domain.candidates import KeyCandidate
from schema_archaeologist.domain.claims import (
    Claim,
    InferredKey,
    InferredRelationship,
    key_subject_key,
    relationship_subject_key,
)
from schema_archaeologist.domain.profiles import InclusionCandidate
from schema_archaeologist.domain.scoring import ScoredKey, ScoredRelationship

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


def _later(verdict: Verdict, current: Verdict | None) -> bool:
    """Whether `verdict` counts over `current`: decided later (ties: highest ID)."""
    return current is None or (verdict.decided_at, verdict.id.int) > (
        current.decided_at,
        current.id.int,
    )


def latest_by_subject(verdicts: Iterable[Verdict]) -> dict[str, Verdict]:
    """The Verdict that counts for each subject: the one decided last (ties: highest ID)."""
    latest: dict[str, Verdict] = {}
    for verdict in verdicts:
        if _later(verdict, latest.get(verdict.subject_key)):
            latest[verdict.subject_key] = verdict
    return latest


def candidate_subject(candidate: ScoredKey | ScoredRelationship) -> str:
    """The `subject_key` the candidate's claim would have."""
    if isinstance(candidate, ScoredKey):
        return key_subject_key(candidate.key.asset, candidate.key.columns)
    c = candidate.containment.candidate
    return relationship_subject_key(
        c.dependent_asset, c.dependent_columns, c.referenced_asset, c.referenced_columns
    )


def _identity(item: Claim | ScoredKey | ScoredRelationship) -> tuple[object, ...]:
    """What a Key or Relationship is about, as tuples of names. A `subject_key` joins names
    with ", " unescaped, so a column named "a, b" shares one with the Key (a, b)."""
    key = item.key if isinstance(item, ScoredKey) else item
    if isinstance(key, (KeyCandidate, InferredKey)):
        return ("key", key.asset, tuple(sorted(key.columns)))
    link = item.containment.candidate if isinstance(item, ScoredRelationship) else item
    if isinstance(link, (InclusionCandidate, InferredRelationship)):
        pairs = tuple(sorted(zip(link.dependent_columns, link.referenced_columns, strict=True)))
        return ("relationship", link.dependent_asset, link.referenced_asset, pairs)
    return ("other",)  # a Finding or a role, which is never a candidate


def suppress_rejected[T: (ScoredKey, ScoredRelationship)](
    candidates: Sequence[T], judged: Iterable[tuple[Verdict, Claim]], threshold: float
) -> tuple[list[T], list[UUID]]:
    """Each candidate whose latest Verdict is a reject gets a confidence just below
    `threshold`, its kind's selection threshold, so selection never picks it and a rival can
    win; its original confidence is kept for the report. `judged` pairs each Verdict with the
    claim it was made on, and a Verdict counts only for a candidate with that claim's exact
    names. A rejected Key's Relationships fall with it, because selection keeps only
    Relationships that reference a selected Key. Returns the candidates and the IDs of the
    Verdicts that lowered one."""
    latest: dict[tuple[object, ...], Verdict] = {}
    for judgement, claim in judged:
        if _later(judgement, latest.get(_identity(claim))):
            latest[_identity(claim)] = judgement
    below = math.nextafter(threshold, -math.inf)
    kept: list[T] = []
    applied: list[UUID] = []
    for candidate in candidates:
        verdict = latest.get(_identity(candidate))
        if verdict is None or verdict.decision != "reject" or candidate.score.confidence <= below:
            kept.append(candidate)
            continue
        score = candidate.score.model_copy(
            update={"confidence": below, "original_confidence": candidate.score.confidence}
        )
        kept.append(candidate.model_copy(update={"score": score}))
        applied.append(verdict.id)
    return kept, applied
