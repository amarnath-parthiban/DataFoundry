"""SQLAlchemy table definitions for Schema Archaeologist's app-state tables (ADR 0003).

The immutability triggers live in the migration, since autogenerate cannot see triggers.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy import Uuid as SqlUuid
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

workspace = Table(
    "workspace",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("name", Text, nullable=False, unique=True),
)

data_source = Table(
    "data_source",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("workspace_id", SqlUuid, ForeignKey("workspace.id"), nullable=False),
    Column("name", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("url", Text, nullable=False),
    Column("password_env", Text),
    Column("added_at", DateTime(timezone=True), nullable=False),
    Column("production", Boolean, nullable=False, server_default=false()),
    UniqueConstraint("workspace_id", "name"),
)

schema_snapshot = Table(
    "schema_snapshot",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("data_source_id", SqlUuid, ForeignKey("data_source.id"), nullable=False),
    Column("taken_at", DateTime(timezone=True), nullable=False),
    Column("content_hash", Text, nullable=False),
    Column("structure", JSONB, nullable=False),
    Index("ix_schema_snapshot_source_taken_at", "data_source_id", "taken_at"),
)

analysis_run = Table(
    "analysis_run",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("snapshot_id", SqlUuid, ForeignKey("schema_snapshot.id"), nullable=False, index=True),
    Column("status", Text, nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True), nullable=False),
    Column("algorithm_version", Text, nullable=False),
    Column("config", JSONB, nullable=False),
    Column("run_metadata", JSONB, nullable=False),
    Column("error_class", Text),
    Column("error_message", Text),
)

column_profile = Table(
    "column_profile",
    metadata,
    Column("run_id", SqlUuid, ForeignKey("analysis_run.id"), nullable=False),
    Column("asset", Text, nullable=False),
    Column("column_name", Text, nullable=False),
    Column("statistics", JSONB, nullable=False),
    PrimaryKeyConstraint("run_id", "asset", "column_name"),
)

claim = Table(
    "claim",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("run_id", SqlUuid, ForeignKey("analysis_run.id"), nullable=False, index=True),
    # Denormalised from run -> snapshot -> source, to find earlier Verdicts by subject.
    Column("data_source_id", SqlUuid, ForeignKey("data_source.id"), nullable=False),
    Column("kind", Text, nullable=False),
    Column("subject", JSONB, nullable=False),
    Column("subject_key", Text, nullable=False),
    Column("confidence", Float, nullable=False),
    Column("matches_declared", Boolean),
    Column("evidence", JSONB, nullable=False),
    Index("ix_claim_source_subject_key", "data_source_id", "subject_key"),
    CheckConstraint("kind IN ('key', 'relationship', 'finding', 'role')", name="ck_claim_kind"),
)

verdict = Table(
    "verdict",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("claim_id", SqlUuid, ForeignKey("claim.id"), nullable=False, index=True),
    Column("run_id", SqlUuid, ForeignKey("analysis_run.id"), nullable=False),
    Column("data_source_id", SqlUuid, ForeignKey("data_source.id"), nullable=False),
    Column("subject_key", Text, nullable=False),
    Column("decision", Text, nullable=False),
    Column("note", Text),
    Column("decided_by", Text, nullable=False),
    Column("decided_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("decision IN ('accept', 'reject')", name="ck_verdict_decision"),
    Index("ix_verdict_source_subject_key", "data_source_id", "subject_key"),
)
