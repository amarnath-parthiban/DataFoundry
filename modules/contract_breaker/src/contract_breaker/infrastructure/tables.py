"""SQLAlchemy table definitions for ContractBreaker's app state (ticket 309, ADR 0003).

All five tables are immutable; the triggers live in migrations 0007 and 0009, since
autogenerate cannot see triggers. No credential is stored, and no response body except in
`contract_run_report`, whose regression test asserts on them (ticket 303).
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
    Table,
    Text,
)
from sqlalchemy import Uuid as SqlUuid
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

contract = Table(
    "contract",
    metadata,
    Column("sha256", Text, primary_key=True),  # of the document's UTF-8 text
    Column("document", Text, nullable=False),
    Column("stored_at", DateTime(timezone=True), nullable=False),
)

contract_run = Table(
    "contract_run",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("contract_sha256", Text, ForeignKey("contract.sha256"), nullable=False, index=True),
    Column("trace_id", Text, nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("spec", Text, nullable=False),  # where the document was read from
    Column("target", Text, nullable=False),
    Column("base_url", Text, nullable=False),
    Column("defects", JSONB, nullable=False),
    Column("settings", JSONB, nullable=False),  # seed, methods, budgets, filtered headers
    Column("engine_version", Text, nullable=False),
    Column("cut_short", Boolean, nullable=False),
    Column("requests", Integer, nullable=False),
    Column("elapsed_s", Float, nullable=False),
    CheckConstraint("target IN ('sample', 'local')", name="ck_contract_run_target"),
)

contract_violation = Table(
    "contract_violation",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column("contract_run_id", SqlUuid, ForeignKey("contract_run.id"), nullable=False, index=True),
    Column("position", Integer, nullable=False),
    Column("check", Text, nullable=False),
    Column("code", Text, nullable=False),
    Column("method", Text, nullable=False),
    Column("path", Text, nullable=False),
    Column("message", Text, nullable=False),  # the first paragraph, at most 1 KB
    # The requests in order, credentials filtered; each body as base64.
    Column("reproduction", JSONB, nullable=False),
    Column("status_code", Integer, nullable=False),
    Column("content_type", Text),
    # Of 3 replays right after the run (ticket 303); null when it has no replay file.
    Column("replays_failed", Integer),
    # Schemathesis's crash file, scrubbed like the reproduction (migration 0008).
    Column("engine_replay", Text),
)

# Ticket 303's junit report and pytest file as Schemathesis wrote them, the credential blanked.
contract_run_report = Table(
    "contract_run_report",
    metadata,
    Column("contract_run_id", SqlUuid, ForeignKey("contract_run.id"), primary_key=True),
    Column("format", Text, primary_key=True),
    Column("content", Text, nullable=False),
    CheckConstraint("format IN ('junit', 'pytest')", name="ck_contract_run_report_format"),
)

contract_verdict = Table(
    "contract_verdict",
    metadata,
    Column("id", SqlUuid, primary_key=True),
    Column(
        "contract_violation_id",
        SqlUuid,
        ForeignKey("contract_violation.id"),
        nullable=False,
        index=True,
    ),
    Column("decision", Text, nullable=False),
    Column("note", Text),
    Column("decided_by", Text, nullable=False),
    Column("decided_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("decision IN ('accept', 'reject')", name="ck_contract_verdict_decision"),
)
