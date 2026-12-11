"""Fixed DAG (architecture 2.4): intake -> extraction (isolated, parallel, bounded) -> evidence
gateway -> policy binding + clause retrieval -> consistency/fraud -> frozen snapshot -> blind
arbiter (isolated process) -> independent validator -> publication or safe review state.

No model chooses steps. The only branching is deterministic (e.g. a role without an enabled
extractor is recorded as `not_analyzed`). Every stage is timed and audited. Technical failure is
never turned into a coverage outcome.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .. import PIPELINE_VERSION
from ..decision.arbiter import RULE_VERSION, arbitrate_canonical
from ..decision.validator import DecisionValidator
from ..domain.decisions import DecisionProposal, ValidationResult
from ..domain.errors import ErrorCode, IntakeRejected, StageError
from ..domain.evidence import Evidence, OfficialEvidenceStore
from ..evidence.gateway import EvidenceGateway
from ..evidence.provenance import ProvenanceSidecar
from ..evidence.snapshot import Snapshot, SnapshotIntegrityError, freeze
from ..extractors.base import ExtractionContext
from ..extractors.form import parse_form
from ..extractors.options import load_extractor_options
from ..extractors.registry import DISABLED_ROLES, ROLE_EXTRACTOR
from ..extractors.runner import RunOutcome, run_inprocess, run_isolated
from ..intake.validate import Submission, validate_submission
from ..observability.audit import AuditTrail
from ..policy.evidence import binding_evidence, clause_evidence
from ..policy.registry import PolicyRegistry
from ..policy.retrieval import bm25_recall_at_k, retrieve
from ..risk.assess import FraudConfig, assess


@dataclass(frozen=True)
class PipelineConfig:
    isolate_extractors: bool = True
    isolate_arbiter: bool = True
    extraction_deadline_s: float = 30.0
    arbiter_deadline_s: float = 15.0
    max_parallel_extractors: int = 2
    artifact_root: Path | None = None  # private raw store; None = keep in memory only
    # Feature flags per extractor (raster detector, OCR), resolved once in this process from the
    # environment (extractors/options.py) and shipped to every job: children never read env vars.
    extractor_options: dict[str, dict[str, Any]] = field(default_factory=load_extractor_options)


@dataclass
class RunResult:
    claim_id: str
    run_id: str
    status: str
    decision: dict[str, Any] | None = None
    snapshot: Snapshot | None = None
    proposal: DecisionProposal | None = None
    validation: ValidationResult | None = None
    sidecar: ProvenanceSidecar | None = None
    manifest: Any = None  # ArtifactManifest of this run
    stages: list[dict[str, Any]] = field(default_factory=list)
    errors: list[StageError] = field(default_factory=list)
    audit: list[dict[str, Any]] = field(default_factory=list)
    materiality_trace: list[dict[str, Any]] = field(default_factory=list)
    gateway_rejections: list[dict[str, Any]] = field(default_factory=list)
    retrieval: dict[str, Any] = field(default_factory=dict)


class Pipeline:
    def __init__(self, registry: PolicyRegistry | None = None, config: PipelineConfig | None = None):
        self.registry = registry or PolicyRegistry.load()
        self.config = config or PipelineConfig()
        self.fraud_cfg = FraudConfig.load()
        self.validator = DecisionValidator(self.registry)

    # ------------------------------------------------------------------ public
    def process(self, form: bytes, attachments: list[tuple[str, bytes]]) -> RunResult:
        run_id = f"run-{uuid.uuid4()}"
        try:
            claim_id = parse_form(form).claim_id
        except ValueError as exc:
            return self._invalid("unknown", run_id, [str(exc)])
        try:
            sub = validate_submission(claim_id, run_id, form, attachments)
        except IntakeRejected as exc:
            return self._invalid(claim_id, run_id, exc.reasons)
        return self.process_submission(sub)

    def process_submission(self, sub: Submission, store_raw: bool = True) -> RunResult:
        """Run every stage after intake on an already validated submission (used by the DB worker,
        which stores raw artifacts itself and calls this with `store_raw=False`)."""
        claim_id, run_id = sub.manifest.claim_id, sub.manifest.run_id
        t_total = time.perf_counter()
        res = RunResult(claim_id=claim_id, run_id=run_id, status="received")
        audit = AuditTrail(claim_id, run_id)

        def stage(name: str, t0: float, status: str = "ok", **payload) -> None:
            ms = round((time.perf_counter() - t0) * 1000, 2)
            res.stages.append({"stage": name, "status": status, "duration_ms": ms, **payload})
            audit.record(name, "stage_completed", status, payload=payload, duration_ms=ms)

        # 1. intake
        t0 = time.perf_counter()
        if store_raw:
            self._store_raw(sub)
        res.manifest = sub.manifest
        stage("intake", t0, artifacts=[{"artifact_id": a.artifact_id, "role": a.role, "media_type": a.media_type,
                                        "sha256": a.sha256, "bytes": a.byte_count} for a in sub.manifest.artifacts])
        res.status = "processing"

        # 2. extraction (bounded parallelism, isolated processes, generation tokens)
        t0 = time.perf_counter()
        gw = EvidenceGateway(claim_id=claim_id, run_id=run_id, manifest=sub.manifest)
        jobs, not_analyzed = [], {}
        for art in sub.manifest.artifacts:
            name = ROLE_EXTRACTOR.get(art.role)
            if name is None:
                not_analyzed[art.artifact_id] = {"role": art.role, "reason": DISABLED_ROLES.get(art.role, "no extractor")}
                continue
            gen = f"gen-{uuid.uuid4().hex[:12]}"
            gw.open_generation(art.artifact_id, gen)
            jobs.append((name, ExtractionContext(claim_id=claim_id, run_id=run_id, generation=gen, artifact=art,
                                                 content=sub.contents[art.artifact_id])))
        opts = self.config.extractor_options
        run = (lambda j: run_isolated(j[0], j[1], self.config.extraction_deadline_s, options=opts.get(j[0]))) \
            if self.config.isolate_extractors else (lambda j: run_inprocess(j[0], j[1], options=opts.get(j[0])))
        with ThreadPoolExecutor(max_workers=self.config.max_parallel_extractors) as pool:
            outcomes: list[RunOutcome] = list(pool.map(run, jobs))
        failed: dict[str, str] = {}
        agent_report = []
        for (name, c), out in zip(jobs, outcomes, strict=True):
            aid = c.artifact.artifact_id
            if out.proposal is None:
                gw.revoke_generation(aid)  # a late or broken result can never be promoted
                res.errors.append(out.error)
                failed[aid] = out.error.code
            else:
                gw.admit(out.proposal)
                res.errors.extend(out.proposal.errors)
                if out.proposal.status == "failed":
                    failed[aid] = out.proposal.errors[0].code if out.proposal.errors else "extraction_failed"
            agent_report.append({"extractor": name, "artifact_id": aid, "attempts": out.attempts,
                                 "duration_ms": out.duration_ms,
                                 "status": out.proposal.status if out.proposal else "failed",
                                 "error": out.error.code if out.error else None})
        res.gateway_rejections = [r.__dict__ for r in gw.rejections]
        stage("extraction", t0, "ok" if not failed else "partial", agents=agent_report,
              not_analyzed=not_analyzed, gateway_rejections=len(gw.rejections))
        if any(code == ErrorCode.PROVENANCE_INVALID or code == ErrorCode.INVALID_INPUT
               for aid, code in failed.items() if sub.manifest.get(aid).role == "claim_form"):
            return self._invalid(claim_id, run_id, ["claim form rejected by the form extractor"], res)

        # 3. intake manifest evidence (what was received / analysed / failed)
        roles_received = sub.manifest.roles()
        gw.add_trusted(Evidence(
            evidence_id="ev-intake-attachment-manifest", source_type="form",
            source_ref=f"run:{run_id}#manifest", confidence=1.0,
            claim=f"The submission contains: {', '.join(roles_received)}.",
            attributes={"field": "attachment_manifest", "quality_flags": [], "value": {
                "roles_received": roles_received,
                "roles_analyzed": sorted({sub.manifest.get(c.artifact.artifact_id).role for _, c in jobs}),
                "not_analyzed": {k: v["reason"] for k, v in not_analyzed.items()},
                "failed_artifacts": failed,
                # roles whose extraction failed: read by the risk rules so that a crashed or timed-out
                # extractor is never more permissive than an artifact reported as unreadable
                "failed_roles": sorted({sub.manifest.get(aid).role for aid in failed})}}),
            origin="derived", source_sha256="")

        # 4. policy binding + clause retrieval (trusted registry only)
        t0 = time.perf_counter()
        ev_now = {e.field: e for e in gw.evidence()}
        declared = ev_now.get("policy_id_declared")
        inc_date = ev_now.get("incident_date")
        inc_type = ev_now.get("incident_type")
        desc = ev_now.get("incident_description")
        binding = self.registry.bind(declared.value if declared else "", date.fromisoformat(inc_date.value)
                                     if inc_date else None)
        pol_sha = self.registry.source_hashes[next(k for k in self.registry.source_hashes if k.endswith(".json"))]
        gw.add_trusted(binding_evidence(binding, declared.value if declared else "unknown"),
                       origin="trusted_registry", source_sha256=pol_sha)
        applicable = []
        if binding.policy is not None:
            retrieved = retrieve(self.registry.contract_clauses(binding.policy.contract_id),
                                 inc_type.value if inc_type else None, desc.value if desc else None)
            c_sha = self.registry.contract_sha(binding.policy.contract_id)
            for rc in retrieved:
                gw.add_trusted(clause_evidence(rc), origin="trusted_registry", source_sha256=c_sha)
            applicable = [rc.clause for rc in retrieved if rc.rule_match]
            res.retrieval = {"bm25_recall_at_3": bm25_recall_at_k(retrieved, 3),
                             "clauses": [{"clause_id": rc.clause.clause_id, "rule_match": rc.rule_match,
                                          "bm25_rank": rc.bm25_rank, "bm25_score": rc.bm25_score}
                                         for rc in retrieved]}
        stage("policy", t0, binding=binding.status, policy_version=binding.policy.version if binding.policy else None,
              applicable_clauses=[c.clause_id for c in applicable])

        # 5. consistency + fraud triage
        t0 = time.perf_counter()
        a = assess(gw.evidence(), applicable, self.fraud_cfg)
        res.materiality_trace = a.trace
        stage("risk", t0, path=a.path, consistency=a.consistency.status, fraud_status=a.fraud.status,
              risk_band=a.fraud.risk_band, findings=a.trace)

        # 6. freeze snapshot
        t0 = time.perf_counter()
        try:
            store = OfficialEvidenceStore(claim_id=claim_id, domain="auto", run_id=run_id, evidences=gw.evidence(),
                                          fraud=a.fraud, consistency=a.consistency)
            snapshot = freeze(store)
        except (ValidationError, SnapshotIntegrityError) as exc:
            res.errors.append(StageError(stage="snapshot", code=ErrorCode.SNAPSHOT_INTEGRITY, message=str(exc)[:300]))
            stage("snapshot", t0, "failed")
            return self._finish_failed(res, audit, "snapshot could not be frozen", t_total)
        res.snapshot, res.sidecar = snapshot, gw.sidecar()
        stage("snapshot", t0, snapshot_id=snapshot.snapshot_id, sha256=snapshot.sha256,
              evidence_count=len(store.evidences))
        res.status = "decision_pending"

        # 7. blind arbiter: receives ONLY the canonical snapshot bytes
        t0 = time.perf_counter()
        try:
            proposal = self._arbitrate(snapshot.canonical)
        except Exception as exc:  # noqa: BLE001 - any arbiter failure is a safe review state
            res.errors.append(StageError(stage="arbiter", code=ErrorCode.INTERNAL_ERROR, message=type(exc).__name__))
            stage("arbiter", t0, "failed")
            return self._finish_failed(res, audit, "arbiter failed", t_total)
        res.proposal = proposal
        stage("arbiter", t0, disposition=proposal.disposition, route=proposal.route,
              isolated=self.config.isolate_arbiter)

        # 8. independent validation
        t0 = time.perf_counter()
        val = self.validator.validate(proposal, snapshot, res.sidecar, sub.manifest)
        res.validation = val
        stage("validator", t0, "ok" if val.ok else "rejected", checks=val.checks_run,
              failures=[f.model_dump() for f in val.failures])

        # 9. publication
        t0 = time.perf_counter()
        res.decision = self._publish(res, store, binding, val)
        res.status = res.decision["status"]
        stage("publish", t0, status=res.status, route=res.decision["route"])
        audit.record("run", "run_finished", res.status, duration_ms=round((time.perf_counter() - t_total) * 1000, 2))
        res.audit = audit.events
        res.decision["latency_ms"] = round((time.perf_counter() - t_total) * 1000, 2)
        return res

    # ------------------------------------------------------------------ internals
    def _arbitrate(self, canonical: bytes) -> DecisionProposal:
        if not self.config.isolate_arbiter:
            return arbitrate_canonical(canonical)
        out = subprocess.run([sys.executable, "-I", "-m", "app.decision.arbiter_entry"], input=canonical,
                             capture_output=True, timeout=self.config.arbiter_deadline_s, cwd="/",
                             env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"},
                             check=False)
        if out.returncode != 0:
            raise RuntimeError("arbiter process failed")
        return DecisionProposal.model_validate_json(out.stdout)

    def _store_raw(self, sub) -> None:
        root = self.config.artifact_root
        if root is None:
            return
        base = root / "demo" / sub.manifest.claim_id / sub.manifest.run_id / "incoming"
        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        for aid, data in sub.contents.items():
            p = base / aid  # opaque server-generated name, never the client filename
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)

    def _invalid(self, claim_id: str, run_id: str, reasons: list[str], res: RunResult | None = None) -> RunResult:
        r = res or RunResult(claim_id=claim_id, run_id=run_id, status="invalid_input")
        r.status = "invalid_input"
        r.errors.append(StageError(stage="intake", code=ErrorCode.INVALID_INPUT, message="; ".join(reasons)[:300]))
        r.decision = {"claim_id": claim_id, "run_id": run_id, "status": "invalid_input", "decision": None,
                      "coverage_decision": None, "route": None, "needs_human_review": False,
                      "errors": reasons, "explanation": "Submission rejected at intake; no decision was made."}
        return r

    def _finish_failed(self, res: RunResult, audit: AuditTrail, why: str, t_total: float) -> RunResult:
        res.status = "needs_human_review"
        res.decision = {"claim_id": res.claim_id, "run_id": res.run_id, "status": "needs_human_review",
                        "decision": "undetermined", "coverage_decision": "undetermined", "route": "human_review",
                        "needs_human_review": True, "citations": [], "validator_status": "not_run",
                        "explanation": f"Technical failure ({why}); routed to human review. This is not a coverage "
                                       f"decision.", "errors": [e.model_dump() for e in res.errors]}
        audit.record("run", "run_finished", res.status, duration_ms=round((time.perf_counter() - t_total) * 1000, 2))
        res.audit = audit.events
        return res

    def _publish(self, res: RunResult, store: OfficialEvidenceStore, binding, val: ValidationResult) -> dict:
        p = res.proposal
        snap = res.snapshot
        base = {
            "claim_id": res.claim_id, "run_id": res.run_id, "snapshot_id": snap.snapshot_id,
            "snapshot_sha256": snap.sha256, "pipeline_version": PIPELINE_VERSION,
            "rule_versions": {"arbiter": RULE_VERSION, "policy": self.registry.rule_version,
                              "fraud": self.fraud_cfg.rule_version, "validator": val.validator_version},
            "policy_version": binding.policy.version if binding.policy else None,
            "consistency_status": store.consistency.status,
            "consistency_issues": store.consistency.issues,
            "fraud_signals": store.fraud.signals,
            "stage_errors": [e.model_dump() for e in res.errors],
        }
        if val.ok:
            amount = p.eligible_amount_eur
            review = None if p.route == "automatic" else {"status": "open", "queue": p.route,
                                                          "reason_codes": list(p.reason_codes)}
            return {
                **base,
                "status": "completed" if p.route == "automatic" else "needs_human_review",
                "coverage_decision": p.disposition, "decision": p.disposition, "route": p.route,
                "needs_human_review": p.needs_human_review,
                "fraud_risk": p.fraud_risk, "fraud_status": p.fraud_status, "fraud_score": p.fraud_score,
                "eligible_amount_eur": float(amount) if amount is not None else None,
                "eligible_amount_eur_text": str(amount.quantize(Decimal("0.01"))) if amount is not None else None,
                "citations": p.cited_evidence_ids() + p.cited_clause_ids(),
                "evidence_citations": p.cited_evidence_ids(), "clause_citations": p.cited_clause_ids(),
                "assertions": [a.model_dump() for a in p.assertions],
                "reason_codes": list(p.reason_codes),
                "confidence": p.confidence, "confidence_status": p.confidence_status,
                "explanation": p.explanation,
                "validator_status": "passed", "validator_checks": val.checks_run,
                "review_task": review,
            }
        # Rejected proposal: never published as a decision; explicit safe state + review task.
        return {
            **base,
            "status": val.error_code or "validator_rejected",
            "coverage_decision": "undetermined", "decision": "undetermined", "route": "human_review",
            "needs_human_review": True, "fraud_risk": p.fraud_risk, "fraud_status": p.fraud_status,
            "fraud_score": p.fraud_score, "eligible_amount_eur": None, "citations": [],
            "reason_codes": ["VALIDATOR_REJECTED"], "confidence": 0.0, "confidence_status": "heuristic",
            "explanation": "The automated proposal failed independent validation and was not published. "
                           "Routed to human review.",
            "validator_status": "rejected", "validator_checks": val.checks_run,
            "validator_failures": [f.model_dump() for f in val.failures],
            "rejected_proposal": p.model_dump(mode="json"),
            "review_task": {"status": "open", "queue": "human_review", "reason_codes": ["VALIDATOR_REJECTED"]},
        }
