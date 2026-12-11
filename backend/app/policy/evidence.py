"""Trusted contract-type evidence derived from the registry (policy binding and clauses).

Everything the blind arbiter needs about the policy must be in the snapshot, because the arbiter
cannot query the registry (architecture section 9.1).
"""

from __future__ import annotations

from ..domain.evidence import Evidence
from ..domain.policy import PolicyBinding
from .retrieval import RetrievedClause


def binding_evidence(binding: PolicyBinding, declared_policy_id: str) -> Evidence:
    p = binding.policy
    value: dict = {"status": binding.status, "policy_id": declared_policy_id}
    if p is not None:
        value.update(policy_id=p.policy_id, version=p.version, product=p.product,
                     effective_from=p.effective_from.isoformat(), effective_to=p.effective_to.isoformat(),
                     coverage=list(p.coverage), deductible_eur=str(p.deductible_eur), contract_id=p.contract_id)
    ref = f"policy:{declared_policy_id}" + (f"/version:{p.version}" if p else "")
    claim = (f"Policy {declared_policy_id} is in force on the incident date (version {p.version})."
             if binding.status == "bound" else f"Policy binding status: {binding.status}. {binding.reason}.")
    return Evidence(evidence_id="ev-policy-binding", source_type="contract", source_ref=ref, claim=claim[:300],
                    confidence=1.0, attributes={"field": "policy_binding", "value": value, "quality_flags": []})


def clause_evidence(rc: RetrievedClause) -> Evidence:
    c = rc.clause
    return Evidence(
        evidence_id=f"ev-contract-{c.clause_id.lower()}",
        source_type="contract",
        source_ref=f"contract:{c.contract_id}/version:{c.contract_version}/clause:{c.clause_id}",
        claim=f"Clause {c.clause_id} ({c.title}) of contract {c.contract_id} {c.contract_version}.",
        confidence=1.0,
        attributes={
            "field": "contract_clause",
            "value": {
                "clause_id": c.clause_id, "kind": c.rule.kind, "title": c.title,
                "contract_id": c.contract_id, "contract_version": c.contract_version,
                "text_sha256": c.text_sha256, "incident_types": list(c.rule.incident_types),
                "coverage": c.rule.coverage, "required_evidence": list(c.rule.required_evidence),
            },
            "text": c.text,
            "retrieval": {"method": "rule_filter+bm25", "rule_match": rc.rule_match,
                          "bm25_score": rc.bm25_score, "bm25_rank": rc.bm25_rank},
            "quality_flags": [],
        },
    )
