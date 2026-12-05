"""The `EventSource` port and its one adapter: a JSONL file of OpenLineage RunEvents (ticket 204).

Other OpenLineage producers, such as Airflow, write the same JSONL (ticket 212); a Dagster
event-log adapter would implement the same port.
"""

import hashlib
import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from pipeline_autopsy.ingestion.openlineage import EventParseError, RunEvent, parse_event


@dataclass(frozen=True)
class EventBatch:
    """One WorkflowRun's events: validated, duplicates dropped and counted, in `eventTime` order.
    `raw` holds each event as received, in the same order, to be stored unchanged (rule 10)."""

    events: tuple[RunEvent, ...]
    raw: tuple[dict[str, Any], ...]
    duplicates: int
    sha256: str


class EventSource(Protocol):
    def read(self) -> EventBatch:
        """Every event, or `EventParseError` and nothing at all."""
        ...


@dataclass(frozen=True)
class JsonlEventSource:
    path: Path

    def read(self) -> EventBatch:
        content = self.path.read_bytes()
        parsed = []
        raw = []
        for line, event in _lines(content):
            parsed.append(event)
            raw.append(json.loads(line))
        return batch(parsed, sha256=hashlib.sha256(content).hexdigest(), raw=raw)


def _lines(content: bytes) -> Iterator[tuple[str, RunEvent]]:
    """Each non-blank line with its parsed event, or `EventParseError` on the first bad one."""
    try:
        text = content.decode("utf-8-sig")  # a byte-order mark, as Windows tools write, is skipped
    except UnicodeDecodeError as error:
        raise EventParseError(f"The file is not UTF-8 (at byte {error.start}).") from None
    # Only "\n" ends a line: JSON strings may hold U+2028 and the like raw, which
    # `splitlines` would split on. A trailing "\r" is JSON whitespace.
    for number, line in enumerate(text.split("\n"), start=1):
        if line.strip():
            yield line, parse_event(line, number=number)


def split_by_workflow_run(path: Path, out: Path) -> tuple[Path, ...]:
    """Write one JSONL file per WorkflowRun into `out`, named by its OpenLineage runId, each line
    as received (ticket 212). For a producer that appends every run to one file, as Airflow's
    file transport does with `append` on. Every line is checked before anything is written."""
    groups: dict[UUID, list[str]] = {}
    for line, event in _lines(path.read_bytes()):
        groups.setdefault(event.parent_run_id or event.run.runId, []).append(line.rstrip("\r"))
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for run_id, lines in groups.items():
        target = out / f"{run_id}.jsonl"
        with target.open("x", encoding="utf-8", newline="\n") as file:  # never overwrite
            file.write("".join(line + "\n" for line in lines))
        written.append(target)
    return tuple(written)


def batch(
    parsed: Sequence[RunEvent],
    *,
    sha256: str,
    raw: Sequence[dict[str, Any]] | None = None,
) -> EventBatch:
    """`raw` defaults to each event's own JSON, for events made in memory."""
    received = raw or [event.model_dump(mode="json", exclude_none=True) for event in parsed]
    unique: dict[object, tuple[RunEvent, dict[str, Any]]] = {}
    for event, as_received in zip(parsed, received, strict=True):
        if unique.setdefault(event.event_id, (event, as_received)) != (event, as_received):
            raise EventParseError(
                f"Two events of run {event.run.runId} share eventType {event.eventType} and"
                " eventTime but differ; only exact duplicates are dropped."
            )
    # A stable sort keeps file order between events at the same instant.
    ordered = sorted(unique.values(), key=lambda pair: pair[0].eventTime)
    return EventBatch(
        events=tuple(event for event, _ in ordered),
        raw=tuple(as_received for _, as_received in ordered),
        duplicates=len(parsed) - len(unique),
        sha256=sha256,
    )
