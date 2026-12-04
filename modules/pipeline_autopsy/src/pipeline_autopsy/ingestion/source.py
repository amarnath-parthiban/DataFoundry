"""The `EventSource` port and its one adapter: a JSONL file of OpenLineage RunEvents (ticket 204).

A later Dagster or Airflow adapter (#77) implements the same port.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pipeline_autopsy.ingestion.openlineage import RunEvent, parse_event


@dataclass(frozen=True)
class EventBatch:
    """One WorkflowRun's events: validated, duplicates dropped and counted, in `eventTime` order."""

    events: tuple[RunEvent, ...]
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
        parsed = [
            parse_event(line, number=number)
            for number, line in enumerate(content.decode("utf-8").splitlines(), start=1)
            if line.strip()
        ]
        return batch(parsed, sha256=hashlib.sha256(content).hexdigest())


def batch(parsed: list[RunEvent], *, sha256: str) -> EventBatch:
    unique: dict[object, RunEvent] = {}
    for event in parsed:
        unique.setdefault(event.event_id, event)
    # A stable sort keeps file order between events at the same instant.
    ordered = sorted(unique.values(), key=lambda event: event.eventTime)
    return EventBatch(tuple(ordered), duplicates=len(parsed) - len(unique), sha256=sha256)
