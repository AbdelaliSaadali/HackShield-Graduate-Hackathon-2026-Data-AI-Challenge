"""Decision contracts (architecture section 3.5, team-proposed).

Assertions use typed predicates so the independent validator can check values against
evidence attributes and the trusted registry, not just string IDs or word overlap.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Disposition = Literal["covered", "not_covered", "undetermined"]
Route = Literal["automatic", "human_review", "fraud_review"]
RiskLevel = Literal["low", "medium", "high", "unknown"]

Predicate = Literal[
    "POLICY_BOUND",                    # value: policy_id
    "INCIDENT_DATE_IN_POLICY_PERIOD",  # value: ISO date
    "INCIDENT_TYPE",                   # value: incident type
    "COVERAGE_INCLUDES",               # value: coverage name
    "COVERAGE_CONDITION_UNRESOLVED",   # value: coverage clause id whose condition is in doubt
    "EXCLUSION_APPLIES",               # value: excluded incident type
    "REPAIR_AMOUNT",                   # value: decimal string EUR
    "DEDUCTIBLE",                      # value: decimal string EUR
    "ELIGIBLE_AMOUNT",                 # value: decimal string EUR
    "MISSING_REQUIRED_EVIDENCE",       # value: missing evidence field
    "MATERIAL_CONTRADICTION",          # value: issue code
    "FRAUD_RISK_TRIAGE",               # value: risk band
    "FRAUD_UNASSESSED",                # value: reason code
    "POLICY_BINDING_UNRESOLVED",       # value: binding status
    "EVIDENCE_UNRELIABLE",             # value: issue code
]


class Assertion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    predicate: Predicate
    value: str
    evidence_ids: tuple[str, ...]
    clause_ids: tuple[str, ...] = ()


class DecisionProposal(BaseModel):
    """Output of the blind arbiter. Never final merely because it parses."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    claim_id: str
    run_id: str
    snapshot_sha256: str
    disposition: Disposition
    route: Route
    fraud_risk: RiskLevel
    fraud_status: Literal["evaluated", "unavailable"]
    fraud_score: float | None
    assertions: tuple[Assertion, ...]
    eligible_amount_eur: Decimal | None
    reason_codes: tuple[str, ...]
    confidence: float = Field(ge=0.0, le=1.0)
    confidence_status: Literal["heuristic"] = "heuristic"
    rule_version: str
    explanation: str = Field(max_length=1200)

    @property
    def needs_human_review(self) -> bool:
        return self.route != "automatic"

    def cited_evidence_ids(self) -> list[str]:
        return list(dict.fromkeys(i for a in self.assertions for i in a.evidence_ids))

    def cited_clause_ids(self) -> list[str]:
        return list(dict.fromkeys(c for a in self.assertions for c in a.clause_ids))


class ValidationFailure(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    level: Literal["L0", "L1", "L2", "L3", "ROUTE"]
    code: str
    detail: str


class ValidationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: bool
    failures: tuple[ValidationFailure, ...] = ()
    checks_run: int = 0
    validator_version: str

    @property
    def error_code(self) -> str | None:
        if self.ok:
            return None
        if any(f.level in ("L1",) for f in self.failures):
            return "citation_invalid"
        return "validator_rejected"
