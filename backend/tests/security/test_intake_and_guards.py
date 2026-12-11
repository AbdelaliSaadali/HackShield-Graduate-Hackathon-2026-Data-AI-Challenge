"""Intake hardening (CT-014..016), fixture path safety, audit tamper evidence, repository guards
(no case-specific runtime logic, no oracle reads, no committed secrets: CT-026)."""

from __future__ import annotations

import json
import re

import pytest

from app.domain.errors import IntakeRejected
from app.intake.fixtures import resolve_attachments
from app.intake.validate import sniff, validate_submission
from app.observability.audit import AuditTrail, verify_chain
from app.paths import REPO_ROOT, SYNTHETIC_DIR

FORM = json.dumps({"claim_id": "CLM-T-1", "policy_id": "POL-SYN-AUTO-001", "reported_by": "policyholder",
                   "estimated_amount_eur": 10, "incident": {"date": "2026-05-01", "type": "collision",
                                                            "description": "x"}}).encode()


def _reject(attachments):
    with pytest.raises(IntakeRejected) as exc:
        validate_submission("CLM-T-1", "run-1", FORM, attachments)
    return " ".join(exc.value.reasons)


@pytest.mark.parametrize("name,data,why", [
    ("a.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "forbidden element"),
    ("a.svg", b'<svg xmlns="http://www.w3.org/2000/svg" onload="x()"></svg>', "event handler"),
    ("a.svg", b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]><svg>&x;</svg>', "safe"),
    ("a.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><image href="http://evil/x.png"/></svg>', "forbidden"),
    ("a.pdf", b"%PDF-1.4\n1 0 obj << /OpenAction << /S /JavaScript /JS (app.alert(1)) >> >>", "active content"),
    ("a.txt", b"%PDF-1.4\n%%EOF", "extension does not match"),
    ("a.png", b"hello", "extension does not match"),
    ("a.bin", b"\x00\x01\x02", "unsupported"),
    ("a.txt", b"", "empty"),
])
def test_ct014_dangerous_or_disguised_files_rejected(name, data, why):
    assert why in _reject([(name, data)])


def test_too_many_files_rejected():
    assert "too many files" in _reject([(f"f{i}.txt", b"x") for i in range(13)])


def test_role_comes_from_bytes_not_filename_and_ids_are_opaque():
    sub = validate_submission("CLM-T-1", "run-1", FORM, [("../../etc/passwd.txt", b"Montant total: 10 EUR")])
    art = sub.manifest.artifacts[1]
    assert art.role == "repair_document" and re.fullmatch(r"art-[0-9a-f]{16}", art.artifact_id)
    assert "/" not in (art.declared_name or "")


def test_sniff_accepts_official_svg():
    data = (REPO_ROOT / "data/sample-claim/damage-left-side.svg").read_bytes()
    assert sniff(data) == ("image/svg+xml", None)


@pytest.mark.parametrize("ref", ["/etc/passwd", "../../../../etc/passwd", "https://evil.example/x", "~/.ssh/id_rsa",
                                 "../../configs/policy-rules.yaml"])
def test_fixture_loader_blocks_path_traversal(ref):
    with pytest.raises(IntakeRejected):
        resolve_attachments(SYNTHETIC_DIR / "claims.json", {"attachments": [ref]})


def test_invalid_form_gives_invalid_input_not_a_decision(pipeline):
    res = pipeline.process(b'{"claim_id": "CLM-X", "policy_id": "bad id"}', [])
    assert res.status == "invalid_input" and res.decision["decision"] is None


def test_audit_chain_detects_tampering():
    t = AuditTrail("CLM-T-1", "run-1")
    for i in range(3):
        t.record("stage", "done", "ok", payload={"i": i})
    assert verify_chain(t.events)
    forged = [dict(e) for e in t.events]
    forged[1]["status"] = "rejected"
    assert not verify_chain(forged)
    assert not verify_chain(t.events[:1] + t.events[2:])  # deletion


# ---------------------------------------------------------------- repository guards
RUNTIME = [p for p in (REPO_ROOT / "backend" / "app").rglob("*.py")]
RUNTIME_CONFIGS = list((REPO_ROOT / "configs").glob("*.yaml"))


def test_runtime_has_no_official_claim_ids_or_oracle_reads():
    for p in RUNTIME + RUNTIME_CONFIGS:
        text = p.read_text()
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        assert not re.search(r"CLM-SYN-\d{3}", code), f"{p} contains an official claim id"
        assert "expected-results" not in code and "expected_results" not in code, f"{p} reads the test oracle"
        assert not re.search(r"\b1550\b", code), f"{p} contains an expected amount"


SECRET_PATTERNS = [r"sk-[A-Za-z0-9]{20,}", r"AKIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
                   r"ghp_[A-Za-z0-9]{30,}", r"xox[bap]-[A-Za-z0-9-]{10,}", r"AIza[0-9A-Za-z_-]{35}"]


def test_ct026_no_secrets_in_tracked_sources():
    roots = ["backend", "configs", "contracts", "docs", "Makefile", "pyproject.toml", ".env.example", "README.md"]
    files = []
    for r in roots:
        p = REPO_ROOT / r
        files += [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file() and "__pycache__" not in f.parts]
    for f in files:
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for pat in SECRET_PATTERNS:
            assert not re.search(pat, text), f"possible secret in {f}"
    assert not (REPO_ROOT / ".env").exists() or ".env" in (REPO_ROOT / ".gitignore").read_text()
