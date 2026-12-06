"""SQLAlchemy table definition for Data Mirage's app-state table (ticket 108, ADR 0003).

The immutability triggers live in the migration, since autogenerate cannot see triggers.
"""

from sqlalchemy import Column, DateTime, ForeignKey, MetaData, Table, Text
from sqlalchemy import Uuid as SqlUuid
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

synthetic_dataset = Table(
    "synthetic_dataset",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    # No foreign key to analysis_run: that table is Schema Archaeologist's (rule 2).
    Column("analysis_run_id", SqlUuid, nullable=False, index=True),
    Column("data_source", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("trace_id", Text, nullable=False),
    Column("data_mirage_version", Text, nullable=False),
    Column("sha256", Text, nullable=False),
    Column("config", JSONB, nullable=False),
    # Tables, Keys, Relationships, checks, Fidelity and Privacy risk, with `schema_version`.
    Column("results", JSONB, nullable=False),
    # A DatasetVersion's series and parent (ticket 109, migration 0006); null outside a series.
    Column("series", Text),
    Column("parent_id", SqlUuid, ForeignKey("synthetic_dataset.id")),
)
