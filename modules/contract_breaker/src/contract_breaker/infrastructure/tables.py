"""SQLAlchemy table definitions for ContractBreaker's app state (ticket 309, ADR 0003).

All six tables are immutable; the triggers live in migrations 0007, 0009 and 0012, since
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
    LargeBinary,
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
    # Both null in runs from before the journal (migration 0012).
    Column("dropped", Integer),  # failures reported without their request or response
    Column("journal_truncated", Boolean),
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
    # Its request's position in contract_run_request; null when the journal has none.
    Column("failed_at", Integer),
    # Of 3 replays on a fresh service after its history; null when not tried (migration 0013).
    Column("replays_failed_with_history", Integer),
    # Positions in contract_run_request of the earlier requests it needs; null when not
    # searched for or not found (migration 0014).
    Column("shortest_history", JSONB(none_as_null=True)),
)

# The journal: every request of a run in order, credentials filtered. A response body is kept
# only as its SHA-256 (roadmap item S2.1).
contract_run_request = Table(
    "contract_run_request",
    metadata,
    Column("contract_run_id", SqlUuid, ForeignKey("contract_run.id"), primary_key=True),
    Column("position", Integer, primary_key=True, autoincrement=False),  # from 1
    Column("sent_by", Text, nullable=False),
    Column("method", Text, nullable=False),
    Column("url", Text, nullable=False),
    Column("headers", JSONB, nullable=False),
    Column("body", LargeBinary),
    Column("status_code", Integer),
    Column("response_sha256", Text),
    CheckConstraint("sent_by IN ('engine', 'own_check')", name="ck_contract_run_request_sent_by"),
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
