"""Evidence graph for reviewer traceability: Decision -> rule (typed assertion) -> evidence / clause -> source.

Credit: the idea and the node/edge/chain layout come from team CopyPasteFC (github.com/HANINIMarwa,
branch BRANCH_Copy-Paste-FC @14f62cf, `src/vericlaim/evidence_graph.py`, "D19"). Re-implemented for
this architecture with stricter guarantees:

* `build_evidence_graph` reads ONLY published/frozen records: the decision document, the frozen
  EvidenceStore snapshot, the provenance sidecar and the trusted policy registry. It never opens a
  raw file, so it can run anywhere a decision can be shown. It is display-only: nothing in
  `app.decision` imports this package, and the graph cannot alter a decision.
* Every clause node is re-verified against the pinned registry (text SHA-256), and every cited id
  that is missing from the snapshot is reported as an integrity problem instead of being invented.
* `resolve_source_line` (optional, reviewer UI only) shows the raw line an evidence came from. It
  accepts only server-generated artifact ids, stays inside one given directory, refuses symlinks,
  enforces a size limit and checks the artifact SHA-256 against the intake manifest before reading.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from ..policy.registry import PolicyRegistry, text_sha256

MAX_SOURCE_BYTES = 5 * 1024 * 1024
CONTEXT_LINES = 2
_ARTIFACT_ID = re.compile(r"^art-[0-9a-f]{16}$")
_LOCATOR = re.compile(r"^(?:page=(?P<page>\d{1,4});)?line=(?P<line>\d{1,5})$")
_KIND_SHAPE = {"decision": "box", "rule": "box", "evidence": "ellipse", "clause": "ellipse", "source": "note",
               "missing": "octagon"}
_KIND_COLOUR = {"decision": "#bfdbfe", "rule": "#e9d5ff", "evidence": "#fef3c7", "clause": "#dcfce7",
                "source": "#f3f4f6", "missing": "#fecaca"}


def _records(provenance: Any) -> dict[str, dict[str, Any]]:
    if provenance is None:
        return {}
    if hasattr(provenance, "records"):
        return {r.evidence_id: r.model_dump() for r in provenance.records}
    return {r["evidence_id"]: r for r in provenance.get("records", [])}


def _short(value: Any, limit: int = 120) -> str:
    text = value if isinstance(value, str) else repr(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _source_node(ev_id: str, ev: dict[str, Any], rec: dict[str, Any] | None) -> dict[str, Any]:
    attrs = ev.get("attributes", {})
    details = attrs.get("details", {}) if isinstance(attrs.get("details"), dict) else {}
    node = {"id": f"src:{ev_id}", "kind": "source", "source_ref": ev.get("source_ref"),
            "origin": rec.get("origin") if rec else None, "provenance_found": rec is not None}
    if rec and rec.get("origin") == "artifact":
        node.update(artifact_id=rec.get("artifact_id"), artifact_sha256=rec.get("artifact_sha256"),
                    extractor=f"{rec.get('extractor_id')}@{rec.get('extractor_version')}", locator=rec.get("locator"),
                    label=f"{rec.get('artifact_id')} {rec.get('locator') or ''}".strip())
    elif rec and rec.get("origin") == "trusted_registry":
        node.update(registry_source_sha256=rec.get("source_sha256"), label=f"trusted registry {ev.get('source_ref')}")
    else:
        node.update(label=ev.get("source_ref") or "derived")
    excerpt = details.get("excerpt") or details.get("text")
    if excerpt:
        node["excerpt"] = _short(str(excerpt), 200)
    return node


def _clause_node(cid: str, store_ev: dict[str, Any] | None,
                 registry: PolicyRegistry | None) -> tuple[dict[str, Any], list[str]]:
    problems: list[str] = []
    node: dict[str, Any] = {"id": cid, "kind": "clause", "label": cid}
    if store_ev is None:
        problems.append(f"{cid}: cited clause has no evidence in the snapshot")
        node.update(kind="missing", verified=False)
        return node, problems
    value = store_ev.get("attributes", {}).get("value", {})
    text = store_ev.get("attributes", {}).get("text", "")
    snap_ok = bool(text) and text_sha256(text) == value.get("text_sha256")
    contract_id = value.get("contract_id")
    reg = registry.clause(contract_id, cid) if registry is not None and contract_id else None
    reg_ok = reg is not None and reg.text_sha256 == value.get("text_sha256")
    if not snap_ok:
        problems.append(f"{cid}: snapshot clause text does not match its recorded hash")
    if registry is not None and not reg_ok:
        problems.append(f"{cid}: clause text differs from the pinned registry")
    node.update(label=f"{cid} {value.get('title', '')}".strip(), title=value.get("title"), text=text,
                kind_of_rule=value.get("kind"), text_sha256=value.get("text_sha256"), evidence_id=store_ev["evidence_id"],
                verified=snap_ok and (reg_ok if registry is not None else True),
                retrieval=store_ev.get("attributes", {}).get("retrieval"))
    return node, problems


def build_evidence_graph(decision: dict[str, Any], store: dict[str, Any], provenance: Any = None,
                         registry: PolicyRegistry | None = None) -> dict[str, Any]:
    """Nodes, edges, one chain per typed assertion, and integrity problems (empty when fully traceable).

    `decision` is the published decision document; when the proposal was rejected by the validator its
    assertions are shown from `rejected_proposal` and every chain is marked `published: false`."""
    published = decision.get("validator_status") == "passed"
    assertions = decision.get("assertions") or (decision.get("rejected_proposal") or {}).get("assertions") or []
    evidences = {e["evidence_id"]: e for e in store.get("evidences", [])}
    records = _records(provenance)
    head = f"{decision.get('decision')} / {decision.get('route')}"
    nodes: dict[str, dict[str, Any]] = {"decision": {
        "id": "decision", "kind": "decision", "label": head, "status": decision.get("status"),
        "validator_status": decision.get("validator_status"), "explanation": decision.get("explanation"),
        "eligible_amount_eur": decision.get("eligible_amount_eur_text"), "published": published}}
    edges: list[dict[str, str]] = []
    chains: list[dict[str, Any]] = []
    problems: list[str] = []

    for i, a in enumerate(assertions):
        rid = f"rule:{i}"
        nodes[rid] = {"id": rid, "kind": "rule", "label": f"{a['predicate']} = {_short(a['value'], 40)}",
                      "predicate": a["predicate"], "value": a["value"]}
        edges.append({"from": "decision", "to": rid})
        chain = {"predicate": a["predicate"], "value": a["value"], "published": published, "evidence": [],
                 "clauses": []}
        for ev_id in a.get("evidence_ids", []):
            ev = evidences.get(ev_id)
            if ev is None:
                problems.append(f"{ev_id}: cited evidence is not in the frozen snapshot")
                nodes.setdefault(ev_id, {"id": ev_id, "kind": "missing", "label": f"{ev_id} (not in snapshot)"})
                edges.append({"from": rid, "to": ev_id})
                chain["evidence"].append({"evidence_id": ev_id, "found": False})
                continue
            attrs = ev.get("attributes", {})
            rec = records.get(ev_id)
            if records and rec is None:
                problems.append(f"{ev_id}: no provenance record")
            nodes.setdefault(ev_id, {"id": ev_id, "kind": "evidence", "label": ev_id, "field": attrs.get("field"),
                                     "value": attrs.get("value"), "statement": ev.get("claim"),
                                     "source_type": ev.get("source_type"), "confidence": ev.get("confidence"),
                                     "quality_flags": attrs.get("quality_flags", [])})
            src = _source_node(ev_id, ev, rec)
            nodes.setdefault(src["id"], src)
            edges += [{"from": rid, "to": ev_id}, {"from": ev_id, "to": src["id"]}]
            chain["evidence"].append({"evidence_id": ev_id, "found": True, "statement": ev.get("claim"),
                                      "source": src})
        for cid in a.get("clause_ids", []):
            if cid not in nodes:
                node, probs = _clause_node(cid, evidences.get(f"ev-contract-{cid.lower()}"), registry)
                nodes[cid] = node
                problems += probs
                if node["kind"] == "clause":
                    rec = records.get(node["evidence_id"])
                    src = _source_node(node["evidence_id"], evidences[node["evidence_id"]], rec)
                    nodes.setdefault(src["id"], src)
                    edges.append({"from": cid, "to": src["id"]})
            edges.append({"from": rid, "to": cid})
            chain["clauses"].append({"clause_id": cid, "verified": nodes[cid].get("verified", False),
                                     "text": nodes[cid].get("text")})
        chains.append(chain)

    return {"claim_id": decision.get("claim_id"), "run_id": decision.get("run_id"),
            "snapshot_sha256": decision.get("snapshot_sha256"), "published": published,
            "nodes": list(nodes.values()), "edges": edges, "chains": chains,
            "integrity": {"ok": not problems, "problems": sorted(set(problems))}}


def _esc(text: Any) -> str:
    return str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def to_dot(graph: dict[str, Any]) -> str:
    """Graphviz DOT text (left to right)."""
    out = ["digraph evidence {", "  rankdir=LR;", '  node [fontname="Helvetica", fontsize=10, style=filled];']
    for n in graph["nodes"]:
        out.append(f'  "{_esc(n["id"])}" [label="{_esc(_short(n.get("label", n["id"]), 60))}", '
                   f'shape={_KIND_SHAPE[n["kind"]]}, fillcolor="{_KIND_COLOUR[n["kind"]]}"];')
    out += [f'  "{_esc(e["from"])}" -> "{_esc(e["to"])}";' for e in graph["edges"]]
    return "\n".join(out + ["}"]) + "\n"


def to_markdown(graph: dict[str, Any]) -> str:
    """Reviewer-readable chains: rule -> evidence (with source) -> clause (with verified text)."""
    d = next(n for n in graph["nodes"] if n["id"] == "decision")
    lines = [f"### Evidence graph — {graph['claim_id']} ({d['label']})", "",
             f"Snapshot `{graph['snapshot_sha256']}` · validator: {d['validator_status']} · "
             f"integrity: {'OK' if graph['integrity']['ok'] else 'PROBLEMS'}", ""]
    if not graph["published"]:
        lines += ["> The automated proposal was **rejected** by the validator; chains below are shown for "
                  "review only and are not a decision.", ""]
    for c in graph["chains"]:
        lines.append(f"- **{c['predicate']}** = `{c['value']}`")
        for e in c["evidence"]:
            if not e["found"]:
                lines.append(f"  - evidence `{e['evidence_id']}`: **not in snapshot**")
                continue
            src = e["source"]
            where = src.get("label", "")
            excerpt = f" — “{src['excerpt']}”" if src.get("excerpt") else ""
            lines.append(f"  - evidence `{e['evidence_id']}`: {e['statement']} _(source: {where}){excerpt}_")
        for cl in c["clauses"]:
            mark = "verified" if cl["verified"] else "**NOT VERIFIED**"
            lines.append(f"  - clause `{cl['clause_id']}` ({mark}): {_short(cl.get('text') or '', 300)}")
    for p in graph["integrity"]["problems"]:
        lines.append(f"- integrity problem: {p}")
    return "\n".join(lines) + "\n"


def resolve_source_line(incoming_dir: Path, artifact_id: str, expected_sha256: str, locator: str,
                        media_type: str) -> dict[str, Any]:
    """Display-only lookup of the raw line behind an evidence locator. Never raises; returns
    `{"found": False, "reason": ...}` on any refusal. Not available to the arbiter."""
    def no(reason: str) -> dict[str, Any]:
        return {"found": False, "reason": reason}

    try:
        if not _ARTIFACT_ID.match(artifact_id or ""):
            return no("artifact id is not a server-generated id")
        m = _LOCATOR.match(locator or "")
        if m is None:
            return no("locator is not a line locator")
        base = Path(incoming_dir).resolve(strict=True)
        candidate = base / artifact_id
        if candidate.is_symlink() or not candidate.is_file():
            return no("artifact not found")
        path = candidate.resolve(strict=True)
        if path.parent != base:
            return no("artifact outside the permitted directory")
        if path.stat().st_size > MAX_SOURCE_BYTES:
            return no("artifact too large for display")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected_sha256:
            return no("artifact hash differs from the intake manifest")
        if media_type == "text/plain":
            lines = data.decode("utf-8").splitlines()
            number = int(m.group("line"))
            texts = lines
        elif media_type == "application/pdf":
            from ..extractors.document import _read_pdf  # same reader as extraction: same numbering
            pdf_lines = _read_pdf(data)
            number = int(m.group("line"))
            texts = [ln.text for ln in pdf_lines]
        else:
            return no(f"no line view for {media_type}")
        if not 1 <= number <= len(texts):
            return no("line out of range")
        i = number - 1
        ctx = [{"line": j + 1, "text": _short(texts[j].rstrip(), 200)}
               for j in range(max(0, i - CONTEXT_LINES), min(len(texts), i + CONTEXT_LINES + 1))]
        return {"found": True, "artifact_id": artifact_id, "line": number, "page": m.group("page"),
                "text": _short(texts[i].strip(), 200), "context": ctx}
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        return no(f"unreadable ({type(exc).__name__})")
