"""Blind deterministic arbiter (architecture section 9).

SOLE INPUT: the canonical bytes of one frozen, validated EvidenceStore snapshot.
ALLOWED IMPORTS: the standard library (hashlib, decimal, datetime) and `app.domain` only.
No file I/O, database, network, raw artifacts, extractors, registry, model clients or subprocesses
(enforced by tests/security/test_blind_arbiter.py, statically and at runtime).

Precedence (architecture 9.2), first match wins:
  1. unusable snapshot / unresolved policy binding        -> undetermined + human_review
  2. material contradiction (consistency=inconsistent)   -> undetermined + fraud_review (C-04)
  3. missing required evidence (C-03)                    -> undetermined + human_review
  4. unreliable evidence, unassessed or elevated risk    -> undetermined + human/fraud review
  5. applicable exclusion, low risk                       -> not_covered + automatic
  6. applicable coverage, verified amounts, low risk      -> covered + automatic
  7. anything else                                        -> undetermined + human_review
"""

from __future__ import annotations

import hashlib
from decimal import ROUND_HALF_UP, Decimal

from ..domain.decisions import Assertion, DecisionProposal
from ..domain.evidence import Evidence, OfficialEvidenceStore

RULE_VERSION = "arbiter-rules-v1"
CENT = Decimal("0.01")


class _View:
    """Read-only typed accessors over the snapshot."""

    def __init__(self, store: OfficialEvidenceStore):
        self.store = store

    def ev(self, field: str) -> Evidence | None:
        found = self.store.by_field(field)
        return found[0] if len(found) == 1 else None

    def all(self, field: str) -> list[Evidence]:
        return self.store.by_field(field)

    def clauses(self) -> list[Evidence]:
        return [e for e in self.store.by_field("contract_clause")
                if e.attributes.get("retrieval", {}).get("rule_match") is True]

    def clause_of_kind(self, kind: str, incident_type: str | None = None) -> Evidence | None:
        for e in self.clauses():
            v = e.value
            if v["kind"] == kind and (incident_type is None or incident_type in v["incident_types"]):
                return e
        return None


def _cid(clause_ev: Evidence | None) -> tuple[str, ...]:
    return (clause_ev.value["clause_id"],) if clause_ev is not None else ()


def _ids(*evs: Evidence | None) -> tuple[str, ...]:
    return tuple(dict.fromkeys(e.evidence_id for e in evs if e is not None))


def arbitrate_canonical(canonical: bytes) -> DecisionProposal:
    """Entry point used by the pipeline: hash and parse the frozen bytes, then decide."""
    store = OfficialEvidenceStore.model_validate_json(canonical)
    return arbitrate(store, hashlib.sha256(canonical).hexdigest())


