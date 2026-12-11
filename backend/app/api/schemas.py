"""Documented request/response schemas (rendered in OpenAPI at /docs and docs/api/openapi.json)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ErrorBody(BaseModel):
    code: str = Field(description="Stable machine-readable error code")
    message: str = Field(description="Short human-readable message; never contains internals")
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorBody


# ---------------------------------------------------------------- auth
class LoginRequest(Strict):
    username: str = Field(min_length=1, max_length=48)
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str = Field(description="Opaque bearer token; send as `Authorization: Bearer <token>`")
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    role: str


class Me(BaseModel):
    user_id: str
    username: str
    role: str


class CreateUserRequest(Strict):
    username: str = Field(min_length=3, max_length=48)
    password: str = Field(min_length=12, max_length=256)
    role: Literal["submitter", "reviewer", "investigator", "auditor", "admin"]


# ---------------------------------------------------------------- claims
class ClaimAccepted(BaseModel):
    claim_id: str
    submission_id: str
    job_id: str
    status: str
    replayed: bool = Field(description="True when this response replays an earlier request with the same "
                                       "Idempotency-Key")


class JobInfo(BaseModel):
    job_id: str
    status: Literal["queued", "running", "succeeded", "retry_wait", "dead"]
    attempts: int
    max_attempts: int
    last_error_code: str | None


class ClaimSummary(BaseModel):
    claim_id: str
    status: str
    policy_id_declared: str
    created_at: datetime
    updated_at: datetime
    version: int


class ClaimDetail(ClaimSummary):
    jobs: list[JobInfo] = Field(default_factory=list, description="Staff only")


class DecisionView(BaseModel):
    """Effective decision. Submitters get the outcome only; staff also get fraud triage, citations,
    validator details and the automated payload."""

    claim_id: str
    claim_status: str
    source: Literal["automated", "human_review", "none"]
    decision: str | None
    route: str | None = None
    needs_human_review: bool
    eligible_amount_eur: str | None
    explanation: str | None = None
    fraud_risk: str | None = None
    fraud_score: float | None = None
    clause_citations: list[str] | None = None
    evidence_citations: list[str] | None = None
    validator_status: str | None = None
    automated: dict[str, Any] | None = None


class AutomatedDecisionOut(BaseModel):
    decision_id: str
    run_id: str
    status: str
    disposition: str | None
    route: str | None
    fraud_risk: str | None
    eligible_amount_eur: str | None
    validator_status: str
    snapshot_id: str | None
    created_at: datetime


class ReviewActionOut(BaseModel):
    action_id: str
    task_id: str
    decision_id: str
    actor_user_id: str
    action: str
    final_disposition: str | None
    eligible_amount_eur: str | None
    reason: str
    cited_evidence_ids: list[str]
    cited_clause_ids: list[str]
    task_version: int
    created_at: datetime


class HistoryOut(BaseModel):
    claim_id: str
    effective: dict[str, Any] | None
    automated_decisions: list[AutomatedDecisionOut]
    review_actions: list[ReviewActionOut]


class EvidenceOut(BaseModel):
    claim_id: str
    snapshot_id: str
    sha256: str
    evidence_store: dict[str, Any] = Field(description="Official EvidenceStore document (frozen)")


class AuditEventOut(BaseModel):
    seq: int
    event_id: str
    occurred_at: datetime
    claim_id: str | None
    run_id: str | None
    actor: str
    stage: str
    action: str
    status: str
    payload: dict[str, Any]
    prev_hash: str
    event_hash: str


class AuditOut(BaseModel):
    chain_ok: bool
    events_checked: int
    first_bad_event_id: str | None
    events: list[AuditEventOut]


# ---------------------------------------------------------------- review
class TaskOut(BaseModel):
    task_id: str
    claim_id: str
    decision_id: str
    queue: str
    status: str
    reason_codes: list[str]
    assigned_to: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class VersionedRequest(Strict):
    expected_version: int = Field(ge=1, description="Task version you read; stale versions get 409")


class ReleaseRequest(VersionedRequest):
    reason: str = Field(default="", max_length=1000)


class ReviewDecisionRequest(VersionedRequest):
    action: Literal["confirm", "override", "request_information"]
    reason: str = Field(default="", max_length=2000)
    final_disposition: Literal["covered", "not_covered", "undetermined"] | None = None
    eligible_amount: str | None = Field(default=None, max_length=20, description="Decimal EUR, covered only")
    cited_evidence_ids: list[str] = Field(default_factory=list, max_length=50)
    cited_clause_ids: list[str] = Field(default_factory=list, max_length=20)


class AuditVerifyOut(BaseModel):
    chain_ok: bool
    events_checked: int
    first_bad_event_id: str | None
