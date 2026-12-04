"""The `EventSource` port and its one adapter: a JSONL file of OpenLineage RunEvents (ticket 204).

A later Dagster or Airflow adapter (#77) implements the same port.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from pipeline_autopsy.ingestion.openlineage import RunEvent, parse_event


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
        for number, line in enumerate(content.decode("utf-8").splitlines(), start=1):
            if line.strip():
                parsed.append(parse_event(line, number=number))
                raw.append(json.loads(line))
        return batch(parsed, sha256=hashlib.sha256(content).hexdigest(), raw=raw)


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
        unique.setdefault(event.event_id, (event, as_received))
    # A stable sort keeps file order between events at the same instant.
    ordered = sorted(unique.values(), key=lambda pair: pair[0].eventTime)
    return EventBatch(
        events=tuple(event for event, _ in ordered),
        raw=tuple(as_received for _, as_received in ordered),
        duplicates=len(parsed) - len(unique),
        sha256=sha256,
    )
