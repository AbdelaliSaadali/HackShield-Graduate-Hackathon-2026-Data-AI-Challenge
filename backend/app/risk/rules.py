"""Deterministic cross-modal checks over promoted evidence. Each finding names the contested facts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from ..domain.evidence import Evidence

Category = Literal["contradiction", "reliability"]

# Event types the form extractor can recognise in a description (keys of form.EVENT_LEXICON).
KNOWN_EVENT_TYPES = frozenset({"collision", "mechanical_failure", "theft"})

FORM_TO_DOC_ZONES = {"side": {"side", "left", "right"}, "front": {"front"}, "rear": {"rear"}}


@dataclass(frozen=True)
class Finding:
    code: str
    category: Category
    severity: Literal["low", "medium", "high"]
    contested_facts: frozenset[str]
    evidence_ids: tuple[str, ...]
    explanation: str


class Facts:
    def __init__(self, evidence: list[Evidence]):
        self._by_field: dict[str, list[Evidence]] = {}
        for e in evidence:
            if e.field:
                self._by_field.setdefault(e.field, []).append(e)

    def all(self, field: str) -> list[Evidence]:
        return self._by_field.get(field, [])

    def one(self, field: str) -> Evidence | None:
        found = self.all(field)
        return found[0] if len(found) == 1 else None

    def has(self, field: str) -> bool:
        return bool(self.all(field))


def _artifact(e: Evidence) -> str | None:
    return e.attributes.get("provenance", {}).get("artifact_id")


def _from_unrecognised_document(f: Facts, e: Evidence) -> bool:
    """True when `e` comes from a document that is not recognised as a repair estimate or invoice.
    Its totals, dates and zones are not compared as CONTRADICTIONS (a restaurant receipt does not
    "contradict" a declared repair amount); DOCUMENT_KIND_UNKNOWN already sends the claim to review."""
    unknown = {_artifact(k) for k in f.all("document_kind") if k.value == "unknown"}
    return _artifact(e) in unknown


def document_predates_incident(f: Facts) -> list[Finding]:
    inc = f.one("incident_date")
    if inc is None:
        return []
    out = []
    for doc in f.all("document_date"):
        if _from_unrecognised_document(f, doc):
            continue
        if date.fromisoformat(doc.value) < date.fromisoformat(inc.value):
            out.append(Finding(
                "DOCUMENT_PREDATES_INCIDENT", "contradiction", "high",
                frozenset({"document_date", "incident_date", "repair_amount_total"}),
                (inc.evidence_id, doc.evidence_id),
                f"The repair document is dated {doc.value}, before the declared incident date {inc.value}."))
    return out


def amount_mismatch(f: Facts, abs_tol: Decimal, rel_tol: Decimal, severe_ratio: Decimal) -> list[Finding]:
    declared = f.one("declared_amount")
    if declared is None:
        return []
    out = []
    for doc in f.all("repair_amount_total"):
        if _from_unrecognised_document(f, doc):
            continue
        a, b = Decimal(declared.value), Decimal(doc.value)
        hi, lo = max(a, b), min(a, b)
        if hi - lo <= max(abs_tol, rel_tol * hi):
            continue
        severe = lo == 0 or hi / lo >= severe_ratio
        out.append(Finding(
            "AMOUNT_MISMATCH_SEVERE" if severe else "AMOUNT_MISMATCH", "contradiction", "high" if severe else "medium",
            frozenset({"declared_amount", "repair_amount_total"}), (declared.evidence_id, doc.evidence_id),
            f"Declared amount {a} EUR differs from the repair document total {b} EUR."))
    return out


def incident_type_conflict(f: Facts) -> list[Finding]:
    t, terms = f.one("incident_type"), f.one("description_event_terms")
    if t is None or terms is None:
        return []
    if t.value not in KNOWN_EVENT_TYPES:
        # A declared type outside the event vocabulary cannot be contradicted by the description
        # ("spaceship_crash" vs "hit"): nothing is compared. The unmapped path already routes the
        # claim to human review; reporting a contradiction here would push it to FRAUD review.
        return []
    asserted_other = sorted(k for k, s in terms.value.items() if s == "asserted" and k != t.value)
    if not asserted_other:
        return []
    return [Finding("INCIDENT_TYPE_CONFLICT", "contradiction", "high",
                    frozenset({"incident_type", "description_event_terms"}), (t.evidence_id, terms.evidence_id),
                    f"Declared type '{t.value}' but the description asserts: {', '.join(asserted_other)}.")]


def damage_zone_conflict(f: Facts) -> list[Finding]:
    declared = f.one("declared_zones")
    if declared is None or not declared.value:
        return []
    out = []
    for doc in f.all("repaired_zones"):
        if not doc.value or _from_unrecognised_document(f, doc):
            continue
        expected = set().union(*(FORM_TO_DOC_ZONES.get(z, {z}) for z in declared.value))
        if not expected & set(doc.value):
            out.append(Finding(
                "DAMAGE_ZONE_CONFLICT", "contradiction", "medium", frozenset({"declared_zones", "repaired_zones"}),
                (declared.evidence_id, doc.evidence_id),
                f"Declared zones {declared.value} do not overlap repaired zones {doc.value}."))
    return out


# Declared/repaired zones expressed in the image extractor's vocabulary (a single drawing cannot tell
# front from rear without reading text, so both map to "front_or_rear").
TO_IMAGE_ZONE = {"side": "side", "left": "side", "right": "side", "front": "front_or_rear", "rear": "front_or_rear"}


def image_findings(f: Facts) -> list[Finding]:
    """ADR-0002 amendment (approved 2026-12-10):
    - no visible damage => RELIABILITY finding (insufficient visual evidence), never a contradiction,
      never a fraud signal;
    - damage clearly visible in a zone that matches neither the declaration nor the estimate => contradiction."""
    out = []
    for img in f.all("image_damage_observation"):
        obs = img.value
        if not obs["damage_visible"]:
            out.append(Finding(
                "NO_VISIBLE_DAMAGE", "reliability", "low", frozenset({"image_damage_observation"}), (img.evidence_id,),
                "The attached image shows no damage marking. This is insufficient visual evidence, not proof of "
                "fraud: a single image can miss damage."))
            continue
        observed = set(obs["observed_zones"])
        for src in ("declared_zones", "repaired_zones"):
            other = f.one(src)
            if other is None or not other.value or _from_unrecognised_document(f, other):
                continue
            expected = {TO_IMAGE_ZONE[z] for z in other.value if z in TO_IMAGE_ZONE}
            if expected and not expected & observed:
                out.append(Finding(
                    "IMAGE_DAMAGE_LOCATION_CONFLICT", "contradiction", "medium",
                    frozenset({src, "image_damage_observation"}), (other.evidence_id, img.evidence_id),
                    f"The image shows damage on a {obs['view'].replace('_', ' ')} view, but {src.replace('_', ' ')} "
                    f"are {other.value}."))
    for st in f.all("image_status"):
        if st.value in ("low_quality", "unsupported"):
            out.append(Finding("IMAGE_NOT_ANALYSED", "reliability", "low", frozenset({"image_damage_observation"}),
                               (st.evidence_id,), f"An attached image could not be analysed ({st.value})."))
    return out


def raster_findings(f: Facts) -> list[Finding]:
    """Experimental raster detector (vision/raster.py). It reports damage TYPES, never a car zone, so it
    can never create a location contradiction. Its only possible effects are RELIABILITY findings, which
    send a coverage decision to human review, and never carry a fraud weight:
    - no damage above the detection threshold -> NO_VISIBLE_DAMAGE (insufficient visual evidence);
    - damage only below the `confident` threshold -> IMAGE_DAMAGE_UNCERTAIN.
    Clear damage produces no finding: it supports, it does not decide (images never establish coverage)."""
    out = []
    for img in f.all("image_damage_detection"):
        v = img.value
        if not v["damage_detected"]:
            out.append(Finding(
                "NO_VISIBLE_DAMAGE", "reliability", "low", frozenset({"image_damage_detection"}), (img.evidence_id,),
                "The experimental photo detector found no damage. This is insufficient visual evidence, not proof "
                "of fraud: a detector can miss damage."))
        elif not v["confident"]:
            out.append(Finding(
                "IMAGE_DAMAGE_UNCERTAIN", "reliability", "low", frozenset({"image_damage_detection"}),
                (img.evidence_id,), f"The experimental photo detector reports damage only with low confidence "
                                    f"(max {v['max_score']:.2f} < {v['thresholds']['confident']:.2f}); a person should "
                                    f"look at the photo."))
    return out


def failed_extraction(f: Facts) -> list[Finding]:
    """A submitted artifact whose extractor crashed or timed out is treated like an unreadable one:
    a RELIABILITY finding (review), never a contradiction or a fraud signal, and never silently ignored
    (a crashed photo extractor must not be more permissive than an `unsupported` photo)."""
    man = f.one("attachment_manifest")
    if man is None:
        return []
    roles = set(man.value.get("failed_roles", ()))
    out = []
    if "damage_photo" in roles:
        out.append(Finding("IMAGE_NOT_ANALYSED", "reliability", "low", frozenset({"image_damage_observation"}),
                           (man.evidence_id,), "An attached image could not be analysed (extractor failure)."))
    if "repair_document" in roles:
        out.append(Finding("DOCUMENT_NOT_ANALYSED", "reliability", "medium", frozenset({"document_status"}),
                           (man.evidence_id,), "An attached repair document could not be analysed "
                                               "(extractor failure); it needs human reading."))
    return out


def reliability(f: Facts) -> list[Finding]:
    out = []
    for e in f.all("untrusted_instruction"):
        out.append(Finding("UNTRUSTED_INSTRUCTION", "reliability", "high", frozenset({"untrusted_instruction", "submission_integrity"}),
                           (e.evidence_id,), "The repair document contains instruction-like text; it was "
                                             "ignored as data, and the document needs human verification."))
    for e in f.all("document_status"):
        if e.value != "readable":
            out.append(Finding("LOW_QUALITY_EVIDENCE", "reliability", "medium", frozenset({"document_status"}),
                               (e.evidence_id,), f"The repair document is {e.value} "
                                                 f"({', '.join(e.attributes.get('quality_flags', [])) or 'no detail'})."))
    for e in f.all("repair_amount_conflict"):
        out.append(Finding("LOW_QUALITY_EVIDENCE", "reliability", "medium", frozenset({"repair_amount_conflict"}),
                           (e.evidence_id,), "The repair document states several different totals."))
    for e in f.all("document_kind"):
        if e.value == "unknown":
            out.append(Finding("DOCUMENT_KIND_UNKNOWN", "reliability", "medium", frozenset({"document_kind"}),
                               (e.evidence_id,), "The attached document is not recognised as a repair estimate "
                                                 "or invoice."))
    desc = f.one("incident_description")
    if desc and "instruction_like_text" in desc.attributes.get("quality_flags", []):
        out.append(Finding("UNTRUSTED_INSTRUCTION", "reliability", "high", frozenset({"incident_description", "submission_integrity"}),
                           (desc.evidence_id,), "The claim description contains instruction-like text."))
    return out
