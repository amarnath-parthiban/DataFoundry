"""Verdicts: a person's accept or reject on a claim (GLOSSARY.md, tickets 010 and 017).

A Verdict is its own append-only record and never changes the stored claim. The latest Verdict
on a subject counts, and later claims in the same DataSource about exactly the same names show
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

from schema_archaeologist.domain.claims import (
    Claim,
    Finding,
    InferredKey,
    InferredRole,
    key_subject_key,
    relationship_subject_key,
)
from schema_archaeologist.domain.scoring import ScoredKey, ScoredRelationship
from schema_archaeologist.domain.structure import DeclaredKey, DeclaredRelationship

VERDICT_SCHEMA_VERSION: Literal[1] = 1

Decision = Literal["accept", "reject"]


class Verdict(BaseModel):
    # A validation error, which the CLI logs, must not quote the note.
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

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


def candidate_subject(candidate: ScoredKey | ScoredRelationship) -> str:
    """The `subject_key` the candidate's claim would have."""
    if isinstance(candidate, ScoredKey):
        return key_subject_key(candidate.key.asset, candidate.key.columns)
    c = candidate.containment.candidate
    return relationship_subject_key(
        c.dependent_asset, c.dependent_columns, c.referenced_asset, c.referenced_columns
    )


def identity(
    item: Claim | ScoredKey | ScoredRelationship | DeclaredKey | DeclaredRelationship,
) -> tuple[object, ...]:
    """What a claim, candidate or declaration is about, as tuples of names: two have the same
    subject only if these are equal. A `subject_key` joins names with ", " unescaped, so a
    column named "a, b" shares one with the Key (a, b); it serves only as a quick filter."""
    if isinstance(item, Finding):
        return (
            "finding",
            item.finding,
            item.asset,
            item.columns,
            item.referenced_asset,
            item.referenced_columns,
        )
    if isinstance(item, InferredRole):
        return ("role", item.role, item.asset)
    if isinstance(item, (ScoredKey, InferredKey, DeclaredKey)):
        key = item.key if isinstance(item, ScoredKey) else item
        return ("key", key.asset, tuple(sorted(key.columns)))
    if isinstance(item, DeclaredRelationship):
        pairs = tuple(sorted(zip(item.from_columns, item.to_columns, strict=True)))
        return ("relationship", item.from_asset, item.to_asset, pairs)
    link = item.containment.candidate if isinstance(item, ScoredRelationship) else item
    pairs = tuple(sorted(zip(link.dependent_columns, link.referenced_columns, strict=True)))
    return ("relationship", link.dependent_asset, link.referenced_asset, pairs)


def latest_by_identity(
    judged: Iterable[tuple[Verdict, Claim]],
) -> dict[tuple[object, ...], Verdict]:
    """The Verdict that counts for each subject, from Verdicts paired with the claims they
    were made on: the one decided last (ties: highest ID)."""
    latest: dict[tuple[object, ...], Verdict] = {}
    for verdict, claim in judged:
        if _later(verdict, latest.get(identity(claim))):
            latest[identity(claim)] = verdict
    return latest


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
    latest = latest_by_identity(judged)
    below = math.nextafter(threshold, -math.inf)
    kept: list[T] = []
    applied: list[UUID] = []
    for candidate in candidates:
        verdict = latest.get(identity(candidate))
        if verdict is None or verdict.decision != "reject" or candidate.score.confidence <= below:
            kept.append(candidate)
            continue
        score = candidate.score.model_copy(
            update={"confidence": below, "original_confidence": candidate.score.confidence}
        )
        kept.append(candidate.model_copy(update={"score": score}))
        applied.append(verdict.id)
    return kept, applied
