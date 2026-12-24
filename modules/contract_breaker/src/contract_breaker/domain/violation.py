"""A Violation: one failing check on one operation, with the requests that reproduce it.

Ticket 303: one record per distinct defect, keyed by the check and the operation (method and
path template). Ticket 309: credentials and response bodies are never kept; of a response only
the status code and content type, and of the check only its first paragraph, at most 1 KB.
"""

from collections.abc import Iterable, Sequence
from typing import Literal
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict

MESSAGE_LIMIT = 1024
FILTERED = "[Filtered]"
REPLAYS = 3  # a Violation that fails fewer replays than this is flaky (ticket 303)
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})  # all a user's service gets (ticket 310)
# Ticket 310: removed from every stored request whatever the user lists.
CREDENTIAL_HEADERS = frozenset({"authorization", "cookie", "set-cookie", "proxy-authorization"})


class RecordedRequest(BaseModel):
    """One request as sent; its body is the generated one, needed to replay it."""

    model_config = ConfigDict(frozen=True, ser_json_bytes="base64", val_json_bytes="base64")

    method: str
    url: str
    headers: dict[str, str]
    body: bytes | None = None


class ResponseSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    status_code: int
    content_type: str | None


class JournalEntry(BaseModel):
    """One request of a ContractRun and what answered it, credentials removed (roadmap S2.1).
    A response body is kept only as its hash, to tell whether a replay got the same one."""

    model_config = ConfigDict(frozen=True)

    # Schemathesis's own request, or an extra one ContractBreaker's own checks sent.
    sent_by: Literal["engine", "own_check"]
    request: RecordedRequest
    status_code: int | None  # None when no response came
    response_sha256: str | None


class Violation(BaseModel):
    """A failed check. Called a defect only once a person's Verdict says the service is wrong."""

    model_config = ConfigDict(frozen=True)

    check: str  # Schemathesis's check name, such as `not_a_server_error`
    code: str  # its failure code, such as ST101
    method: str
    path: str  # the path template, such as /books/{book_id}
    message: str
    reproduction: tuple[RecordedRequest, ...]  # in order; the last one failed the check
    response: ResponseSummary
    # The engine's own replay file for this failure, scrubbed like the reproduction; opaque
    # here. None when the engine wrote none.
    engine_replay: str | None = None
    # Of REPLAYS replays sent right after the run; fewer than all marks it flaky (ticket 303).
    replays_failed: int | None = None
    # The position of its failing request in the run's journal, from 1. None in runs from
    # before the journal, and when a size limit cut the journal before it.
    failed_at: int | None = None
    # Of REPLAYS more, each on a fresh service after the requests the run had sent before the
    # reproduction. None when not tried: it reproduced alone, or no fresh service was at hand.
    replays_failed_with_history: int | None = None
    # Positions in the run's journal, from 1, of the fewest earlier requests found that are
    # enough: sent alone to a fresh service, the reproduction fails every time after them.
    # None when not searched for, or not found.
    shortest_history: tuple[int, ...] | None = None

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.check, self.method, self.path)


def violation_id(run_id: UUID, violation: Violation) -> UUID:
    """The Violation's ID in its run. A run holds one Violation per key, so it is unique."""
    return uuid5(run_id, " ".join(violation.key))


def headline(message: str) -> str:
    """The message's first paragraph, capped: what follows it can quote the response body."""
    first = message.strip().split("\n\n", 1)[0]
    return first[:MESSAGE_LIMIT]


def scrub(
    request: RecordedRequest, header_names: Iterable[str], secrets: Sequence[str]
) -> RecordedRequest:
    """The request with credential headers filtered and every secret value blanked out."""
    names = CREDENTIAL_HEADERS | {name.lower() for name in header_names}
    headers = {
        name: FILTERED if name.lower() in names else blank(value, secrets)
        for name, value in request.headers.items()
    }
    body = request.body
    for secret in secrets:
        if body is not None and secret:
            body = body.replace(secret.encode(), FILTERED.encode())
    return request.model_copy(
        update={"url": blank(request.url, secrets), "headers": headers, "body": body}
    )


def distinct(violations: Iterable[Violation]) -> tuple[Violation, ...]:
    """One Violation per check and operation: one that can be replayed, then the shortest
    reproduction, then the smallest body, then the first found."""
    best: dict[tuple[str, str, str], Violation] = {}
    for violation in violations:
        kept = best.get(violation.key)
        if kept is None or _size(violation) < _size(kept):
            best[violation.key] = violation
    return tuple(sorted(best.values(), key=lambda v: (v.path, v.method, v.check)))


def _size(violation: Violation) -> tuple[bool, int, int]:
    steps = violation.reproduction
    return (
        violation.engine_replay is None,
        len(steps),
        sum(len(step.body or b"") for step in steps),
    )


def blank(text: str, secrets: Sequence[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, FILTERED)
    return text


def outcome(violation: Violation) -> str:
    """How its replays went, as the CLI and the reports print it."""
    if violation.replays_failed is None:
        return "not replayable"
    text = counts(violation.replays_failed, violation.replays_failed_with_history)
    if violation.shortest_history is None:
        return text
    needed = len(violation.shortest_history)
    return f"{text}, {needed} earlier request{'' if needed == 1 else 's'} needed"


def counts(alone: int, with_history: int | None) -> str:
    text = f"reproduced {alone}/{REPLAYS}"
    if with_history is None:
        return text
    return f"{text} alone, {with_history}/{REPLAYS} from a clean start with its history"


def history(violation: Violation, journal: Sequence[JournalEntry]) -> Sequence[JournalEntry] | None:
    """The requests of the run before `violation`'s reproduction began; None when the journal
    does not hold the reproduction."""
    # shortcut: requests sent between the reproduction's own steps are left out, so a failure
    # they caused stays lost; send them too once a defect is missed for it.
    if violation.failed_at is None or violation.failed_at > len(journal):
        return None
    start = violation.failed_at - 1
    for step in reversed(violation.reproduction[:-1]):
        found = next((at for at in range(start - 1, -1, -1) if journal[at].request == step), None)
        if found is None:
            return None
        start = found
    return journal[:start]
