"""Official-compatible EvidenceStore models (architecture section 3.3).

`OfficialEvidenceStore` mirrors `contracts/evidence-store.schema.json` exactly for the
required keys, and adds only optional, documented extensions (`fraud.status`,
`fraud.signal_details`, `consistency.issue_details`, ...). The JSON Schema file remains
the final authority; `evidence.snapshot.validate_official_schema` checks every snapshot
against it before freezing.

These models are pure data: no I/O, no file paths, no network.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

EVIDENCE_ID_PATTERN = r"^ev-[a-z0-9-]+$"
CLAUSE_ID_PATTERN = r"^C-\d{2}$"

SourceType = Literal["form", "image", "pdf", "audio", "contract"]
ConsistencyStatus = Literal["consistent", "ambiguous", "inconsistent"]
FraudStatus = Literal["evaluated", "unavailable"]
Materiality = Literal["material", "non_material", "ambiguous"]


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str = Field(pattern=EVIDENCE_ID_PATTERN, max_length=96)
    source_type: SourceType
    source_ref: str = Field(max_length=200)
    claim: str = Field(min_length=1, max_length=300)
    confidence: float = Field(ge=0.0, le=1.0)
    attributes: dict[str, Any] = Field(default_factory=dict)

    @field_validator("source_ref")
    @classmethod
    def _opaque_ref(cls, v: str) -> str:
        # source_ref must be an opaque internal reference, never a filesystem path or URL.
        lowered = v.lower()
        if v.startswith(("/", "\\", "~")) or ".." in v or "://" in lowered or ":\\" in v:
            raise ValueError("source_ref must be an opaque reference, not a path or URL")
        return v

    @property
    def field(self) -> str | None:
        f = self.attributes.get("field")
        return f if isinstance(f, str) else None

    @property
    def value(self) -> Any:
        return self.attributes.get("value")


class SignalDetail(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    weight: float = Field(ge=0.0, le=1.0)
    materiality: Materiality
    evidence_ids: list[str]
    explanation: str = Field(max_length=300)


class FraudSection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Official required keys
    score: float = Field(ge=0.0, le=1.0)
    signals: list[str]
    # Team extensions (optional per official schema)
    status: FraudStatus
    risk_band: Literal["low", "medium", "high", "unknown"]
    method: str
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    signal_details: list[SignalDetail] = Field(default_factory=list)
    unavailable_reason: str | None = None


class IssueDetail(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    severity: Literal["low", "medium", "high"]
    materiality: Materiality
    evidence_ids: list[str]
    explanation: str = Field(max_length=300)
    materiality_reason: str = Field(max_length=300)


class ConsistencySection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Official required keys
    status: ConsistencyStatus
    issues: list[str]
    # Team extensions
    issue_evidence_ids: list[str] = Field(default_factory=list)
    issue_details: list[IssueDetail] = Field(default_factory=list)


class OfficialEvidenceStore(BaseModel):
    """The ONLY input of the blind arbiter."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    claim_id: str = Field(min_length=1, max_length=64)
    domain: Literal["auto"]
    evidences: list[Evidence]
    fraud: FraudSection
    consistency: ConsistencySection
    # Team extension: identifies the run without exposing any raw location.
    run_id: str = Field(min_length=1, max_length=64)

    def get(self, evidence_id: str) -> Evidence | None:
        for e in self.evidences:
            if e.evidence_id == evidence_id:
                return e
        return None

    def by_field(self, field: str) -> list[Evidence]:
        return [e for e in self.evidences if e.field == field]

    def first(self, field: str) -> Evidence | None:
        found = self.by_field(field)
        return found[0] if found else None

    def ids(self) -> set[str]:
        return {e.evidence_id for e in self.evidences}
