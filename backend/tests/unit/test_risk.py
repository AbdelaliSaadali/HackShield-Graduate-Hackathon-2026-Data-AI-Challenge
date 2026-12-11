"""Unit tests for materiality (ADR-0002) and the fraud triage index."""

from __future__ import annotations

from app.domain.evidence import Evidence
from app.policy.registry import PolicyRegistry
from app.risk.assess import FraudConfig, assess
from app.risk.materiality import PATH_INPUTS, deciding_path, is_material

REG = PolicyRegistry.load()
CLAUSES = list(REG.contract_clauses("auto-policy-synthetic"))
CFG = FraudConfig.load()


def ev(field, value, src="form", eid=None):
    return Evidence(evidence_id=eid or f"ev-{src}-{field.replace('_', '-')}", source_type=src,
                    source_ref=f"artifact:art-1#{field}", confidence=0.9, claim=f"{field}",
                    attributes={"field": field, "value": value, "quality_flags": []})


def applicable(itype):
    return [c for c in CLAUSES if c.rule.kind not in ("coverage", "exclusion") or itype in c.rule.incident_types]


def base(itype="collision", declared="1000.00", repair="1000.00", doc_date="2026-05-02", inc="2026-05-01"):
    out = [ev("incident_type", itype), ev("incident_date", inc), ev("declared_amount", declared),
           ev("incident_description", "x"), ev("description_event_terms", {})]
    if repair is not None:
        out += [ev("repair_amount_total", repair, "pdf"), ev("document_date", doc_date, "pdf")]
    return out


def test_deciding_path_from_rules_not_claim():
    assert deciding_path("mechanical_failure", applicable("mechanical_failure")) == "exclusion"
    assert deciding_path("collision", applicable("collision")) == "coverage"
    assert deciding_path("hail", applicable("hail")) == "unmapped"


def test_submission_integrity_is_input_of_every_path():
    for path, inputs in PATH_INPUTS.items():
        assert "submission_integrity" in inputs, path
    assert is_material("unmapped", {"anything"})


def test_consistent_claim_scores_zero_and_low():
    a = assess(base(), applicable("collision"), CFG)
    assert a.consistency.status == "consistent" and a.fraud.status == "evaluated"
    assert a.fraud.score == 0.0 and a.fraud.risk_band == "low"


def test_noisy_or_combination_and_bands():
    a = assess(base(declared="9000.00", doc_date="2026-04-01"), applicable("collision"), CFG)
    w = CFG.weights
    expected = 1 - (1 - w["DOCUMENT_PREDATES_INCIDENT"]) * (1 - w["AMOUNT_MISMATCH_SEVERE"])
    assert abs(a.fraud.score - round(expected, 4)) < 1e-6 and a.fraud.risk_band == "high"
    assert a.consistency.status == "inconsistent"


def test_non_material_signals_do_not_score_but_stay_visible():
    a = assess(base(itype="mechanical_failure", declared="9000.00", doc_date="2026-04-01"),
               applicable("mechanical_failure"), CFG)
    assert a.fraud.score == 0.0 and a.consistency.status == "consistent"
    assert len(a.consistency.issues) == 2 and all(s.startswith("[non-material]") for s in a.consistency.issues)
    assert all(t["materiality"] == "non_material" and t["reason"] for t in a.trace)


def test_missing_risk_inputs_make_fraud_unavailable_not_low():
    a = assess(base(repair=None), applicable("collision"), CFG)
    assert a.fraud.status == "unavailable" and a.fraud.risk_band == "unknown"


def test_injection_signal_is_not_downgraded_on_exclusion_path():
    evs = base(itype="mechanical_failure") + [ev("untrusted_instruction", ["ignore previous"], "pdf")]
    a = assess(evs, applicable("mechanical_failure"), CFG)
    assert {d.code: d.materiality for d in a.consistency.issue_details}["UNTRUSTED_INSTRUCTION"] != "non_material"
