"""Independent decision validator (architecture sections 9.3, Appendix A).

A DIFFERENT implementation from the arbiter: it never imports `decision.arbiter` and never re-runs
it. It re-derives what it needs from the TRUSTED REGISTRY (policy, clause text and rules), the
provenance sidecar and the artifact manifest, and checks typed values, not words.

Levels (structure inspired by reLU's L1/L2/L3 validator; re-implemented and extended):
  L0 integrity   snapshot hash + official schema, claim/run linkage, provenance, registry match
  L1 existence   cited evidence/clauses exist, clauses retrieved & applicable, explanation ids cited
  L2 coherence   disposition/route/amount/fraud fields agree with each other and the snapshot
  L3 support     each typed assertion is entailed by the cited evidence and the trusted registry
  ROUTE          safety gates recomputed independently (automatic only when fully safe)
Failures are reported, never repaired.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal

import yaml

from ..domain.artifacts import ArtifactManifest
from ..domain.decisions import Assertion, DecisionProposal, ValidationFailure, ValidationResult
from ..domain.evidence import Evidence, OfficialEvidenceStore
from ..domain.policy import Clause
from ..evidence.provenance import ProvenanceSidecar
from ..evidence.snapshot import Snapshot, SnapshotIntegrityError
from ..paths import CONFIG_DIR
from ..policy.amounts import eligible_amount, money
from ..policy.registry import PolicyRegistry, text_sha256

VALIDATOR_VERSION = "validator-v1"
_ID_IN_TEXT = re.compile(r"\b(ev-[a-z0-9-]*[a-z0-9]|C-\d{2})\b")
# Strict citation formats (idea from team OfflineMinds' citation validator: malformed and duplicate
# ids are rejected, never repaired).
_EVIDENCE_ID = re.compile(r"^ev-[a-z0-9]+(?:-[a-z0-9]+)*$")
_CLAUSE_ID = re.compile(r"^C-\d{2}$")
# Quoted passages in an explanation must exist verbatim (after normalisation) in a cited clause or
# cited evidence statement (idea from team CODECOVEN's policy analyser: "the model proposes, the code
# verifies"). Short quotes (< 12 chars) are ignored: they cannot carry a contractual claim.
_QUOTE = re.compile(r"[\"\u201c\u00ab]([^\"\u201d\u00bb]{12,400})[\"\u201d\u00bb]")


def _norm_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().replace("\u2019", "'")
    return re.sub(r"\s+", " ", text).strip()


class _Report:
    def __init__(self) -> None:
        self.failures: list[ValidationFailure] = []
        self.checks = 0

    def check(self, level: str, ok: bool, code: str, detail: str) -> bool:
        self.checks += 1
        if not ok:
            self.failures.append(ValidationFailure(level=level, code=code, detail=detail[:300]))
        return ok


def _thresholds() -> tuple[float, Decimal, Decimal]:
    raw = yaml.safe_load((CONFIG_DIR / "fraud-rules.yaml").read_text(encoding="utf-8"))
    t = raw["amount_tolerance"]
    return float(raw["thresholds"]["medium"]), Decimal(t["absolute_eur"]), Decimal(str(t["relative"]))


class DecisionValidator:
    def __init__(self, registry: PolicyRegistry):
        self.registry = registry
        self.medium, self.abs_tol, self.rel_tol = _thresholds()

    # ------------------------------------------------------------------ entry
    def validate(self, proposal: DecisionProposal, snapshot: Snapshot, sidecar: ProvenanceSidecar,
                 manifest: ArtifactManifest) -> ValidationResult:
        r = _Report()
        try:
            snapshot.verify()
            store = OfficialEvidenceStore.model_validate_json(snapshot.canonical)
        except (SnapshotIntegrityError, ValueError) as exc:
            r.check("L0", False, "snapshot_integrity", str(exc))
            return self._result(r)
        self._integrity(r, proposal, snapshot, store, sidecar, manifest)
        binding = self._registry_binding(store)
        self._existence(r, proposal, store, binding)
        self._coherence(r, proposal, store)
        for a in proposal.assertions:
            self._support(r, a, proposal, store, binding)
        self._route(r, proposal, store, binding)
        return self._result(r)

    @staticmethod
    def _result(r: _Report) -> ValidationResult:
        return ValidationResult(ok=not r.failures, failures=tuple(r.failures), checks_run=r.checks,
                                validator_version=VALIDATOR_VERSION)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _one(store: OfficialEvidenceStore, field: str) -> Evidence | None:
        found = store.by_field(field)
        return found[0] if len(found) == 1 else None

    def _registry_binding(self, store: OfficialEvidenceStore):
        declared = self._one(store, "policy_id_declared")
        inc = self._one(store, "incident_date")
        if declared is None:
            return None
        return self.registry.bind(declared.value, date.fromisoformat(inc.value) if inc else None)

    def _clause(self, binding, clause_id: str) -> Clause | None:
        if binding is None or binding.policy is None:
            return None
        return self.registry.clause(binding.policy.contract_id, clause_id)

    # ------------------------------------------------------------------ L0
    def _integrity(self, r, p, snapshot, store, sidecar, manifest) -> None:
        r.check("L0", p.snapshot_sha256 == snapshot.sha256, "snapshot_hash_mismatch", "proposal is for another snapshot")
        r.check("L0", p.claim_id == store.claim_id == sidecar.claim_id == manifest.claim_id, "claim_scope",
                "claim_id differs between proposal, snapshot, provenance or manifest")
        r.check("L0", p.run_id == store.run_id == sidecar.run_id == manifest.run_id, "run_scope",
                "run_id differs between proposal, snapshot, provenance or manifest")
        trusted_hashes = set(self.registry.source_hashes.values())
        for e in store.evidences:
            rec = sidecar.get(e.evidence_id)
            if not r.check("L0", rec is not None, "provenance_missing", e.evidence_id):
                continue
            r.check("L0", rec.claim_id == store.claim_id and rec.run_id == store.run_id, "provenance_scope",
                    e.evidence_id)
            if rec.origin == "artifact":
                art = manifest.get(rec.artifact_id or "")
                r.check("L0", art is not None and art.sha256 == rec.artifact_sha256 and art.claim_id == store.claim_id,
                        "artifact_hash_mismatch", e.evidence_id)
                r.check("L0", e.attributes.get("provenance", {}).get("artifact_id") == rec.artifact_id,
                        "provenance_forged", e.evidence_id)
            elif rec.origin == "trusted_registry":
                r.check("L0", rec.source_sha256 in trusted_hashes, "untrusted_registry_source", e.evidence_id)
        binding = self._registry_binding(store)
        for e in store.by_field("contract_clause"):
            v = e.value
            c = self._clause(binding, v.get("clause_id", ""))
            if not r.check("L0", c is not None, "clause_not_in_bound_contract", e.evidence_id):
                continue
            rec = sidecar.get(e.evidence_id)
            r.check("L0", rec is not None and rec.origin == "trusted_registry"
                    and rec.source_sha256 == self.registry.contract_sha(binding.policy.contract_id),
                    "clause_source_mismatch", f"{e.evidence_id} must come from the bound contract file")
            r.check("L0", v.get("text_sha256") == c.text_sha256 and text_sha256(e.attributes.get("text", "")) == c.text_sha256,
                    "clause_text_tampered", e.evidence_id)
            r.check("L0", v.get("kind") == c.rule.kind and tuple(v.get("incident_types", ())) == c.rule.incident_types
                    and v.get("coverage") == c.rule.coverage
                    and tuple(v.get("required_evidence", ())) == c.rule.required_evidence,
                    "clause_rule_tampered", e.evidence_id)
        pb = self._one(store, "policy_binding")
        if pb is not None and binding is not None:
            r.check("L0", pb.value.get("status") == binding.status, "binding_mismatch",
                    f"snapshot says {pb.value.get('status')}, registry says {binding.status}")
            if binding.policy is not None and binding.status == "bound":
                pol = binding.policy
                r.check("L0", pb.value.get("deductible_eur") == str(pol.deductible_eur)
                        and list(pb.value.get("coverage", [])) == list(pol.coverage)
                        and pb.value.get("effective_from") == pol.effective_from.isoformat()
                        and pb.value.get("effective_to") == pol.effective_to.isoformat(),
                        "binding_terms_mismatch", "policy terms in snapshot differ from the trusted registry")

    # ------------------------------------------------------------------ L1
    def _existence(self, r, p, store, binding) -> None:
        ids = store.ids()
        r.check("L1", bool(p.assertions), "no_assertions", "decision has no assertions")
        for a in p.assertions:
            r.check("L1", bool(a.evidence_ids), "assertion_without_evidence", a.predicate)
            for i in a.evidence_ids:
                r.check("L1", i in ids, "evidence_not_found", f"{a.predicate} cites {i}")
            for c in a.clause_ids:
                if not r.check("L1", self._clause(binding, c) is not None, "clause_not_found",
                               f"{c} is not a clause of the bound contract"):
                    continue
                ev = store.get(f"ev-contract-{c.lower()}")
                r.check("L1", ev is not None and ev.attributes.get("retrieval", {}).get("rule_match") is True,
                        "clause_not_retrieved", f"{c} was not retrieved as applicable for this claim")
        for a in p.assertions:
            for i in a.evidence_ids:
                r.check("L1", bool(_EVIDENCE_ID.match(i)), "malformed_citation", f"{a.predicate}: {i!r}")
            for c in a.clause_ids:
                r.check("L1", bool(_CLAUSE_ID.match(c)), "malformed_citation", f"{a.predicate}: {c!r}")
            r.check("L1", len(set(a.evidence_ids)) == len(a.evidence_ids) and len(set(a.clause_ids)) == len(a.clause_ids),
                    "duplicate_citation", a.predicate)
        cited = set(p.cited_evidence_ids()) | set(p.cited_clause_ids())
        for m in _ID_IN_TEXT.findall(p.explanation):
            r.check("L1", m in cited, "explanation_uncited_id", m)
        quotes = _QUOTE.findall(p.explanation)
        if quotes:
            sources = [_norm_text(c.text) for c in (self._clause(binding, cid) for cid in p.cited_clause_ids()) if c]
            sources += [_norm_text(e.claim) for e in (store.get(i) for i in p.cited_evidence_ids()) if e]
            for q in quotes:
                r.check("L1", any(_norm_text(q) in src for src in sources), "explanation_quote_unverified",
                        f"quoted text not found in any cited clause or evidence: {q[:60]!r}")
        if p.route == "automatic":
            r.check("L1", bool(p.cited_clause_ids()), "automatic_without_clause", "automatic decision cites no clause")

    # ------------------------------------------------------------------ L2
    def _coherence(self, r, p, store) -> None:
        r.check("L2", not (p.disposition == "undetermined" and p.route == "automatic"), "undetermined_automatic", "")
        r.check("L2", p.route != "fraud_review" or p.disposition == "undetermined", "fraud_review_with_conclusion", "")
        r.check("L2", (p.eligible_amount_eur is not None) == (p.disposition == "covered"), "amount_presence",
                "an amount must be present exactly for covered decisions")
        f = store.fraud
        r.check("L2", p.fraud_status == f.status, "fraud_status_mismatch", "")
        if f.status == "evaluated":
            r.check("L2", p.fraud_score is not None and abs(p.fraud_score - f.score) < 1e-9, "fraud_score_mismatch", "")
            r.check("L2", p.fraud_risk == f.risk_band, "fraud_band_mismatch", "")
        else:
            r.check("L2", p.fraud_score is None and p.fraud_risk == "unknown", "unassessed_fraud_reported_as_known",
                    "unavailable fraud must be reported as unknown with no score")

    # ------------------------------------------------------------------ L3
    def _support(self, r, a: Assertion, p, store, binding) -> None:
        evs = [store.get(i) for i in a.evidence_ids]
        evs = [e for e in evs if e is not None]
        by_field = {e.field: e for e in evs}
        clauses = [self._clause(binding, c) for c in a.clause_ids]
        kinds = {c.rule.kind for c in clauses if c}
        pol = binding.policy if binding is not None and binding.status == "bound" else None
        fail = lambda code, detail="": r.check("L3", False, code, f"{a.predicate}: {detail}")  # noqa: E731
        ok = lambda cond, code, detail="": r.check("L3", cond, code, f"{a.predicate}: {detail}")  # noqa: E731
        pr = a.predicate

        if pr == "POLICY_BOUND":
            pb = by_field.get("policy_binding")
            ok(pb is not None and pb.value.get("status") == "bound" and pol is not None
               and pol.policy_id == a.value == pb.value.get("policy_id"), "policy_not_bound")
        elif pr == "INCIDENT_DATE_IN_POLICY_PERIOD":
            d = by_field.get("incident_date")
            ok(d is not None and d.value == a.value and pol is not None
               and pol.effective_from <= date.fromisoformat(a.value) <= pol.effective_to, "date_not_in_period")
            ok("coverage" in kinds, "wrong_clause_kind", "needs the coverage clause")
        elif pr == "INCIDENT_TYPE":
            t = by_field.get("incident_type")
            ok(t is not None and t.value == a.value, "type_not_supported")
        elif pr == "COVERAGE_INCLUDES":
            t = by_field.get("incident_type")
            cov = [c for c in clauses if c and c.rule.kind == "coverage"]
            ok(pol is not None and a.value in pol.coverage and t is not None and bool(cov)
               and all(c.rule.coverage == a.value and t.value in c.rule.incident_types for c in cov),
               "coverage_not_supported")
        elif pr == "EXCLUSION_APPLIES":
            t, terms = by_field.get("incident_type"), by_field.get("description_event_terms")
            exc = [c for c in clauses if c and c.rule.kind == "exclusion"]
            ok(t is not None and t.value == a.value and bool(exc) and all(a.value in c.rule.incident_types for c in exc),
               "exclusion_not_applicable")
            ok(terms is not None and not any(s == "asserted" and k != a.value for k, s in terms.value.items()),
               "exclusion_contradicted_by_description", "description asserts another event type")
        elif pr == "REPAIR_AMOUNT":
            amts = [e for e in evs if e.field == "repair_amount_total"]
            ok(len(amts) == 1 and amts[0].source_type == "pdf" and money(amts[0].value) == money(a.value),
               "repair_amount_not_supported")
        elif pr == "DEDUCTIBLE":
            ok(pol is not None and money(a.value) == pol.deductible_eur and "deductible" in kinds
               and "policy_binding" in by_field, "deductible_not_supported", "recomputed from the trusted registry")
        elif pr == "ELIGIBLE_AMOUNT":
            amts = [e for e in evs if e.field == "repair_amount_total"]
            if ok(len(amts) == 1 and pol is not None and "deductible" in kinds, "eligible_inputs_missing"):
                expected = eligible_amount(money(amts[0].value), pol.deductible_eur)
                ok(money(a.value) == expected and p.eligible_amount_eur is not None
                   and money(p.eligible_amount_eur) == expected, "eligible_amount_wrong",
                   f"expected {expected}, got {a.value}/{p.eligible_amount_eur}")
        elif pr == "MISSING_REQUIRED_EVIDENCE":
            ok(not store.by_field(a.value), "evidence_not_missing", f"{a.value} is present")
            ok("evidence_requirement" in kinds, "wrong_clause_kind", "needs the evidence-requirement clause")
            ok("attachment_manifest" in by_field, "missing_without_manifest")
        elif pr in ("MATERIAL_CONTRADICTION", "EVIDENCE_UNRELIABLE"):
            want = "material" if pr == "MATERIAL_CONTRADICTION" else "ambiguous"
            issue = [d for d in store.consistency.issue_details
                     if d.code == a.value and d.materiality == want and set(d.evidence_ids) == set(a.evidence_ids)]
            ok(bool(issue), "issue_not_in_snapshot")
            if pr == "MATERIAL_CONTRADICTION":
                ok("fraud_review" in kinds, "wrong_clause_kind", "needs the fraud-review clause")
        elif pr == "COVERAGE_CONDITION_UNRESOLVED":
            if a.value == "no_applicable_clause":
                ok(not a.clause_ids, "clause_contradiction")
            else:
                ok(a.clause_ids == (a.value,) and kinds <= {"coverage", "exclusion"} and bool(kinds),
                   "wrong_clause_kind")
        elif pr == "FRAUD_RISK_TRIAGE":
            ok(store.fraud.status == "evaluated" and store.fraud.risk_band == a.value, "risk_band_not_supported")
        elif pr == "FRAUD_UNASSESSED":
            ok(store.fraud.status == "unavailable", "fraud_was_assessed")
        elif pr == "POLICY_BINDING_UNRESOLVED":
            ok(binding is not None and binding.status != "bound" and binding.status == a.value,
               "binding_not_unresolved")
        else:  # pragma: no cover - Literal type prevents this
            fail("unknown_predicate")

    # ------------------------------------------------------------------ ROUTE
    def _route(self, r, p, store, binding) -> None:
        cited_kinds = {c.rule.kind for c in (self._clause(binding, cid) for cid in p.cited_clause_ids()) if c}
        preds = {a.predicate for a in p.assertions}
        t = self._one(store, "incident_type")
        itype = t.value if t else None
        contract = self.registry.contract_clauses(binding.policy.contract_id) if binding and binding.policy else ()
        applicable = [c for c in contract if c.rule.kind in ("coverage", "exclusion") and itype in c.rule.incident_types]

        if p.route == "automatic":
            r.check("ROUTE", store.consistency.status == "consistent", "auto_with_inconsistency",
                    f"consistency is {store.consistency.status}")
            r.check("ROUTE", store.fraud.status == "evaluated" and store.fraud.score < self.medium,
                    "auto_without_low_risk", "fraud must be evaluated and below the review threshold")
            r.check("ROUTE", binding is not None and binding.status == "bound", "auto_without_binding", "")
            for c in applicable:
                missing = [f for f in c.rule.required_evidence if not store.by_field(f)]
                r.check("ROUTE", not missing, "auto_with_missing_evidence", f"{c.clause_id} needs {missing}")
            r.check("ROUTE", not store.by_field("untrusted_instruction"), "auto_with_untrusted_content", "")

        if p.disposition == "covered":
            r.check("ROUTE", {"coverage", "deductible"} <= cited_kinds, "covered_missing_clauses", "")
            r.check("ROUTE", {"REPAIR_AMOUNT", "ELIGIBLE_AMOUNT", "COVERAGE_INCLUDES",
                              "INCIDENT_DATE_IN_POLICY_PERIOD"} <= preds, "covered_missing_assertions", "")
            r.check("ROUTE", not any(c.rule.kind == "exclusion" for c in applicable), "covered_but_excluded", "")
            self._independent_contradictions(r, store)
        if p.disposition == "not_covered":
            r.check("ROUTE", "exclusion" in cited_kinds and "EXCLUSION_APPLIES" in preds, "denial_without_exclusion",
                    "a denial must cite an applicable exclusion")
            r.check("ROUTE", any(c.rule.kind == "exclusion" for c in applicable), "exclusion_not_applicable", "")
        if p.route == "fraud_review":
            r.check("ROUTE", "fraud_review" in cited_kinds and bool(preds & {"MATERIAL_CONTRADICTION", "FRAUD_RISK_TRIAGE"}),
                    "fraud_review_unsupported", "needs C-04 and a cited contradiction or high triage")
        if "MISSING_REQUIRED_EVIDENCE" in preds:
            r.check("ROUTE", "evidence_requirement" in cited_kinds, "missing_evidence_without_c03", "")
        if p.route != "automatic" and applicable:
            r.check("ROUTE", bool(cited_kinds), "review_without_clause", "an applicable clause exists but none is cited")

    def _independent_contradictions(self, r, store) -> None:
        """Validator's own check that nothing contradicts a covered decision (diversity of defence)."""
        inc = self._one(store, "incident_date")
        decl = self._one(store, "declared_amount")
        for d in store.by_field("document_date"):
            r.check("ROUTE", inc is None or d.value >= inc.value, "covered_with_predated_document", d.evidence_id)
        for a in store.by_field("repair_amount_total"):
            if decl is not None:
                x, y = money(decl.value), money(a.value)
                r.check("ROUTE", abs(x - y) <= max(self.abs_tol, self.rel_tol * max(x, y)),
                        "covered_with_amount_mismatch", a.evidence_id)
        for s in store.by_field("document_status"):
            r.check("ROUTE", s.value == "readable", "covered_with_unreadable_document", s.evidence_id)
