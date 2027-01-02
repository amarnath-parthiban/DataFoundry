"""SQLAlchemy table definitions for Schema Archaeologist's app-state tables (ADR 0003).

They serve PostgreSQL and the local SQLite file (ADR 0026). The immutability triggers live
in the migration and in `local_state`, since autogenerate cannot see triggers.
"""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Dialect,
    Float,
    ForeignKey,
    Index,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    TypeDecorator,
    UniqueConstraint,
    false,
)
from sqlalchemy import Uuid as SqlUuid
from sqlalchemy.dialects.postgresql import JSONB


class _SqliteTime(TypeDecorator[datetime]):
    """SQLite keeps no time zone: a time is stored in UTC and comes back as UTC."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return value and value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return value and value.replace(tzinfo=UTC)


_DOCUMENT = JSONB().with_variant(JSON(), "sqlite")
_TIME = DateTime(timezone=True).with_variant(_SqliteTime(), "sqlite")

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
    Column("added_at", _TIME, nullable=False),
    Column("production", Boolean, nullable=False, server_default=false()),
    UniqueConstraint("workspace_id", "name"),
)

schema_snapshot = Table(
    "schema_snapshot",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("data_source_id", SqlUuid, ForeignKey("data_source.id"), nullable=False),
    Column("taken_at", _TIME, nullable=False),
    Column("content_hash", Text, nullable=False),
    Column("structure", _DOCUMENT, nullable=False),
    Index("ix_schema_snapshot_source_taken_at", "data_source_id", "taken_at"),
)

analysis_run = Table(
    "analysis_run",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("snapshot_id", SqlUuid, ForeignKey("schema_snapshot.id"), nullable=False, index=True),
    Column("status", Text, nullable=False),
    Column("started_at", _TIME, nullable=False),
    Column("finished_at", _TIME, nullable=False),
    Column("algorithm_version", Text, nullable=False),
    Column("config", _DOCUMENT, nullable=False),
    Column("run_metadata", _DOCUMENT, nullable=False),
    Column("error_class", Text),
    Column("error_message", Text),
)

column_profile = Table(
    "column_profile",
    metadata,
    Column("run_id", SqlUuid, ForeignKey("analysis_run.id"), nullable=False),
    Column("asset", Text, nullable=False),
    Column("column_name", Text, nullable=False),
    Column("statistics", _DOCUMENT, nullable=False),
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
    Column("subject", _DOCUMENT, nullable=False),
    Column("subject_key", Text, nullable=False),
    Column("confidence", Float, nullable=False),
    Column("matches_declared", Boolean),
    Column("evidence", _DOCUMENT, nullable=False),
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
    Column("decided_at", _TIME, nullable=False),
    CheckConstraint("decision IN ('accept', 'reject')", name="ck_verdict_decision"),
    Index("ix_verdict_source_subject_key", "data_source_id", "subject_key"),
)
