"""SQLAlchemy table definitions for Intent Compiler's app state (ticket 410, ADR 0003).

All six tables are append-only; the triggers live in migration 0010, since autogenerate cannot
see triggers. Every JSONB document carries `schema_version` (ticket 010). No row read from a
source, no credential, no DuckDB message and no valid model answer is stored.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
)
from sqlalchemy import Uuid as SqlUuid
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

intent = Table(
    "intent",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("intent_hash", Text, nullable=False, index=True),
    Column("document", JSONB, nullable=False),  # the IR, with its schema_version
    Column("origin", Text, nullable=False),
    Column("data_source", Text, nullable=False),
    Column("request", Text),  # the person's words, when the origin is a Request
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("origin IN ('file', 'request')", name="ck_intent_origin"),
)

intent_plan = Table(
    "intent_plan",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("intent_id", SqlUuid, ForeignKey("intent.id"), nullable=False, index=True),
    Column("trace_id", Text, nullable=False),
    Column("snapshot_id", Text),  # Schema Archaeologist's, which this module does not reference
    Column("outcome", Text, nullable=False),
    Column("validation", JSONB, nullable=False),  # the issues of the pass that refused, if any
    Column("plan", JSONB),
    Column("plan_hash", Text),
    Column("approval_needed", Boolean),
    Column("compiler_version", Text),
    Column("compiled_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("outcome IN ('planned', 'refused')", name="ck_intent_plan_outcome"),
)

intent_approval = Table(
    "intent_approval",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("intent_plan_id", SqlUuid, ForeignKey("intent_plan.id"), nullable=False, index=True),
    Column("plan_hash", Text, nullable=False),
    Column("approved_by", Text, nullable=False),
    Column("approved_at", DateTime(timezone=True), nullable=False),
)

intent_model_invocation = Table(
    "intent_model_invocation",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("intent_id", SqlUuid, ForeignKey("intent.id"), index=True),
    Column("trace_id", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("digest", Text, nullable=False),
    Column("prompt_version", Integer, nullable=False),
    Column("temperature", Float, nullable=False),
    Column("latency_ms", Integer, nullable=False),
    Column("prompt_tokens", Integer),
    Column("answer_tokens", Integer),
    Column("outcome", Text, nullable=False),
    Column("failure_class", Text),
    Column("reason_class", Text),
    Column("raw_answer", Text),  # only an answer that failed validation (ticket 410)
    Column("invoked_at", DateTime(timezone=True), nullable=False),
    CheckConstraint(
        "outcome IN ('intent', 'refuse', 'failed')", name="ck_intent_model_invocation_outcome"
    ),
    CheckConstraint(
        "length(raw_answer) <= 16384", name="ck_intent_model_invocation_raw_answer_length"
    ),
)

plan_run = Table(
    "plan_run",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("intent_plan_id", SqlUuid, ForeignKey("intent_plan.id"), nullable=False, index=True),
    Column("intent_approval_id", SqlUuid, ForeignKey("intent_approval.id")),
    Column("trace_id", Text, nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True), nullable=False),
    Column("outcome", Text, nullable=False),
    Column("failed_step", Text),
    Column("failure_class", Text),
    Column("check_rule", Text),
    Column("check_count", Integer),
    Column("limits", JSONB, nullable=False),
    Column("result", JSONB, nullable=False),  # columns, row count and SHA-256; never rows
    Column("run_folder", Text, nullable=False),
    Column("exports", JSONB, nullable=False),
    CheckConstraint("outcome IN ('completed', 'failed')", name="ck_plan_run_outcome"),
)

plan_run_event = Table(
    "plan_run_event",
    metadata,
    Column("plan_run_id", SqlUuid, ForeignKey("plan_run.id"), nullable=False),
    Column("position", Integer, nullable=False),
    Column("name", Text, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("payload", JSONB, nullable=False),
    PrimaryKeyConstraint("plan_run_id", "position"),
)

TABLES = (
    "intent",
    "intent_plan",
    "intent_approval",
    "intent_model_invocation",
    "plan_run",
    "plan_run_event",
)
