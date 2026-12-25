"""OpenLineage RunEvents (core schema 2-0-2), parsed by our own models (ticket 204, ADR 0009).

Only the fields Pipeline Autopsy reads are typed; every facet is kept as received, so an
ExecutionEvent is stored unchanged. The few facets the ranker reads have typed accessors.
"""

import uuid
from datetime import UTC
from enum import StrEnum
from typing import Any, Literal, get_args

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

RUN_EVENT_SCHEMA = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"
# Fixed namespace for ExecutionEvent ids: the same (runId, eventType, eventTime) is the same id.
_EVENT_IDS = uuid.UUID("6f0c1c43-34a5-4c39-9d2a-3c1f7f3b8a10")

Facets = dict[str, Any]


class EventType(StrEnum):
    START = "START"
    RUNNING = "RUNNING"
    COMPLETE = "COMPLETE"
    ABORT = "ABORT"
    FAIL = "FAIL"
    OTHER = "OTHER"


TERMINAL = frozenset({EventType.COMPLETE, EventType.FAIL, EventType.ABORT})


class _Model(BaseModel):
    # Unknown fields are kept: producers add their own, and raw events are stored unchanged.
    model_config = ConfigDict(extra="allow", frozen=True)


class Run(_Model):
    runId: uuid.UUID  # noqa: N815 - OpenLineage's field names
    facets: Facets = Field(default_factory=dict)


class Job(_Model):
    namespace: str = Field(min_length=1)
    name: str = Field(min_length=1)
    facets: Facets = Field(default_factory=dict)


class InputDataset(_Model):
    namespace: str = Field(min_length=1)
    name: str = Field(min_length=1)
    facets: Facets = Field(default_factory=dict)
    inputFacets: Facets = Field(default_factory=dict)  # noqa: N815


class OutputDataset(_Model):
    namespace: str = Field(min_length=1)
    name: str = Field(min_length=1)
    facets: Facets = Field(default_factory=dict)
    outputFacets: Facets = Field(default_factory=dict)  # noqa: N815


class RunEvent(_Model):
    eventType: EventType = EventType.OTHER  # noqa: N815
    eventTime: AwareDatetime  # noqa: N815
    run: Run
    job: Job
    inputs: tuple[InputDataset, ...] = ()
    outputs: tuple[OutputDataset, ...] = ()
    producer: str = Field(min_length=1)
    schemaURL: str = Field(min_length=1)  # noqa: N815

    @property
    def event_id(self) -> uuid.UUID:
        """The ExecutionEvent's id: two events with the same id are duplicates (ticket 204)."""
        key = f"{self.run.runId}|{self.eventType}|{self.eventTime.astimezone(UTC).isoformat()}"
        return uuid.uuid5(_EVENT_IDS, key)

    @property
    def parent_run_id(self) -> uuid.UUID | None:
        parent = self.run.facets.get("parent")
        if parent is None:
            return None
        return ParentFacet.model_validate(parent).run.runId

    @property
    def workflow_job(self) -> str:
        """The name of the WorkflowRun's own job, such as an Airflow DAG: the parent's, or the
        event's own when it has no parent. With the namespace it identifies the Workflow."""
        parent = self.run.facets.get("parent")
        return self.job.name if parent is None else ParentFacet.model_validate(parent).job.name

    @property
    def error_message(self) -> str | None:
        """`errorMessage` is stored as received but never logged (ticket 209)."""
        facet = self.run.facets.get("errorMessage")
        return str(facet.get("message", "")) if isinstance(facet, dict) else None


class _ParentRun(_Model):
    runId: uuid.UUID  # noqa: N815


class ParentFacet(_Model):
    job: Job
    run: _ParentRun


# Our own output dataset facet (ADR 0024), named by OpenLineage's rule for custom facets. The
# version is in the schema URL: stored events keep the shape they came with, so a change to a
# field needs a new version, read beside this one.
BROKEN_REFERENCES = "dataFoundry_brokenReferences"
_BrokenReferencesSchema = Literal[
    "urn:datafoundry:facets:1-0-0:DataFoundryBrokenReferencesOutputDatasetFacet"
]
BROKEN_REFERENCES_SCHEMA = get_args(_BrokenReferencesSchema)[0]
_MAX_COUNT = 2**63 - 1  # a producer's larger number would overflow the ranker's floats


class BrokenReference(BaseModel):
    """One broken-reference Finding of a check step: Schema Archaeologist's subject key for the
    claim, which holds table and column names, and counts of distinct values. Never a value."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    claim: str = Field(pattern=r"^finding:orphaned_values:", max_length=1000)
    distinctCount: int = Field(ge=1, le=_MAX_COUNT)  # noqa: N815
    # Of those, how many the other table lacks.
    missingCount: int = Field(ge=1, le=_MAX_COUNT)  # noqa: N815


class BrokenReferencesFacet(BaseModel):
    """No findings means that the check ran and found none."""

    model_config = ConfigDict(frozen=True)

    producer: str = Field(alias="_producer", min_length=1)
    schema_url: _BrokenReferencesSchema = Field(alias="_schemaURL")
    findings: tuple[BrokenReference, ...] = Field(max_length=1000)


def broken_references(output_facets: Facets) -> BrokenReferencesFacet | None:
    """None without the facet, and for one that is malformed or of another version: like a
    standard facet, it is then no input to the ranker, and no reason to reject the event."""
    try:
        return BrokenReferencesFacet.model_validate(output_facets.get(BROKEN_REFERENCES))
    except ValidationError:
        return None


class EventParseError(ValueError):
    """An event failed validation: the whole file is rejected (ticket 204)."""


def parse_event(line: str, *, number: int) -> RunEvent:
    try:
        event = RunEvent.model_validate_json(line)
        _ = event.parent_run_id  # a malformed parent facet rejects the event too
    except ValidationError as error:
        # Only the location and kind of each error: a message could quote a value.
        problems = "; ".join(
            f"{'.'.join(str(part) for part in item['loc']) or 'event'}: {item['type']}"
            for item in error.errors()
        )
        raise EventParseError(
            f"Line {number} is not an OpenLineage RunEvent ({problems})."
        ) from None
    return event


def dump_event(event: RunEvent) -> str:
    return event.model_dump_json(exclude_none=True)
