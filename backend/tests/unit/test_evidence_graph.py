"""Evidence graph (idea credited to team CopyPasteFC; see app/reporting/evidence_graph.py)."""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from app.orchestration.pipeline import Pipeline, PipelineConfig
from app.reporting.evidence_graph import build_evidence_graph, resolve_source_line, to_dot, to_markdown

from ..generalization.test_adr0002_generalization import estimate


@pytest.fixture(scope="module")
def fast() -> Pipeline:
    return Pipeline(config=PipelineConfig(isolate_extractors=False, isolate_arbiter=False))


def _run(fast, attachments, declared=1200, desc="Front impact at a junction."):
    form = {"claim_id": "CLM-GRAPH-1", "policy_id": "POL-SYN-AUTO-001", "reported_by": "policyholder",
            "estimated_amount_eur": declared, "incident": {"date": "2026-05-10", "type": "collision",
                                                           "description": desc}}
    return fast.process(json.dumps(form).encode(), attachments)


@pytest.fixture(scope="module")
def covered(fast):
    return _run(fast, [("e.txt", estimate("1200", "2026-05-11", zone="pare-chocs avant"))])


def _graph(fast, res, store=None):
    return build_evidence_graph(res.decision, store or res.snapshot.document(), res.sidecar, fast.registry)


def test_every_published_citation_is_a_node_with_a_source(fast, covered):
    g = _graph(fast, covered)
    assert g["integrity"] == {"ok": True, "problems": []} and g["published"]
    ids = {n["id"] for n in g["nodes"]}
    assert set(covered.decision["citations"]) <= ids
    by_id = {n["id"]: n for n in g["nodes"]}
    for ev in covered.decision["evidence_citations"]:
        assert by_id[ev]["kind"] == "evidence" and f"src:{ev}" in ids
        assert {"from": ev, "to": f"src:{ev}"} in g["edges"]
    for cid in covered.decision["clause_citations"]:
        assert by_id[cid]["kind"] == "clause" and by_id[cid]["verified"] is True
    amount = next(n for n in g["nodes"] if n["id"] == "ev-doc-repair-amount-total")
    src = by_id["src:ev-doc-repair-amount-total"]
    assert amount["value"] == "1200.00" and src["origin"] == "artifact" and src["locator"].startswith("line=")
    assert len(g["chains"]) == len(covered.decision["assertions"])


def test_renderers(fast, covered):
    g = _graph(fast, covered)
    dot = to_dot(g)
    assert dot.startswith("digraph evidence {") and '"decision" -> "rule:0";' in dot
    md = to_markdown(g)
    assert "integrity: OK" in md and "C-01" in md and "verified" in md


def test_tampered_clause_text_and_missing_evidence_are_reported(fast, covered):
    store = copy.deepcopy(covered.snapshot.document())
    clause = next(e for e in store["evidences"] if e["evidence_id"] == "ev-contract-c-01")
    clause["attributes"]["text"] += " All damage is always reimbursed."
    store["evidences"] = [e for e in store["evidences"] if e["evidence_id"] != "ev-doc-repair-amount-total"]
    g = _graph(fast, covered, store)
    assert not g["integrity"]["ok"]
    joined = " ".join(g["integrity"]["problems"])
    assert "C-01: snapshot clause text does not match" in joined
    assert "ev-doc-repair-amount-total: cited evidence is not in the frozen snapshot" in joined
    assert next(n for n in g["nodes"] if n["id"] == "C-01")["verified"] is False


def test_rejected_proposal_is_shown_as_not_published(fast, monkeypatch):
    from ..generalization.test_adversarial import _attacker
    monkeypatch.setattr(Pipeline, "_arbitrate", _attacker("approve_all"))
    res = _run(fast, [("e.txt", estimate("1200", "2026-05-11", zone="pare-chocs avant"))])
    g = _graph(fast, res)
    assert g["published"] is False and all(c["published"] is False for c in g["chains"])
    assert "rejected" in to_markdown(g)


def test_graph_module_is_not_reachable_from_the_arbiter():
    root = Path(__file__).resolve().parents[2] / "app" / "decision"
    for f in root.glob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        mods = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert not any("reporting" in m for m in mods), f.name


# ------------------------------------------------------------------ confined source lookup
def _store(tmp_path: Path, content: bytes, aid="art-0123456789abcdef") -> tuple[Path, str, str]:
    d = tmp_path / "incoming"
    d.mkdir()
    (d / aid).write_bytes(content)
    return d, aid, hashlib.sha256(content).hexdigest()


def test_source_line_found_with_context(tmp_path):
    content = estimate("1200", "2026-05-11")
    d, aid, sha = _store(tmp_path, content)
    r = resolve_source_line(d, aid, sha, "line=4", "text/plain")
    assert r["found"] and r["text"] == "Montant total TTC: 1200 EUR" and [c["line"] for c in r["context"]] == [2, 3, 4, 5]


@pytest.mark.parametrize("aid", ["../secret", "art-0123456789abcdef/../../x", "/etc/passwd", "art-XYZ", ""])
def test_source_line_refuses_non_server_ids(tmp_path, aid):
    d, _, sha = _store(tmp_path, b"x\n")
    assert resolve_source_line(d, aid, sha, "line=1", "text/plain")["found"] is False


def test_source_line_refuses_symlink_and_hash_mismatch(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_bytes(b"top secret\n")
    d, aid, sha = _store(tmp_path, b"Montant: 1 EUR\n")
    link = d / "art-fedcba9876543210"
    os.symlink(secret, link)
    assert resolve_source_line(d, link.name, hashlib.sha256(b"top secret\n").hexdigest(), "line=1",
                               "text/plain") == {"found": False, "reason": "artifact not found"}
    assert resolve_source_line(d, aid, "0" * 64, "line=1", "text/plain")["reason"].startswith("artifact hash")


@pytest.mark.parametrize("loc", ["line=0", "line=99", "page=1;line=x", "line=1;rm -rf", "document"])
def test_source_line_refuses_bad_locators(tmp_path, loc):
    d, aid, sha = _store(tmp_path, b"a\nb\n")
    assert resolve_source_line(d, aid, sha, loc, "text/plain")["found"] is False
