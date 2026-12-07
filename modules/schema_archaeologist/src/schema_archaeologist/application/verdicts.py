"""Use cases for Verdicts: record one, and find the ones that count for a run's claims. A
rejected claim is not selected again in later runs of its DataSource (`analyze`, ticket 017)."""

import logging
from collections.abc import Collection, Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from schema_archaeologist.application import events
from schema_archaeologist.application.catalog import Adapters
from schema_archaeologist.domain.claims import Claim
from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.verdicts import (
    Decision,
    Verdict,
    identity,
    latest_by_identity,
)

logger = logging.getLogger(__name__)


def record_verdict(
    adapters: Adapters,
    claim_id: UUID,
    decision: Decision,
    *,
    decided_by: str,
    note: str | None = None,
) -> Verdict:
    stored = adapters.runs.claim(claim_id)
    if stored is None:
        raise CatalogError(f"No claim with ID {claim_id}.")
    verdict = Verdict(
        id=uuid4(),
        claim_id=claim_id,
        run_id=stored.run_id,
        data_source_id=stored.data_source_id,
        subject_key=stored.claim.subject_key,
        decision=decision,
        note=note or None,
        decided_by=decided_by,
        decided_at=datetime.now(UTC),
    )
    adapters.verdicts.add(verdict)
    # The note is free text from the user: it stays out of the log.
    logger.info(
        "Recorded %s on claim %s",
        decision,
        claim_id,
        extra={
            "event": events.VERDICT_RECORDED,
            "verdict_id": str(verdict.id),
            "claim_id": str(claim_id),
            "run_id": str(stored.run_id),
            "decision": decision,
        },
    )
    return verdict


def judged_claims(
    adapters: Adapters, verdicts: Sequence[Verdict], subjects: Collection[str]
) -> list[tuple[Verdict, Claim]]:
    """Each Verdict on one of these subjects, paired with the stored claim it was made on.
    Each claim is read once."""
    on_subjects = [v for v in verdicts if v.subject_key in subjects]
    claims = {
        claim_id: stored.claim
        for claim_id in {v.claim_id for v in on_subjects}
        if (stored := adapters.runs.claim(claim_id)) is not None
    }
    return [(v, claims[v.claim_id]) for v in on_subjects if v.claim_id in claims]


def verdicts_for(
    adapters: Adapters, verdicts: Sequence[Verdict], claims: Sequence[Claim]
) -> dict[UUID, Verdict]:
    """For each claim with one, the Verdict that counts: of `verdicts`, the DataSource's, the
    latest on a claim about exactly the same names, whichever run it was made in. For display:
    `analyze` applies rejects to later runs itself (ticket 017), and a stored claim never
    changes."""
    latest = latest_by_identity(judged_claims(adapters, verdicts, {c.subject_key for c in claims}))
    return {c.id: latest[identity(c)] for c in claims if identity(c) in latest}
