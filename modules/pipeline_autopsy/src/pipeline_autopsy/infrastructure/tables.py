"""SQLAlchemy table definitions for Pipeline Autopsy's app state (ticket 209, ADR 0003).

All seven tables are immutable; the triggers live in migrations 0004, 0011 and 0016, since
autogenerate cannot see triggers. Job runs and LineageEdges are not stored: they are
recomputed from the events.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Uuid as SqlUuid
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

workflow_run = Table(
    "workflow_run",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("namespace", Text, nullable=False),  # the Workflow
    Column("openlineage_run_id", SqlUuid, nullable=False),
    Column("state", Text, nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("sha256", Text, nullable=False),
    Column("duplicates", Integer, nullable=False),
    Column("event_count", Integer, nullable=False),
    Column("ingested_at", DateTime(timezone=True), nullable=False),
    Column("trace_id", Text, nullable=False),
    UniqueConstraint("namespace", "openlineage_run_id", name="uq_workflow_run_openlineage"),
)

execution_event = Table(
    "execution_event",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("workflow_run_id", SqlUuid, ForeignKey("workflow_run.id"), nullable=False, index=True),
    Column("position", Integer, nullable=False),
    Column("event_time", DateTime(timezone=True), nullable=False),
    # The RunEvent as received; its errorMessage is stored but never logged.
    Column("event", JSONB, nullable=False),
)

investigation = Table(
    "investigation",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("workflow_run_id", SqlUuid, ForeignKey("workflow_run.id"), nullable=False, index=True),
    Column("healthy_run_ids", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("trace_id", Text, nullable=False),
    Column("algorithm_version", Text, nullable=False),
    Column("config", JSONB, nullable=False),
    # Every ranked Suspect with its Evidence, with `schema_version`.
    Column("results", JSONB, nullable=False),
)

model_invocation = Table(
    "model_invocation",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("trace_id", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("model_digest", Text, nullable=False),
    Column("prompt_version", Text, nullable=False),
    Column("temperature", Float, nullable=False),
    Column("latency_ms", Integer, nullable=False),
    Column("prompt_tokens", Integer),
    Column("response_tokens", Integer),
    Column("response", Text),  # raw, valid or not; null on a timeout
    Column("valid", Boolean, nullable=False),
    Column("rejection_reason", Text),
)

narration = Table(
    "narration",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("investigation_id", SqlUuid, ForeignKey("investigation.id"), nullable=False, index=True),
    Column("model_invocation_id", SqlUuid, ForeignKey("model_invocation.id"), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("trace_id", Text, nullable=False),
    Column("valid", Boolean, nullable=False),
    Column("statements", JSONB, nullable=False),
    Column("rejection_reason", Text),
)

suspect_verdict = Table(
    "suspect_verdict",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("investigation_id", SqlUuid, ForeignKey("investigation.id"), nullable=False, index=True),
    Column("namespace", Text, nullable=False),
    Column("node", Text, nullable=False),
    Column("failure_class", Text),
    Column("decision", Text, nullable=False),
    Column("note", Text),
    Column("decided_by", Text, nullable=False),
    Column("decided_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("decision IN ('accept', 'reject')", name="ck_suspect_verdict_decision"),
    Index("ix_suspect_verdict_subject", "namespace", "node", "failure_class"),
)

recovery_plan = Table(
    "recovery_plan",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("investigation_id", SqlUuid, ForeignKey("investigation.id"), nullable=False, index=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("trace_id", Text, nullable=False),
    Column("rules_version", Text, nullable=False),
    Column("node", Text),  # null when no Suspect counts
    Column("failure_class", Text),
    Column("steps", JSONB, nullable=False),
    Column("no_plan_reason", Text),
)
