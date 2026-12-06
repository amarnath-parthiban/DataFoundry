"""The `narrate` use case: ask a language model to explain a stored Investigation's top Suspects,
check its answer, and store the call and the Narration, valid or not (ticket 208).

Optional: ranking never calls it, and with the model down it stores nothing (rule 11). The
Investigation is never changed. Logs carry ids, counts and timings, never the model's text.
"""

import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

from ai import ModelUnavailableError
from pipeline_autopsy.application import events
from pipeline_autopsy.application.ports import (
    InvestigationRepository,
    ModelInvocation,
    Narration,
    NarrationModel,
    NarrationRepository,
)
from pipeline_autopsy.root_cause.narration import build_prompt, check

logger = logging.getLogger(__name__)


class NarrationError(ValueError):
    pass


def narrate(
    investigation_id: UUID,
    investigations: InvestigationRepository,
    narrations: NarrationRepository,
    model: NarrationModel,
    *,
    trace_id: str,
) -> Narration:
    """Narrate one stored Investigation. Raises NarrationError when no Suspect counts, and
    ModelUnavailableError, storing nothing, when the model cannot be asked."""
    found = investigations.get(investigation_id)
    if found is None:
        raise LookupError(f"No Investigation {investigation_id}.")
    counted = found.counted()
    if not counted:
        raise NarrationError("The Investigation found no anomaly; there is nothing to narrate.")
    prompt = build_prompt(counted, healthy_runs=len(found.healthy_run_ids))
    log = {"investigation_id": str(investigation_id), "prompt_version": prompt.version}
    try:
        reply = model.answer(prompt)
    except ModelUnavailableError:
        logger.warning(
            "The model for the Narration of Investigation %s is unavailable",
            investigation_id,
            extra={"event": events.NARRATION_FAILED, "reason": "model_unavailable", **log},
        )
        raise
    checked = check(prompt, reply.text)
    now = datetime.now(UTC)
    invocation = ModelInvocation(
        id=uuid4(),
        created_at=now,
        trace_id=trace_id,
        model=reply.model,
        model_digest=reply.digest,
        prompt_version=prompt.version,
        temperature=model.temperature,
        latency_ms=reply.latency_ms,
        prompt_tokens=reply.prompt_tokens,
        response_tokens=reply.response_tokens,
        response=reply.text,
        valid=checked.valid,
        rejection_reason=checked.rejection_reason,
    )
    narration = Narration(
        id=uuid4(),
        investigation_id=investigation_id,
        model_invocation_id=invocation.id,
        created_at=now,
        trace_id=trace_id,
        valid=checked.valid,
        statements=checked.statements,
        rejection_reason=checked.rejection_reason,
    )
    narrations.add(invocation, narration)
    logger.info(
        "Narration %s of Investigation %s",
        narration.id,
        investigation_id,
        extra={
            "event": events.NARRATION_COMPLETED,
            "narration_id": str(narration.id),
            "model": reply.model,
            "model_digest": reply.digest,
            "valid": checked.valid,
            "failure": checked.failure,
            "latency_ms": reply.latency_ms,
            "prompt_tokens": reply.prompt_tokens,
            "response_tokens": reply.response_tokens,
            **log,
        },
    )
    return narration