def arbitrate(store: OfficialEvidenceStore, snapshot_sha256: str) -> DecisionProposal:
    v = _View(store)
    inc_type, inc_date, binding = v.ev("incident_type"), v.ev("incident_date"), v.ev("policy_binding")
    manifest = v.ev("attachment_manifest")
    itype = inc_type.value if inc_type else None
    fraud, cons = store.fraud, store.consistency
    risk = fraud.risk_band if fraud.status == "evaluated" else "unknown"
    score = fraud.score if fraud.status == "evaluated" else None
    exclusion = v.clause_of_kind("exclusion", itype)
    coverage = v.clause_of_kind("coverage", itype)
    deciding = exclusion or coverage
    review_clause = v.clause_of_kind("fraud_review")
    evidence_clause = v.clause_of_kind("evidence_requirement")
    deductible_clause = v.clause_of_kind("deductible")
    non_material = [d for d in cons.issue_details if d.materiality == "non_material"]

    def result(disposition, route, assertions, reasons, amount=None) -> DecisionProposal:
        cited = [store.get(i) for a in assertions for i in a.evidence_ids]
        confs = [e.confidence for e in cited if e is not None] or [0.0]
        confidence = min(confs) if route == "automatic" else round(min(confs) * 0.6, 4)
        if non_material:
            reasons = reasons + ("NON_MATERIAL_ISSUES_RECORDED",)
        return DecisionProposal(
            claim_id=store.claim_id, run_id=store.run_id, snapshot_sha256=snapshot_sha256,
            disposition=disposition, route=route, fraud_risk=risk, fraud_status=fraud.status, fraud_score=score,
            assertions=tuple(assertions), eligible_amount_eur=amount, reason_codes=reasons,
            confidence=confidence, rule_version=RULE_VERSION,
            explanation=_explain(disposition, route, assertions, amount, non_material))

    # 1. Snapshot usability and policy binding
    if inc_type is None or inc_date is None or binding is None or manifest is None:
        return result("undetermined", "human_review",
                      [Assertion(predicate="MISSING_REQUIRED_EVIDENCE", value="core_claim_facts",
                                 evidence_ids=_ids(manifest, binding), clause_ids=_cid(evidence_clause))],
                      ("SNAPSHOT_INCOMPLETE",))
    if binding.value["status"] != "bound":
        return result("undetermined", "human_review",
                      [Assertion(predicate="POLICY_BINDING_UNRESOLVED", value=binding.value["status"],
                                 evidence_ids=_ids(binding, inc_date), clause_ids=_cid(deciding))],
                      ("POLICY_BINDING_UNRESOLVED",))

    # 2. Material contradictions -> fraud review (never a coverage conclusion, never an accusation)
    if cons.status == "inconsistent":
        material = [d for d in cons.issue_details if d.materiality == "material"]
        asserts = [Assertion(predicate="MATERIAL_CONTRADICTION", value=d.code, evidence_ids=tuple(d.evidence_ids),
                             clause_ids=_cid(review_clause)) for d in material]
        if deciding is not None:
            asserts.append(Assertion(predicate="COVERAGE_CONDITION_UNRESOLVED", value=deciding.value["clause_id"],
                                     evidence_ids=tuple(dict.fromkeys(i for d in material for i in d.evidence_ids)),
                                     clause_ids=_cid(deciding)))
        return result("undetermined", "fraud_review", asserts, ("MATERIAL_CONTRADICTION", "C04_REVIEW_REQUIRED"))

    # 3. Completeness (C-03): evidence required by the deciding clause
    if deciding is not None:
        missing = [f for f in deciding.value["required_evidence"] if not store.by_field(f)]
        if missing:
            asserts = [Assertion(predicate="MISSING_REQUIRED_EVIDENCE", value=f, evidence_ids=_ids(manifest),
                                 clause_ids=_cid(evidence_clause)) for f in missing]
            reasons = ("MISSING_REQUIRED_EVIDENCE",)
            if fraud.status != "evaluated":
                asserts.append(Assertion(predicate="FRAUD_UNASSESSED", value="missing_inputs",
                                         evidence_ids=_ids(manifest), clause_ids=_cid(evidence_clause)))
                reasons += ("FRAUD_UNASSESSED",)
            return result("undetermined", "human_review", asserts, reasons)

    # 4. Reliability, unknown or elevated risk
    if cons.status == "ambiguous":
        amb = [d for d in cons.issue_details if d.materiality == "ambiguous"]
        asserts = [Assertion(predicate="EVIDENCE_UNRELIABLE", value=d.code, evidence_ids=tuple(d.evidence_ids),
                             clause_ids=_cid(evidence_clause)) for d in amb]
        route = "fraud_review" if risk == "high" else "human_review"
        return result("undetermined", route, asserts, ("EVIDENCE_UNRELIABLE",))
    if fraud.status != "evaluated":
        return result("undetermined", "human_review",
                      [Assertion(predicate="FRAUD_UNASSESSED", value="risk_inputs_unavailable",
                                 evidence_ids=_ids(manifest), clause_ids=_cid(evidence_clause))],
                      ("FRAUD_UNASSESSED",))
    if risk != "low":
        sig_ids = tuple(fraud.supporting_evidence_ids) or _ids(manifest)
        route = "fraud_review" if risk == "high" else "human_review"
        return result("undetermined", route,
                      [Assertion(predicate="FRAUD_RISK_TRIAGE", value=risk, evidence_ids=sig_ids,
                                 clause_ids=_cid(review_clause))], ("ELEVATED_RISK_TRIAGE",))

    policy = binding.value
    # 5. Supported exclusion
    if exclusion is not None:
        terms = v.ev("description_event_terms")
        return result("not_covered", "automatic", [
            Assertion(predicate="POLICY_BOUND", value=policy["policy_id"], evidence_ids=_ids(binding, inc_date)),
            Assertion(predicate="INCIDENT_TYPE", value=itype, evidence_ids=_ids(inc_type)),
            Assertion(predicate="EXCLUSION_APPLIES", value=itype, evidence_ids=_ids(inc_type, terms),
                      clause_ids=_cid(exclusion)),
        ], ("EXCLUDED_EVENT",))

    # 6. Supported coverage with deterministic amount
    in_period = policy["effective_from"] <= inc_date.value <= policy["effective_to"]  # ISO dates sort lexically
    if coverage is not None and in_period and coverage.value["coverage"] in policy["coverage"]:
        amount_ev = v.ev("repair_amount_total")
        if amount_ev is not None and deductible_clause is not None:
            repair = Decimal(amount_ev.value)
            deductible = Decimal(policy["deductible_eur"])
            eligible = max(repair - deductible, Decimal("0")).quantize(CENT, rounding=ROUND_HALF_UP)
            c01, c05 = _cid(coverage), _cid(deductible_clause)
            return result("covered", "automatic", [
                Assertion(predicate="POLICY_BOUND", value=policy["policy_id"], evidence_ids=_ids(binding, inc_date)),
                Assertion(predicate="INCIDENT_DATE_IN_POLICY_PERIOD", value=inc_date.value,
                          evidence_ids=_ids(inc_date, binding), clause_ids=c01),
                Assertion(predicate="INCIDENT_TYPE", value=itype, evidence_ids=_ids(inc_type)),
                Assertion(predicate="COVERAGE_INCLUDES", value=coverage.value["coverage"],
                          evidence_ids=_ids(binding, inc_type), clause_ids=c01),
                Assertion(predicate="REPAIR_AMOUNT", value=str(repair), evidence_ids=_ids(amount_ev)),
                Assertion(predicate="DEDUCTIBLE", value=str(deductible), evidence_ids=_ids(binding), clause_ids=c05),
                Assertion(predicate="ELIGIBLE_AMOUNT", value=str(eligible), evidence_ids=_ids(amount_ev, binding),
                          clause_ids=c05),
            ], ("COVERED_EVENT", "DEDUCTIBLE_APPLIED"), amount=eligible)

    # 7. Fallback
    return result("undetermined", "human_review",
                  [Assertion(predicate="COVERAGE_CONDITION_UNRESOLVED",
                             value=deciding.value["clause_id"] if deciding else "no_applicable_clause",
                             evidence_ids=_ids(inc_type, binding), clause_ids=_cid(deciding))],
                  ("NO_SUPPORTED_AUTOMATIC_OUTCOME",))


