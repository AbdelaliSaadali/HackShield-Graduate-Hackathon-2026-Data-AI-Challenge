from __future__ import annotations

import json
import uuid

from app.intake.fixtures import resolve_attachments
from app.paths import SYNTHETIC_DIR

CLAIMS_FILE = SYNTHETIC_DIR / "claims.json"


def official(claim_id: str) -> dict:
    return next(e for e in json.loads(CLAIMS_FILE.read_text()) if e["claim_id"] == claim_id)


def submit(env, user: str, entry: dict, key: str | None = None, files: list[tuple[str, bytes]] | None = None):
    if files is None:
        files = resolve_attachments(CLAIMS_FILE, entry)
    multipart = [("attachments", (name, data, "application/octet-stream")) for name, data in files]
    return env.client.post("/claims", headers=env.h(user, **{"Idempotency-Key": key or f"k-{uuid.uuid4().hex}"}),
                           data={"claim": json.dumps(entry)}, files=multipart or None)


def submit_and_process(env, user: str, entry: dict):
    r = submit(env, user, entry)
    assert r.status_code == 202, r.text
    assert env.worker().drain() == ["succeeded"]
    return r.json()


def generated(claim_id: str, **over) -> dict:
    base = {"claim_id": claim_id, "policy_id": "POL-SYN-AUTO-001", "reported_by": "policyholder",
            "estimated_amount_eur": 1200,
            "incident": {"date": "2026-05-10", "type": "collision", "description": "Front impact at a junction."}}
    base.update(over)
    return base


def estimate(amount: str = "1200", doc_date: str = "2026-05-11") -> tuple[str, bytes]:
    return ("estimate.txt", f"DEVIS DE REPARATION\nReference: DEV-GEN-1\nZone: aile avant gauche\n"
                            f"Montant total TTC: {amount} EUR\nDate du devis: {doc_date}\n".encode())
