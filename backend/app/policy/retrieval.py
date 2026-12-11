"""Clause retrieval scoped to the bound contract (architecture section 7.2).

Selection is deterministic: a clause is cited only if its trusted rule applies (coverage or
exclusion matching the incident type, plus the process clauses C-03/C-04/C-05). BM25 over the
same scoped clause set ranks the text and is recorded for transparency and for the retrieval
metric; a BM25 hit alone never makes a clause applicable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rank_bm25 import BM25Okapi

from ..domain.policy import Clause
from ..extractors.text_safety import ascii_fold

PROCESS_KINDS = ("evidence_requirement", "fraud_review", "deductible")


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", ascii_fold(text).lower().replace("_", " "))


@dataclass(frozen=True)
class RetrievedClause:
    clause: Clause
    rule_match: bool
    bm25_score: float
    bm25_rank: int


def retrieve(clauses: tuple[Clause, ...], incident_type: str | None, description: str | None,
             top_k: int = 3) -> list[RetrievedClause]:
    if not clauses:
        return []
    corpus = [_tokens(f"{c.title} {c.text}") for c in clauses]
    bm25 = BM25Okapi(corpus)
    query = _tokens(f"{incident_type or ''} {description or ''}")
    scores = bm25.get_scores(query) if query else [0.0] * len(clauses)
    order = sorted(range(len(clauses)), key=lambda i: (-scores[i], clauses[i].clause_id))
    rank = {i: r + 1 for r, i in enumerate(order)}
    out = []
    for i, c in enumerate(clauses):
        if c.rule.kind in PROCESS_KINDS:
            match = True
        else:
            match = incident_type is not None and incident_type in c.rule.incident_types
        out.append(RetrievedClause(c, match, round(float(scores[i]), 4), rank[i]))
    return sorted(out, key=lambda r: r.clause.clause_id)


def bm25_recall_at_k(retrieved: list[RetrievedClause], k: int = 3) -> float | None:
    """Share of rule-applicable coverage/exclusion clauses that BM25 alone ranks in the top k."""
    targets = [r for r in retrieved if r.rule_match and r.clause.rule.kind not in PROCESS_KINDS]
    if not targets:
        return None
    return sum(r.bm25_rank <= k for r in targets) / len(targets)
