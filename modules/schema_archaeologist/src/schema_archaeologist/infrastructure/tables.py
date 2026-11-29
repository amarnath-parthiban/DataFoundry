"""SQLAlchemy table definitions for Schema Archaeologist's app-state tables (ADR 0003).

The immutability triggers live in the migration, since autogenerate cannot see triggers.
"""

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    UniqueConstraint,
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
