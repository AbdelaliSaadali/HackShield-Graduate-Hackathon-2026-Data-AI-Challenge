"""Relational schema (architecture sections 12-14).

Design rules:
- Automated outputs are IMMUTABLE: `evidence_snapshots`, `automated_decisions`, `review_actions` and
  `audit_events` reject UPDATE/DELETE with database triggers (migration 0001). A human decision is a
  new `review_actions` row; it never overwrites the automated decision.
- Mutable workflow rows (`claims`, `processing_jobs`, `review_tasks`) carry a `version` column for
  optimistic concurrency.
- Raw artifact bytes are NOT in the database: only hashes, sizes, media types and an opaque storage key.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLES = ("submitter", "reviewer", "investigator", "auditor", "admin")
CLAIM_STATUSES = ("received", "processing", "completed", "needs_human_review", "invalid_input", "failed",
                  "resolved")
JOB_STATUSES = ("queued", "running", "succeeded", "retry_wait", "dead")
TASK_STATUSES = ("open", "claimed", "resolved")
REVIEW_ACTIONS = ("claim", "release", "confirm", "override", "request_information")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB}


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint(_in("role", ROLES), name="ck_users_role"),)

    user_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    username: Mapped[str] = mapped_column(String(48), unique=True, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    failed_logins: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class ApiToken(Base):
    """Only the SHA-256 digest of a bearer token is stored."""

    __tablename__ = "api_tokens"

    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class Claim(Base):
    __tablename__ = "claims"
    __table_args__ = (CheckConstraint(_in("status", CLAIM_STATUSES), name="ck_claims_status"),)

    claim_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), nullable=False, index=True)
    policy_id_declared: Mapped[str] = mapped_column(String(48), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class Submission(Base):
    """Idempotent intake record: (submitted_by, idempotency_key) is unique; the request hash detects reuse
    of a key with a different body."""

    __tablename__ = "submissions"
    __table_args__ = (UniqueConstraint("submitted_by", "idempotency_key", name="uq_submissions_idem"),)

    submission_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.claim_id"), nullable=False, index=True)
    submitted_by: Mapped[str] = mapped_column(ForeignKey("users.user_id"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(80), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = _now()


class ArtifactRow(Base):
    __tablename__ = "artifacts"

    artifact_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.claim_id"), nullable=False, index=True)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.submission_id"), nullable=False)
    role: Mapped[str] = mapped_column(String(24), nullable=False)
    media_type: Mapped[str] = mapped_column(String(64), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(200), nullable=False)
    declared_name: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = _now()


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    __table_args__ = (
        CheckConstraint(_in("status", JOB_STATUSES), name="ck_jobs_status"),
        CheckConstraint("attempts >= 0 AND attempts <= max_attempts", name="ck_jobs_attempts"),
        # At most one unfinished job per claim.
        Index("uq_jobs_active_claim", "claim_id", unique=True,
              postgresql_where=text("status IN ('queued', 'running', 'retry_wait')")),
        Index("ix_jobs_ready", "status", "available_at"),
    )

    job_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.claim_id"), nullable=False)
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.submission_id"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    available_at: Mapped[datetime] = _now()
    lease_owner: Mapped[str | None] = mapped_column(String(80))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(40))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class Run(Base):
    """One processing attempt of a job. Never reused; a retry creates a new run."""

    __tablename__ = "runs"

    run_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("processing_jobs.job_id"), nullable=False, index=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.claim_id"), nullable=False, index=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    pipeline_version: Mapped[str] = mapped_column(String(40), nullable=False)
    stages: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    errors: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    started_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EvidenceSnapshotRow(Base):
    __tablename__ = "evidence_snapshots"

    snapshot_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.run_id"), nullable=False, unique=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.claim_id"), nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(String(40), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    frozen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = _now()


class AutomatedDecision(Base):
    """The published automated outcome of one run (or its validator-rejected safe state). Immutable."""

    __tablename__ = "automated_decisions"

    decision_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.run_id"), nullable=False, unique=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.claim_id"), nullable=False, index=True)
    snapshot_id: Mapped[str | None] = mapped_column(ForeignKey("evidence_snapshots.snapshot_id"))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    disposition: Mapped[str | None] = mapped_column(String(16))
    route: Mapped[str | None] = mapped_column(String(16))
    fraud_risk: Mapped[str | None] = mapped_column(String(16))
    eligible_amount_eur: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    validator_status: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _now()


class ReviewTask(Base):
    __tablename__ = "review_tasks"
    __table_args__ = (
        CheckConstraint(_in("status", TASK_STATUSES), name="ck_tasks_status"),
        CheckConstraint("queue IN ('human_review', 'fraud_review')", name="ck_tasks_queue"),
        Index("uq_tasks_open_per_decision", "decision_id", unique=True,
              postgresql_where=text("status <> 'resolved'")),
        Index("ix_tasks_queue_status", "queue", "status"),
    )

    task_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.claim_id"), nullable=False, index=True)
    decision_id: Mapped[str] = mapped_column(ForeignKey("automated_decisions.decision_id"), nullable=False)
    queue: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_codes: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    assigned_to: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class ReviewAction(Base):
    """Append-only reviewer actions. A final human decision is a `confirm` or `override` row."""

    __tablename__ = "review_actions"
    __table_args__ = (
        CheckConstraint(_in("action", REVIEW_ACTIONS), name="ck_actions_action"),
        CheckConstraint("action <> 'override' OR char_length(reason) >= 20", name="ck_actions_override_reason"),
    )

    action_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("review_tasks.task_id"), nullable=False, index=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.claim_id"), nullable=False, index=True)
    decision_id: Mapped[str] = mapped_column(ForeignKey("automated_decisions.decision_id"), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    final_disposition: Mapped[str | None] = mapped_column(String(16))
    eligible_amount_eur: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    cited_evidence_ids: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    cited_clause_ids: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    task_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = _now()


class AuditEvent(Base):
    """Hash-chained, append-only. Appends are serialised with a transaction-scoped advisory lock."""

    __tablename__ = "audit_events"

    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    claim_id: Mapped[str | None] = mapped_column(String(48), index=True)
    run_id: Mapped[str | None] = mapped_column(String(60))
    actor: Mapped[str] = mapped_column(String(80), nullable=False)
    stage: Mapped[str] = mapped_column(String(40), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    payload_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    event_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)


IMMUTABLE_TABLES = ("evidence_snapshots", "automated_decisions", "review_actions", "audit_events")
