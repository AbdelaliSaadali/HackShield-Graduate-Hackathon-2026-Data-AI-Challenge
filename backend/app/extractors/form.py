"""Structured claim-form extractor (architecture section 6.3).

Every fact it emits is a *declaration* by the claimant. Confidence expresses certainty that the
form contains the value, not that the value is true.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ..domain.errors import ErrorCode
from ..domain.proposals import EvidenceProposal, ExtractedClaim
from .base import ExtractionContext, failure, make_proposal
from .text_safety import instruction_patterns, keyword_hits, printable

MAX_FORM_BYTES = 64 * 1024
MAX_DEPTH = 6

SEVERITY_LEXICON = {
    "severe": ("major", "severe", "heavy", "important", "importants", "majeur", "majeurs", "grave", "lourd*"),
    "minor": ("minor", "light", "slight", "small", "low", "leger", "legere", "mineur", "faible"),
}
ZONE_LEXICON = {
    "side": ("lateral", "side", "lateralement", "portiere", "door", "flank"),
    "front": ("front", "frontal", "avant", "bumper", "pare-chocs", "capot", "hood"),
    "rear": ("rear", "arriere", "back", "coffre", "trunk"),
}
EVENT_LEXICON = {
    "collision": ("collision", "impact", "crash", "choc", "accident", "accrochage", "hit", "collided"),
    "mechanical_failure": ("engine", "mechanical", "breakdown", "panne", "moteur", "gearbox", "failure"),
    "theft": ("theft", "stolen", "vol", "vole"),
}


class Incident(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    type: str = Field(pattern=r"^[a-z][a-z_]{1,39}$")
    description: str = Field(min_length=1, max_length=2000)
    location: str | None = Field(default=None, max_length=200)


class ClaimForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(pattern=r"^CLM-[A-Z0-9-]{1,40}$")
    policy_id: str = Field(pattern=r"^POL-[A-Z0-9-]{1,40}$")
    incident: Incident
    estimated_amount_eur: Decimal = Field(ge=0, le=Decimal("10000000"))
    reported_by: str = Field(pattern=r"^[a-z_]{1,32}$")
    attachments: list[str] = Field(default_factory=list, max_length=12)
    declared_at: str | None = Field(default=None, max_length=40)
    domain: str | None = Field(default=None, pattern=r"^auto$")

    @field_validator("estimated_amount_eur", mode="before")
    @classmethod
    def _decimal(cls, v: Any) -> Decimal:
        if isinstance(v, bool):
            raise ValueError("amount must be a number")
        try:
            return Decimal(str(v))
        except InvalidOperation as exc:
            raise ValueError("amount is not a number") from exc


def _depth(obj: Any, level: int = 0) -> int:
    if isinstance(obj, dict):
        return max([level] + [_depth(v, level + 1) for v in obj.values()])
    if isinstance(obj, list):
        return max([level] + [_depth(v, level + 1) for v in obj])
    return level


def _dangerous_keys(obj: Any) -> bool:
    if isinstance(obj, dict):
        return any(k.startswith("__") or k in ("constructor", "prototype") or _dangerous_keys(v)
                   for k, v in obj.items())
    if isinstance(obj, list):
        return any(_dangerous_keys(v) for v in obj)
    return False


def parse_form(content: bytes) -> ClaimForm:
    """Validate raw form bytes. Raises ValueError with a safe message."""
    if len(content) > MAX_FORM_BYTES:
        raise ValueError("form too large")
    try:
        raw = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("form is not valid UTF-8 JSON") from exc
    if not isinstance(raw, dict):
        raise ValueError("form must be a JSON object")
    if _depth(raw) > MAX_DEPTH or _dangerous_keys(raw):
        raise ValueError("form has a forbidden structure")
    try:
        return ClaimForm.model_validate(raw)
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
        raise ValueError(f"form fields invalid: {fields}") from exc


class FormExtractor:
    extractor_id = "form-extractor"
    extractor_version = "1.0.0"
    source_type = "form"

    def extract(self, ctx: ExtractionContext) -> EvidenceProposal:
        try:
            form = parse_form(ctx.content)
        except ValueError as exc:
            return failure(self, ctx, ErrorCode.INVALID_INPUT, str(exc))
        if form.claim_id != ctx.claim_id:
            return failure(self, ctx, ErrorCode.PROVENANCE_INVALID, "form claim_id does not match the run")

        inc = form.incident
        desc = printable(inc.description, 200)
        severity = keyword_hits(inc.description, SEVERITY_LEXICON)
        zones = keyword_hits(inc.description, ZONE_LEXICON)
        events = keyword_hits(inc.description, EVENT_LEXICON)
        declared_severity = next((k for k in ("severe", "minor") if severity.get(k) == "asserted"), "unspecified")
        declared_zones = sorted(k for k, s in zones.items() if s == "asserted")
        flags = ["instruction_like_text"] if instruction_patterns(inc.description) else []

        c: list[ExtractedClaim] = [
            ExtractedClaim(field="claim_reference", value=form.claim_id, locator="#/claim_id", confidence=1.0,
                           statement=f"The form refers to claim {form.claim_id}."),
            ExtractedClaim(field="policy_id_declared", value=form.policy_id, locator="#/policy_id", confidence=1.0,
                           statement=f"The claimant declares policy {form.policy_id}."),
            ExtractedClaim(field="incident_date", value=inc.date.isoformat(), locator="#/incident/date",
                           confidence=1.0, statement=f"The declared incident date is {inc.date.isoformat()}."),
            ExtractedClaim(field="incident_type", value=inc.type, locator="#/incident/type", confidence=1.0,
                           statement=f"The declared incident type is {inc.type}."),
            ExtractedClaim(field="incident_description", value=desc, locator="#/incident/description",
                           confidence=1.0, quality_flags=flags,
                           statement="The form contains a description of the incident.",
                           extra={"length": len(inc.description)}),
            ExtractedClaim(field="declared_severity", value=declared_severity, locator="#/incident/description",
                           confidence=0.8, statement=f"The description declares {declared_severity} damage."),
            ExtractedClaim(field="declared_zones", value=declared_zones, locator="#/incident/description",
                           confidence=0.8,
                           statement=f"The description mentions damage zones: {', '.join(declared_zones) or 'none'}."),
            ExtractedClaim(field="description_event_terms", value=dict(sorted(events.items())),
                           locator="#/incident/description", confidence=0.8,
                           statement="Event terms found in the description, with negation status."),
            ExtractedClaim(field="declared_amount", value=str(form.estimated_amount_eur.quantize(Decimal("0.01"))),
                           locator="#/estimated_amount_eur", confidence=1.0,
                           statement=f"The claimant declares an estimated amount of "
                                     f"{form.estimated_amount_eur.quantize(Decimal('0.01'))} EUR.",
                           extra={"currency": "EUR"}),
            ExtractedClaim(field="reported_by", value=form.reported_by, locator="#/reported_by", confidence=1.0,
                           statement=f"The claim was reported by the {form.reported_by}."),
        ]
        return make_proposal(self, ctx, c, "ok")
