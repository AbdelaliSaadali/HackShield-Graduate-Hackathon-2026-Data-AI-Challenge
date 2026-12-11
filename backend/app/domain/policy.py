"""Trusted policy and contract types (architecture section 7)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ClauseKind = Literal["coverage", "exclusion", "evidence_requirement", "fraud_review", "deductible"]


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    policy_id: str
    version: str
    product: str
    effective_from: date
    effective_to: date
    coverage: tuple[str, ...]
    deductible_eur: Decimal
    contract_id: str
    source_sha256: str


class ClauseRule(BaseModel):
    """Trusted, versioned machine-readable applicability of a clause (configs/policy-rules.yaml)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: ClauseKind
    incident_types: tuple[str, ...] = ()
    coverage: str | None = None  # coverage the clause grants or excludes from
    required_evidence: tuple[str, ...] = ()  # evidence fields this clause needs to be satisfied


class Clause(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    clause_id: str = Field(pattern=r"^C-\d{2}$")
    title: str
    text: str
    text_sha256: str
    contract_id: str
    contract_version: str
    rule: ClauseRule


class PolicyBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["bound", "not_found", "not_in_force", "ambiguous"]
    policy: Policy | None = None
    reason: str
