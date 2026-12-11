"""The ONLY authority that promotes untrusted proposals to evidence (architecture section 6.7).

Checks, in order: active run + generation (late results lose authority), claim/run scope,
artifact membership and SHA-256, source type vs artifact role, per-source field allowlist and
value types, statement/confidence bounds, stable evidence IDs, duplicate/conflict handling.
Rejections are recorded, never silently dropped.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from ..domain.artifacts import ArtifactManifest
from ..domain.evidence import Evidence
from ..domain.proposals import EvidenceProposal, ExtractedClaim
from .provenance import ProvenanceRecord, ProvenanceSidecar


def _is_date(v: Any) -> bool:
    try:
        date.fromisoformat(v)
        return isinstance(v, str)
    except (TypeError, ValueError):
        return False


def _is_amount(v: Any) -> bool:
    try:
        return isinstance(v, str) and Decimal(v) >= 0 and Decimal(v) == Decimal(v).quantize(Decimal("0.01"))
    except InvalidOperation:
        return False


def _is_short_str(n: int) -> Callable[[Any], bool]:
    return lambda v: isinstance(v, str) and 0 < len(v) <= n


def _is_str_list(v: Any) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) and len(x) <= 40 for x in v) and len(v) <= 20


def _is_term_map(v: Any) -> bool:
    return isinstance(v, dict) and all(isinstance(k, str) and s in ("asserted", "negated") for k, s in v.items())


_IMAGE_KEYS = {"damage_visible", "view", "observed_zones", "damage_bbox", "vehicle_bbox", "damage_area_ratio",
               "severity", "horizontal_position", "method"}


def _is_image_observation(v: Any) -> bool:
    return (isinstance(v, dict) and set(v) == _IMAGE_KEYS and isinstance(v["damage_visible"], bool)
            and v["view"] in ("side", "front_or_rear", "unknown") and _is_str_list(v["observed_zones"])
            and v["severity"] in ("none", "minor", "moderate", "severe")
            and isinstance(v["damage_area_ratio"], int | float) and not isinstance(v["damage_area_ratio"], bool) and 0 <= v["damage_area_ratio"] <= 1)


_DETECTION_KEYS = {"method", "model_id", "model_sha256", "damage_detected", "confident", "categories", "max_score",
                   "detections", "image_size", "thresholds"}
_DAMAGE_TYPES = frozenset({"broken_lamp", "missing_part", "dent", "tear", "puncture", "scratch", "broken_glass"})


def _unit(x: Any) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(x) and 0 <= x <= 1


def _is_damage_detection(v: Any) -> bool:
    """Raster detector output (vision/raster.py): damage TYPES only, no zone/view/severity/coverage."""
    if not (isinstance(v, dict) and set(v) == _DETECTION_KEYS):
        return False
    dets, size, th = v["detections"], v["image_size"], v["thresholds"]
    box_ok = lambda b: (isinstance(b, list) and len(b) == 4  # noqa: E731
                        and all(isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(x)
                                and 0 <= x <= 100_000 for x in b) and b[0] < b[2] and b[1] < b[3])
    return (v["method"] == "yolo-onnx-v1" and _is_short_str(64)(v["model_id"])
            and isinstance(v["model_sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", v["model_sha256"]) is not None
            and isinstance(v["damage_detected"], bool) and isinstance(v["confident"], bool)
            and isinstance(v["categories"], list) and set(v["categories"]) <= _DAMAGE_TYPES
            and _unit(v["max_score"]) and (v["damage_detected"] or not v["confident"])
            and isinstance(dets, list) and len(dets) <= 20 and v["damage_detected"] == bool(dets)
            and all(isinstance(d, dict) and set(d) == {"label", "score", "box"} and d["label"] in _DAMAGE_TYPES
                    and _unit(d["score"]) and box_ok(d["box"]) for d in dets)
            and isinstance(size, list) and len(size) == 2 and all(isinstance(x, int) and 0 < x <= 100_000 for x in size)
            and isinstance(th, dict) and set(th) == {"detect", "confident"} and all(_unit(x) for x in th.values()))


# Which fields each source type may assert, and the value type each must have.
# An extractor cannot "launder" e.g. a policy fact or a decision through an unexpected field.
ALLOWED_FIELDS: dict[str, dict[str, Callable[[Any], bool]]] = {
    "form": {
        "claim_reference": _is_short_str(64),
        "policy_id_declared": _is_short_str(64),
        "incident_date": _is_date,
        "incident_type": _is_short_str(40),
        "incident_description": _is_short_str(220),
        "declared_severity": lambda v: v in ("severe", "minor", "unspecified"),
        "declared_zones": _is_str_list,
        "description_event_terms": _is_term_map,
        "declared_amount": _is_amount,
        "reported_by": _is_short_str(32),
    },
    "pdf": {
        "document_kind": lambda v: v in ("repair_estimate", "invoice", "unknown"),
        "repair_amount_total": _is_amount,
        "repair_amount_conflict": lambda v: isinstance(v, list) and all(_is_amount(x) for x in v),
        "document_date": _is_date,
        "repaired_zones": _is_str_list,
        "document_reference": _is_short_str(40),
        "document_status": lambda v: v in ("readable", "partial", "no_text", "ocr_text"),
        "untrusted_instruction": _is_str_list,
    },
    "image": {
        "image_damage_observation": _is_image_observation,
        "image_damage_detection": _is_damage_detection,
        "image_status": lambda v: v in ("analyzed", "low_quality", "unsupported"),
    },
}

# Security flags: on a conflicting duplicate the first value is KEPT (fail closed) instead of the id
# being poisoned and removed, so a second injected line can never erase the first one.
FAIL_CLOSED_FIELDS = frozenset({"untrusted_instruction"})

ROLE_SOURCE = {"claim_form": "form", "repair_document": "pdf", "damage_photo": "image", "audio_statement": "audio"}
ID_PREFIX = {"form": "form", "pdf": "doc", "image": "img", "audio": "audio"}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


@dataclass
class Rejection:
    artifact_id: str | None
    reason: str
    field: str | None = None


@dataclass
class EvidenceGateway:
    claim_id: str
    run_id: str
    manifest: ArtifactManifest
    _evidence: dict[str, Evidence] = field(default_factory=dict)
    _prov: dict[str, ProvenanceRecord] = field(default_factory=dict)
    _active_generations: dict[str, str] = field(default_factory=dict)  # artifact_id -> generation
    rejections: list[Rejection] = field(default_factory=list)
    _poisoned: set[str] = field(default_factory=set)  # IDs seen with conflicting values
    accepted_proposals: list[EvidenceProposal] = field(default_factory=list)

    # ---- generation tokens: a stage attempt that timed out loses authority ----
    def open_generation(self, artifact_id: str, generation: str) -> None:
        self._active_generations[artifact_id] = generation

    def revoke_generation(self, artifact_id: str) -> None:
        self._active_generations.pop(artifact_id, None)

    def _evidence_id(self, source_type: str, artifact_id: str, claim_field: str) -> str:
        same_role = [a for a in self.manifest.artifacts
                     if a.status == "accepted" and ROLE_SOURCE.get(a.role) == source_type]
        base = f"ev-{ID_PREFIX[source_type]}-{_slug(claim_field)}"
        if len(same_role) <= 1:
            return base
        index = sorted(a.artifact_id for a in same_role).index(artifact_id) + 1
        return f"{base}-{index}"

    def admit(self, proposal: EvidenceProposal) -> list[Evidence]:
        """Validate one proposal; return the evidence it contributed (possibly empty)."""
        reject = lambda reason, f=None: self.rejections.append(Rejection(proposal.source_artifact_id, reason, f))  # noqa: E731
        if proposal.claim_id != self.claim_id or proposal.run_id != self.run_id:
            reject("cross_claim_or_run")
            return []
        if self._active_generations.get(proposal.source_artifact_id) != proposal.generation:
            reject("stale_or_unknown_generation")
            return []
        art = self.manifest.get(proposal.source_artifact_id)
        if art is None or art.status != "accepted":
            reject("artifact_not_in_manifest")
            return []
        if proposal.source_artifact_sha256 != art.sha256:
            reject("artifact_hash_mismatch")
            return []
        if ROLE_SOURCE.get(art.role) != proposal.source_type:
            reject("source_type_role_mismatch")
            return []
        allowed = ALLOWED_FIELDS.get(proposal.source_type, {})
        out: list[Evidence] = []
        for c in proposal.claims:
            check = allowed.get(c.field)
            if check is None:
                reject("field_not_allowed_for_source", c.field)
                continue
            if not check(c.value):
                reject("value_type_invalid", c.field)
                continue
            ev = self._promote(proposal, c)
            if ev.evidence_id in self._poisoned:
                reject("conflicting_duplicate_evidence_id", c.field)
                continue
            existing = self._evidence.get(ev.evidence_id)
            if existing is not None:
                if existing.value != ev.value:
                    reject("conflicting_duplicate_evidence_id", c.field)
                    if c.field in FAIL_CLOSED_FIELDS:
                        continue  # a security flag is never erased by a second, different flag
                    self._evidence.pop(ev.evidence_id)  # an ambiguous ID must not stay citable
                    self._prov.pop(ev.evidence_id, None)
                    self._poisoned.add(ev.evidence_id)
                continue
            self._evidence[ev.evidence_id] = ev
            self._prov[ev.evidence_id] = ProvenanceRecord(
                evidence_id=ev.evidence_id, claim_id=self.claim_id, run_id=self.run_id, origin="artifact",
                artifact_id=art.artifact_id, artifact_sha256=art.sha256, extractor_id=proposal.extractor_id,
                extractor_version=proposal.extractor_version, locator=c.locator)
            out.append(ev)
        self.accepted_proposals.append(proposal)
        self.revoke_generation(proposal.source_artifact_id)  # one admission per generation
        return out

    def _promote(self, p: EvidenceProposal, c: ExtractedClaim) -> Evidence:
        eid = self._evidence_id(p.source_type, p.source_artifact_id, c.field)
        attributes = {
            "field": c.field,
            "value": c.value,
            "quality_flags": list(c.quality_flags),
            "provenance": {"artifact_id": p.source_artifact_id, "extractor": f"{p.extractor_id}@{p.extractor_version}",
                           "locator": c.locator},
            **({"details": c.extra} if c.extra else {}),
        }
        return Evidence(evidence_id=eid, source_type=p.source_type,
                        source_ref=f"artifact:{p.source_artifact_id}#{c.locator}",
                        claim=c.statement, confidence=c.confidence, attributes=attributes)

    def add_trusted(self, ev: Evidence, origin: str, source_sha256: str) -> None:
        """Registry/derived evidence produced by trusted code (policy binding, clauses, intake manifest)."""
        if ev.evidence_id in self._evidence:
            raise ValueError(f"duplicate trusted evidence id {ev.evidence_id}")
        self._evidence[ev.evidence_id] = ev
        self._prov[ev.evidence_id] = ProvenanceRecord(evidence_id=ev.evidence_id, claim_id=self.claim_id,
                                                      run_id=self.run_id, origin=origin, source_sha256=source_sha256)

    def evidence(self) -> list[Evidence]:
        """Accepted evidence in deterministic order."""
        return [self._evidence[k] for k in sorted(self._evidence)]

    def sidecar(self) -> ProvenanceSidecar:
        return ProvenanceSidecar(claim_id=self.claim_id, run_id=self.run_id,
                                 records=tuple(self._prov[k] for k in sorted(self._prov)))
