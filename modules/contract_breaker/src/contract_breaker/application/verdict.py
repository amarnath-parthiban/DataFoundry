"""Record a person's Verdict on a Violation (ticket 309)."""

import logging
from collections.abc import Iterable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from contract_breaker.application import events
from contract_breaker.application.ports import ContractRunRepository, ContractVerdict, Decision

logger = logging.getLogger(__name__)


def record_verdict(
    runs: ContractRunRepository,
    contract_violation_id: UUID,
    decision: Decision,
    *,
    decided_by: str,
    note: str | None = None,
) -> ContractVerdict:
    run = runs.run_of(contract_violation_id)
    if run is None:
        raise LookupError(f"No Violation {contract_violation_id}.")
    verdict = ContractVerdict(
        id=uuid4(),
        contract_violation_id=contract_violation_id,
        decision=decision,
        note=note or None,
        decided_by=decided_by,
        decided_at=datetime.now(UTC),
    )
    runs.add_verdict(verdict)
    # The note and the name are the user's own text: they stay out of the log.
    logger.info(
        "Recorded %s on Violation %s",
        decision,
        contract_violation_id,
        extra={
            "event": events.CONTRACT_VERDICT_RECORDED,
            "contract_verdict_id": str(verdict.id),
            "contract_violation_id": str(contract_violation_id),
            "contract_run_id": str(run.id),
            "decision": decision,
        },
    )
    return verdict


def latest(verdicts: Iterable[ContractVerdict]) -> dict[UUID, ContractVerdict]:
    """Each Violation's latest Verdict, from Verdicts oldest first."""
    return {verdict.contract_violation_id: verdict for verdict in verdicts}
