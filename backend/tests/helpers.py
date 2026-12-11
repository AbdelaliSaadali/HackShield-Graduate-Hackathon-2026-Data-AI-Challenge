"""Test helpers: artifact contexts and a dependency-free minimal PDF writer."""

from __future__ import annotations

import hashlib

from app.domain.artifacts import Artifact
from app.extractors.base import ExtractionContext


def ctx(content: bytes, media_type: str, role: str = "repair_document", claim_id: str = "CLM-T-1",
        run_id: str = "run-t", generation: str = "gen-1", artifact_id: str = "art-1") -> ExtractionContext:
    art = Artifact(artifact_id=artifact_id, claim_id=claim_id, run_id=run_id, role=role, media_type=media_type,
                   sha256=hashlib.sha256(content).hexdigest(), byte_count=len(content))
    return ExtractionContext(claim_id=claim_id, run_id=run_id, generation=generation, artifact=art, content=content)


def minimal_pdf(lines: list[str], extra_catalog: str = "") -> bytes:
    """A one-page PDF with a real text layer (Helvetica, WinAnsi)."""
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    ops = ["BT", "/F1 11 Tf", "14 TL", "50 780 Td"]
    for line in lines:
        ops.append(f"({esc(line)}) Tj T*")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    objs = [
        f"<< /Type /Catalog /Pages 2 0 R {extra_catalog}>>".encode(),
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 5 0 R >> >> "
        b"/Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
