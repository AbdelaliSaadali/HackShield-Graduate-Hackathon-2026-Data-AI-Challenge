"""Typed error taxonomy (architecture section 5.4).

The five organizer-defined states are kept verbatim; additional team codes map onto them.
Data problems are never retried; only codes in TRANSIENT may be retried within budget.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class ErrorCode(StrEnum):
    # Official organizer states (ARCHITECTURE.md of the starter)
    INVALID_INPUT = "invalid_input"
    LOW_QUALITY = "low_quality"
    EXTRACTION_FAILED = "extraction_failed"
    CITATION_INVALID = "citation_invalid"
    NEEDS_HUMAN_REVIEW = "needs_human_review"
    # Team codes
    POLICY_NOT_FOUND = "policy_not_found"
    POLICY_NOT_IN_FORCE = "policy_not_in_force"
    POLICY_VERSION_MISMATCH = "policy_version_mismatch"
    CONTRACT_UNTRUSTED = "contract_untrusted"
    MODEL_UNAVAILABLE = "model_unavailable"
    FRAUD_UNASSESSED = "fraud_unassessed"
    AUTHORIZATION_DENIED = "authorization_denied"
    JOB_TIMEOUT = "job_timeout"
    VERSION_CONFLICT = "version_conflict"
    PROVENANCE_INVALID = "provenance_invalid"
    SNAPSHOT_INTEGRITY = "snapshot_integrity"
    VALIDATOR_REJECTED = "validator_rejected"
    INTERNAL_ERROR = "internal_error"


# Only these may be retried, and only within the configured budget.
TRANSIENT: frozenset[ErrorCode] = frozenset({ErrorCode.MODEL_UNAVAILABLE, ErrorCode.JOB_TIMEOUT})


class StageError(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    stage: str = Field(min_length=1, max_length=64)
    code: ErrorCode
    message: str = Field(max_length=300)
    retryable: bool = False
    artifact_id: str | None = None


class IntakeRejected(Exception):
    """Raised when a claim submission must stop at intake with `invalid_input`."""

    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons
