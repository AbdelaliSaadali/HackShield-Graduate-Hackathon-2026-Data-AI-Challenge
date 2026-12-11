"""Offline intake adapter for repository fixtures (the M1 stand-in for the HTTP upload API).

Attachment references in a claims file are resolved relative to that file and MUST stay inside
the repository's `data/` directory; anything else is rejected (no path traversal, no URLs).
"""

from __future__ import annotations

import json
from pathlib import Path

from ..domain.errors import IntakeRejected
from ..paths import DATA_ROOT


def load_claims(claims_path: Path) -> list[dict]:
    rows = json.loads(claims_path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("claims file must contain a JSON list")
    return rows


def resolve_attachments(claims_path: Path, entry: dict, data_root: Path = DATA_ROOT) -> list[tuple[str, bytes]]:
    root = data_root.resolve()
    out: list[tuple[str, bytes]] = []
    for ref in entry.get("attachments", []):
        if not isinstance(ref, str) or "://" in ref or ref.startswith(("/", "~")):
            raise IntakeRejected([f"attachment reference not allowed: {str(ref)[:60]}"])
        target = (claims_path.parent / ref).resolve()
        if root not in target.parents or not target.is_file():
            raise IntakeRejected([f"attachment reference outside the data directory or missing: {ref[:60]}"])
        out.append((target.name, target.read_bytes()))
    return out


def form_bytes(entry: dict) -> bytes:
    return json.dumps(entry, ensure_ascii=False, sort_keys=True).encode("utf-8")
