"""Validate a submission: limits, magic-byte typing, active-content rejection, opaque artifact IDs.

Roles are assigned from the bytes, never from the client-supplied filename. A filename whose
extension disagrees with the sniffed type is rejected (polyglot / disguised files, CT-014).
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

from ..domain.artifacts import Artifact, ArtifactManifest
from ..domain.errors import IntakeRejected

MAX_FILES_PER_CLAIM = 12
MAX_SINGLE_FILE = 15 * 1024 * 1024
MAX_CLAIM_UPLOAD = 50 * 1024 * 1024

_PDF_ACTIVE = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFile|RichMedia|XFA|SubmitForm|ImportData)\b")
_SVG_FORBIDDEN_TAGS = {"script", "foreignobject", "iframe", "object", "embed", "audio", "video", "use", "image"}
_EXT_TYPES = {
    ".pdf": "application/pdf", ".txt": "text/plain", ".svg": "image/svg+xml", ".png": "image/png",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
}
_ROLE = {"application/pdf": "repair_document", "text/plain": "repair_document", "image/svg+xml": "damage_photo",
         "image/png": "damage_photo", "image/jpeg": "damage_photo"}


@dataclass(frozen=True)
class Submission:
    manifest: ArtifactManifest
    contents: dict[str, bytes]  # artifact_id -> bytes (kept private by the caller)

    def for_run(self, run_id: str) -> Submission:
        """Same validated artifacts (same IDs and hashes) bound to a new run, e.g. a retry."""
        arts = [a.model_copy(update={"run_id": run_id}) for a in self.manifest.artifacts]
        return Submission(self.manifest.model_copy(update={"run_id": run_id, "artifacts": arts}), self.contents)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _check_svg(data: bytes) -> str | None:
    try:
        root = SafeET.fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (DefusedXmlException, SafeET.ParseError, ValueError):
        return "svg is not safe well-formed XML"
    if _local(root.tag) != "svg":
        return "root element is not <svg>"
    for el in root.iter():
        if _local(el.tag) in _SVG_FORBIDDEN_TAGS:
            return f"svg contains forbidden element <{_local(el.tag)}>"
        for k, v in el.attrib.items():
            name = _local(k)
            if name.startswith("on"):
                return "svg contains an event handler attribute"
            if name == "href" or "url(" in v.replace(" ", "").lower():
                if not v.strip().startswith("#") and "url(#" not in v.replace(" ", ""):
                    return "svg references an external resource"
    return None


def sniff(data: bytes) -> tuple[str | None, str | None]:
    """Return (media_type, rejection_reason)."""
    if data.startswith(b"%PDF-"):
        if _PDF_ACTIVE.search(data):
            return "application/pdf", "pdf contains active content"
        return "application/pdf", None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", None
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", None
    head = data[:512].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:2048].lower()):
        return "image/svg+xml", _check_svg(data)
    if b"\x00" in data:
        return None, "unsupported binary file type"
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return None, "unsupported file type (not UTF-8 text)"
    return "text/plain", None


def validate_submission(claim_id: str, run_id: str, form_bytes: bytes,
                        attachments: list[tuple[str, bytes]]) -> Submission:
    reasons: list[str] = []
    if len(attachments) > MAX_FILES_PER_CLAIM:
        reasons.append(f"too many files ({len(attachments)} > {MAX_FILES_PER_CLAIM})")
    if sum(len(b) for _, b in attachments) + len(form_bytes) > MAX_CLAIM_UPLOAD:
        reasons.append("total upload size exceeds the limit")
    artifacts: list[Artifact] = []
    contents: dict[str, bytes] = {}

    def add(role: str, media: str, data: bytes, name: str | None) -> None:
        aid = f"art-{uuid.uuid4().hex[:16]}"
        artifacts.append(Artifact(artifact_id=aid, claim_id=claim_id, run_id=run_id, role=role, media_type=media,
                                  sha256=hashlib.sha256(data).hexdigest(), byte_count=len(data),
                                  declared_name=(name or "")[-120:] or None))
        contents[aid] = data

    add("claim_form", "application/json", form_bytes, None)
    for name, data in attachments:
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", name.rsplit("/", 1)[-1])[:120]
        if len(data) == 0:
            reasons.append(f"{safe_name}: empty file")
            continue
        if len(data) > MAX_SINGLE_FILE:
            reasons.append(f"{safe_name}: file exceeds the size limit")
            continue
        media, problem = sniff(data)
        if problem:
            reasons.append(f"{safe_name}: {problem}")
            continue
        ext = "." + safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
        if ext and _EXT_TYPES.get(ext) != media:
            reasons.append(f"{safe_name}: extension does not match content ({media})")
            continue
        add(_ROLE[media], media, data, safe_name)
    if reasons:
        raise IntakeRejected(reasons)
    return Submission(ArtifactManifest(claim_id=claim_id, run_id=run_id, artifacts=artifacts), contents)
