"""Builds the official `consistency` and `fraud` sections from promoted evidence.

Coverage, fraud and routing are separate questions (architecture 8.1): this module reports
contradictions and a triage index; it never decides coverage or route.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import yaml

from ..domain.evidence import ConsistencySection, Evidence, FraudSection, IssueDetail, SignalDetail
from ..domain.policy import Clause
from ..paths import CONFIG_DIR
from . import rules
from .materiality import RISK_INPUTS, Path, deciding_path, is_material


@dataclass(frozen=True)
class FraudConfig:
    rule_version: str
    method: str
    medium: float
    high: float
    abs_tol: Decimal
    rel_tol: Decimal
    severe_ratio: Decimal
    weights: dict[str, float]

    @classmethod
    def load(cls) -> FraudConfig:
        raw = yaml.safe_load((CONFIG_DIR / "fraud-rules.yaml").read_text(encoding="utf-8"))
        t = raw["amount_tolerance"]
        return cls(raw["rule_version"], raw["method"], float(raw["thresholds"]["medium"]),
                   float(raw["thresholds"]["high"]), Decimal(t["absolute_eur"]), Decimal(str(t["relative"])),
                   Decimal(str(t["severe_ratio"])), {k: float(v) for k, v in raw["weights"].items()})


@dataclass(frozen=True)
class Assessment:
    path: Path
    consistency: ConsistencySection
    fraud: FraudSection
    trace: list[dict]  # every finding with its materiality decision, for the audit trace


def _band(score: float, cfg: FraudConfig) -> str:
    return "high" if score >= cfg.high else "medium" if score >= cfg.medium else "low"


def assess(evidence: list[Evidence], applicable_clauses: list[Clause], cfg: FraudConfig) -> Assessment:
    facts = rules.Facts(evidence)
    t = facts.one("incident_type")
    path = deciding_path(t.value if t else None, applicable_clauses)

    findings = (rules.document_predates_incident(facts)
                + rules.amount_mismatch(facts, cfg.abs_tol, cfg.rel_tol, cfg.severe_ratio)
                + rules.incident_type_conflict(facts) + rules.damage_zone_conflict(facts) + rules.image_findings(facts) + rules.raster_findings(facts)
                + rules.failed_extraction(facts)
                + rules.reliability(facts))

    details: list[IssueDetail] = []
    signals: list[SignalDetail] = []
    trace: list[dict] = []
    for fnd in findings:
        material = is_material(path, set(fnd.contested_facts))
        if not material:
            materiality, reason = "non_material", (
                f"Contested facts {sorted(fnd.contested_facts)} are not inputs of the deciding "
                f"{path} rule; recorded for review, no effect on this outcome.")
        elif fnd.category == "contradiction":
            materiality, reason = "material", f"Contested facts are inputs of the deciding {path} rule."
        else:
            materiality, reason = "ambiguous", f"Reliability of an input of the deciding {path} rule is in doubt."
        details.append(IssueDetail(code=fnd.code, severity=fnd.severity, materiality=materiality,
                                   evidence_ids=list(fnd.evidence_ids), explanation=fnd.explanation,
                                   materiality_reason=reason))
        weight = cfg.weights.get(fnd.code, 0.0)
        if weight > 0:
            signals.append(SignalDetail(code=fnd.code, weight=weight, materiality=materiality,
                                        evidence_ids=list(fnd.evidence_ids), explanation=fnd.explanation))
        trace.append({"code": fnd.code, "category": fnd.category, "materiality": materiality,
                      "contested_facts": sorted(fnd.contested_facts), "evidence_ids": list(fnd.evidence_ids),
                      "reason": reason})

    if any(d.materiality == "material" for d in details):
        status = "inconsistent"
    elif any(d.materiality == "ambiguous" for d in details):
        status = "ambiguous"
    else:
        status = "consistent"
    consistency = ConsistencySection(
        status=status,
        issues=[("" if d.materiality != "non_material" else "[non-material] ") + f"{d.code}: {d.explanation}"
                for d in details],
        issue_evidence_ids=sorted({i for d in details for i in d.evidence_ids}),
        issue_details=details,
    )

    # Triage index: noisy-or over signals that can affect this outcome. Non-material signals are
    # reported with their weight but do not enter the score (ADR-0002).
    scored = [s for s in signals if s.materiality != "non_material"]
    keep = 1.0
    for s in scored:
        keep *= 1.0 - s.weight
    score = round(1.0 - keep, 4)
    needed = RISK_INPUTS.get(path, frozenset())
    missing = sorted(f for f in needed if not facts.has(f)) if path != "unmapped" else ["deciding_rule"]
    signal_text = [("" if s.materiality != "non_material" else "[non-material] ") + f"{s.code}: {s.explanation}"
                   for s in signals]
    if missing and score < cfg.medium:
        # Placeholder 0.0 is only valid together with status=unavailable; consumers must read it as unknown.
        fraud = FraudSection(score=0.0, signals=signal_text, status="unavailable", risk_band="unknown", method=cfg.method,
                             unavailable_reason=f"missing inputs for risk rules: {', '.join(missing)}",
                             signal_details=signals,
                             supporting_evidence_ids=sorted({i for s in signals for i in s.evidence_ids}))
    else:
        fraud = FraudSection(
            score=score,
            signals=signal_text, status="evaluated", risk_band=_band(score, cfg), method=cfg.method, signal_details=signals,
            supporting_evidence_ids=sorted({i for s in signals for i in s.evidence_ids}),
            unavailable_reason=(f"partial: missing {', '.join(missing)}" if missing else None))
    return Assessment(path, consistency, fraud, trace)