_TEMPLATES = {
    "POLICY_BOUND": "Policy {value} is in force on the declared incident date [{ev}].",
    "INCIDENT_DATE_IN_POLICY_PERIOD": "The declared incident date {value} lies within the policy period [{ev}; {cl}].",
    "INCIDENT_TYPE": "The declared incident type is {value} [{ev}].",
    "COVERAGE_INCLUDES": "The policy includes {value} coverage for this event type [{ev}; {cl}].",
    "COVERAGE_CONDITION_UNRESOLVED": "The conditions of clause {value} cannot be confirmed from the evidence [{ev}; {cl}].",
    "EXCLUSION_APPLIES": "Event type {value} is excluded by the contract [{ev}; {cl}].",
    "REPAIR_AMOUNT": "The repair document total is {value} EUR [{ev}].",
    "DEDUCTIBLE": "The policy deductible is {value} EUR [{ev}; {cl}].",
    "ELIGIBLE_AMOUNT": "Eligible amount = repair total minus deductible = {value} EUR [{ev}; {cl}].",
    "MISSING_REQUIRED_EVIDENCE": "Required evidence is missing: {value}. Missing evidence is not proof of fraud [{ev}; {cl}].",
    "MATERIAL_CONTRADICTION": "Material contradiction {value} requires investigation; this is not a finding of fraud [{ev}; {cl}].",
    "FRAUD_RISK_TRIAGE": "Risk triage band is {value}; a triage index is not proof of fraud [{ev}; {cl}].",
    "FRAUD_UNASSESSED": "Fraud risk could not be assessed ({value}); it is unknown, not low [{ev}; {cl}].",
    "POLICY_BINDING_UNRESOLVED": "Policy binding is {value}; coverage cannot be decided automatically [{ev}; {cl}].",
    "EVIDENCE_UNRELIABLE": "Evidence reliability issue {value} needs verification [{ev}; {cl}].",
}

_HEAD = {
    ("covered", "automatic"): "Covered.",
    ("not_covered", "automatic"): "Not covered.",
    ("undetermined", "human_review"): "Undetermined: routed to human review.",
    ("undetermined", "fraud_review"): "Undetermined: routed to fraud review (investigation request, not an accusation).",
}


def _explain(disposition, route, assertions, amount, non_material) -> str:
    parts = [_HEAD.get((disposition, route), f"{disposition} / {route}.")]
    for a in assertions:
        parts.append(_TEMPLATES[a.predicate].format(value=a.value, ev=", ".join(a.evidence_ids) or "-",
                                                    cl=", ".join(a.clause_ids) or "-"))
    if non_material:
        parts.append("Recorded, not decisive for this outcome: " + "; ".join(d.code for d in non_material) + ".")
    return " ".join(parts)[:1200]
