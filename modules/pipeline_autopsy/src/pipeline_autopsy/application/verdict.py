"""Record a person's Verdict on a Suspect, and read the Verdicts a report shows (ticket 217)."""

import logging
from collections.abc import Iterable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pipeline_autopsy.application import events
from pipeline_autopsy.application.ports import (
    Decision,
    InvestigationRepository,
    SuspectVerdict,
    SuspectVerdictRepository,
    WorkflowRunRepository,
)

logger = logging.getLogger(__name__)


def record_verdict(
    investigation_id: UUID,
    node: str,
    decision: Decision,
    workflow_runs: WorkflowRunRepository,
    investigations: InvestigationRepository,
    verdicts: SuspectVerdictRepository,
    *,
    decided_by: str,
    note: str | None = None,
) -> SuspectVerdict:
    """Judge the Investigation's Suspect at `node`. The Investigation and its ranking never
    change; `autopsy eval` never counts a Verdict."""
    investigation = investigations.get(investigation_id)
    if investigation is None:
        raise LookupError(f"No Investigation {investigation_id}.")
    suspect = next((s for s in investigation.suspects if s.node == node), None)
    if suspect is None:
        raise LookupError(f"Investigation {investigation_id} ranks no such node.")
    run = workflow_runs.get(investigation.workflow_run_id)
    if run is None:
        raise LookupError(f"No WorkflowRun {investigation.workflow_run_id}.")
    verdict = SuspectVerdict(
        id=uuid4(),
        investigation_id=investigation_id,
        namespace=run.namespace,
        node=node,
        failure_class=suspect.failure_class,
        decision=decision,
        note=note or None,
        decided_by=decided_by,
        decided_at=datetime.now(UTC),
    )
    verdicts.add(verdict)
    # The note, the name and the node (a producer's text) stay out of the log.
    logger.info(
        "Recorded %s on a Suspect of Investigation %s",
        decision,
        investigation_id,
        extra={
            "event": events.SUSPECT_VERDICT_RECORDED,
            "suspect_verdict_id": str(verdict.id),
            "investigation_id": str(investigation_id),
            "rank": suspect.rank,
            "decision": decision,
        },
    )
    return verdict


def latest(verdicts: Iterable[SuspectVerdict]) -> dict[str, SuspectVerdict]:
    """Each node's latest Verdict, from Verdicts oldest first."""
    return {verdict.node: verdict for verdict in verdicts}
