"""Manual traceability audit kit: a deterministic sample of decisions for a human reviewer.

Credit: the format (fixed-seed sample stratified over rules/routes, clear + borderline cases, automatic
traceability checks next to a deliberately BLANK human-judgement column) comes from team ORTwins
(github.com/8-hao, branch BRANCH_ORTwins @1bf1474, `src/evaluation/audit_kit.py`). Re-implemented on top of
our evidence graph; it reads only `run-cases` outputs (decision, frozen snapshot, provenance).

The automatic checks prove traceability (every cited id exists, every clause matches the pinned registry,
the validator passed); they do NOT prove that the cited text supports the conclusion. That judgement is
left to the human reviewer on purpose.
"""

from __future__ import annotations

import json
import random
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ..policy.registry import PolicyRegistry
from .evidence_graph import build_evidence_graph, to_markdown

AUDIT_SEED = 20261210


def load_results(results_dir: Path) -> list[dict[str, Any]]:
    """Records written by `python -m app.cli run-cases` (cases/<claim_id>/{decision,evidence-store,provenance}.json)."""
    out = []
    for case in sorted((results_dir / "cases").iterdir()):
        files = {n: case / f"{n}.json" for n in ("decision", "evidence-store", "provenance")}
        if not all(p.is_file() for p in files.values()):
            continue
        out.append({k: json.loads(p.read_text(encoding="utf-8")) for k, p in files.items()})
    return out


def is_borderline(rec: dict[str, Any]) -> bool:
    d = rec["decision"]
    return d.get("route") != "automatic" or d.get("validator_status") != "passed" or \
        rec["evidence-store"]["consistency"]["status"] != "consistent"


def select_sample(records: Sequence[dict[str, Any]], *, clear: int = 10, borderline: int = 3,
                  seed: int = AUDIT_SEED) -> list[dict[str, Any]]:
    """Stratified over (decision, route, reason codes) first, then filled at random; fixed seed."""
    rng = random.Random(seed)
    key = lambda r: (r["decision"].get("decision"), r["decision"].get("route"),  # noqa: E731
                     tuple(r["decision"].get("reason_codes") or ()))
    pool_clear = [r for r in records if not is_borderline(r)]
    pool_border = [r for r in records if is_borderline(r)]
    picked: list[dict[str, Any]] = []
    for pool, target in ((pool_clear, clear), (pool_border, borderline)):
        strata: dict[tuple, list] = {}
        for r in pool:
            strata.setdefault(key(r), []).append(r)
        chosen: list[dict[str, Any]] = []
        for k in sorted(strata, key=str):
            group = list(strata[k])
            rng.shuffle(group)
            if len(chosen) < target:
                chosen.append(group[0])
        rest = [r for r in pool if not any(r is c for c in chosen)]
        rng.shuffle(rest)
        chosen += rest[: max(0, target - len(chosen))]
        picked += chosen
    return picked


def automatic_checks(rec: dict[str, Any], registry: PolicyRegistry | None) -> dict[str, bool]:
    d = rec["decision"]
    g = build_evidence_graph(d, rec["evidence-store"], rec["provenance"], registry)
    clauses = [n for n in g["nodes"] if n["kind"] == "clause"]
    return {"validator_passed": d.get("validator_status") == "passed",
            "graph_integrity": g["integrity"]["ok"],
            "clauses_match_registry": all(n.get("verified") for n in clauses),
            "every_citation_in_snapshot": not any(n["kind"] == "missing" for n in g["nodes"]),
            "has_citations": bool(d.get("citations"))}


def render_audit_kit(records: Sequence[dict[str, Any]], registry: PolicyRegistry | None = None, *,
                     seed: int = AUDIT_SEED, clear: int = 10, borderline: int = 3) -> tuple[str, dict[str, int]]:
    sample = select_sample(records, clear=clear, borderline=borderline, seed=seed)
    checks = [automatic_checks(r, registry) for r in sample]
    passed = sum(all(c.values()) for c in checks)
    n_border = sum(is_borderline(r) for r in sample)
    lines = ["# VeriClaim — manual traceability audit kit", "",
             f"- Sampling seed: `{seed}`; {len(sample)} decisions ({len(sample) - n_border} clear, {n_border} borderline) "
             f"out of {len(records)}.",
             f"- Automatic traceability checks passing: **{passed}/{len(sample)}**.",
             "- Reviewer: fill the two blank columns for every case. The automatic checks prove that citations exist "
             "and clause texts match the pinned contract; only a human can judge whether the cited text supports "
             "the conclusion.",
             "- Format credit: team ORTwins (8-hao). Generated from `run-cases` outputs only.", "",
             "| # | Claim | Decision / route | Automatic checks | Text supports conclusion (yes/no) | Reviewer comment |",
             "|---|---|---|---|---|---|"]
    for i, (r, c) in enumerate(zip(sample, checks, strict=True), 1):
        d = r["decision"]
        failed = [k for k, v in c.items() if not v]
        lines.append(f"| {i} | `{d.get('claim_id')}` | {d.get('decision')} / {d.get('route')} | "
                     f"{'all pass' if not failed else 'FAIL: ' + ', '.join(failed)} |  |  |")
    lines.append("")
    for i, r in enumerate(sample, 1):
        g = build_evidence_graph(r["decision"], r["evidence-store"], r["provenance"], registry)
        lines += [f"## Case {i} ({'borderline' if is_borderline(r) else 'clear'})", "",
                  f"Explanation: {r['decision'].get('explanation')}", "", to_markdown(g)]
    return "\n".join(lines) + "\n", {"sampled": len(sample), "auto_pass": passed, "borderline": n_border}
