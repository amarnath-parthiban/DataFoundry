"""Use cases for Verdicts: record one, and find the ones that count for a run's claims. A
rejected claim is not selected again in later runs of its DataSource (`analyze`, ticket 017)."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from schema_archaeologist.application import events
from schema_archaeologist.application.catalog import Adapters
from schema_archaeologist.domain.claims import Claim
from schema_archaeologist.domain.errors import CatalogError
from schema_archaeologist.domain.verdicts import Decision, Verdict, latest_by_subject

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


def verdicts_for(
    adapters: Adapters, data_source_id: UUID, claims: Sequence[Claim]
) -> dict[UUID, Verdict]:
    """For each claim with one, the Verdict that counts: the latest on its subject in the
    DataSource, whichever run's claim it was made on. For display: `analyze` applies rejects
    to later runs itself (ticket 017), and a stored claim never changes."""
    stored = adapters.verdicts.for_subjects(data_source_id, {c.subject_key for c in claims})
    latest = latest_by_subject(stored)
    return {c.id: latest[c.subject_key] for c in claims if c.subject_key in latest}
