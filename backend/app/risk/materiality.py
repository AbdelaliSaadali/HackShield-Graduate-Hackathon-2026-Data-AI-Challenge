"""ADR-0002: materiality of contradictions.

An issue is MATERIAL when a fact it contests is an input of the contractual rule that decides the
case. The deciding rule is chosen from trusted clause rules and the declared incident type only:

- exclusion path: an applicable exclusion clause covers the declared incident type (C-02 evaluates
  the nature of the event: incident type and the claimant's description of it);
- coverage path: an applicable coverage clause covers the incident type (C-01 needs dates, amounts,
  damage and the repair evidence);
- unmapped: no clause maps the incident type, so every fact is treated as material (fail safe).

Non-material issues are never dropped: they stay in `consistency.issues`, `issue_details`,
`fraud.signal_details` and the audit trace, with the reason they do not affect this outcome.
"""

from __future__ import annotations

from typing import Literal

from ..domain.policy import Clause

Path = Literal["exclusion", "coverage", "unmapped"]

PATH_INPUTS: dict[str, frozenset[str]] = {
    # "submission_integrity" is contested by any attempt to steer automated processing; it is an
    # input of every path, so such an attempt can never be classified as non-material.
    "exclusion": frozenset({"incident_type", "incident_description", "description_event_terms",
                            "submission_integrity"}),
    "coverage": frozenset({
        "incident_date", "incident_type", "incident_description", "description_event_terms", "declared_amount",
        "repair_amount_total", "repair_amount_conflict", "document_date", "document_kind", "document_status",
        "declared_zones", "repaired_zones", "declared_severity", "untrusted_instruction", "submission_integrity",
        "image_damage_observation", "image_damage_detection",
    }),
}

# Facts the fraud triage needs before it may report a risk level for each path.
RISK_INPUTS: dict[str, frozenset[str]] = {
    "exclusion": frozenset({"incident_type", "description_event_terms"}),
    "coverage": frozenset({"incident_date", "declared_amount", "repair_amount_total", "document_date"}),
}


def deciding_path(incident_type: str | None, clauses: list[Clause]) -> Path:
    if incident_type is None:
        return "unmapped"
    if any(c.rule.kind == "exclusion" and incident_type in c.rule.incident_types for c in clauses):
        return "exclusion"
    if any(c.rule.kind == "coverage" and incident_type in c.rule.incident_types for c in clauses):
        return "coverage"
    return "unmapped"


def is_material(path: Path, contested_facts: set[str]) -> bool:
    if path == "unmapped":
        return True
    return bool(contested_facts & PATH_INPUTS[path])
