"""Trusted registry, binding, retrieval and amounts (FR-04, CT-007, CT-019 groundwork)."""

from __future__ import annotations

import shutil
from datetime import date
from decimal import Decimal

import pytest

from app.paths import REPO_ROOT
from app.policy.amounts import eligible_amount, money
from app.policy.registry import PolicyRegistry, RegistryUntrusted, parse_contract
from app.policy.retrieval import bm25_recall_at_k, retrieve


@pytest.fixture(scope="module")
def reg() -> PolicyRegistry:
    return PolicyRegistry.load()


def test_contract_has_exactly_the_five_official_clauses(reg):
    clauses = reg.contract_clauses("auto-policy-synthetic")
    assert [c.clause_id for c in clauses] == ["C-01", "C-02", "C-03", "C-04", "C-05"]
    assert clauses[0].title == "Collision damage"
    assert "between the policy effective dates" in clauses[0].text


def test_binding_in_force(reg):
    b = reg.bind("POL-SYN-AUTO-001", date(2026, 11, 17))
    assert b.status == "bound" and b.policy.deductible_eur == Decimal("300.00")


def test_binding_unknown_policy(reg):
    assert reg.bind("POL-NOPE", date(2026, 11, 17)).status == "not_found"


def test_ct007_binding_outside_period(reg):
    b = reg.bind("POL-SYN-AUTO-003", date(2026, 5, 1))  # policy starts 2026-06-01
    assert b.status == "not_in_force"


def test_tampered_trusted_source_refuses_to_load(tmp_path):
    for rel in ("configs", "data/synthetic-dataset"):
        shutil.copytree(REPO_ROOT / rel, tmp_path / rel)
    contract = tmp_path / "data/synthetic-dataset/contracts/auto-policy-synthetic.md"
    contract.write_text(contract.read_text().replace("is excluded", "is covered"))
    with pytest.raises(RegistryUntrusted):
        PolicyRegistry.load(rules_path=tmp_path / "configs/policy-rules.yaml", root=tmp_path)


def test_parse_contract_rejects_duplicate_ids():
    with pytest.raises(RegistryUntrusted):
        parse_contract("## Clause C-01 - A\nx\n## Clause C-01 - B\ny\n")


def test_retrieval_selects_by_rule_and_records_bm25(reg):
    got = retrieve(reg.contract_clauses("auto-policy-synthetic"), "collision", "Lateral impact while parking.")
    matched = [r.clause.clause_id for r in got if r.rule_match]
    assert matched == ["C-01", "C-03", "C-04", "C-05"]
    assert all(r.bm25_rank >= 1 for r in got)
    assert bm25_recall_at_k(got, k=3) is not None


def test_retrieval_mechanical_failure_matches_exclusion(reg):
    got = retrieve(reg.contract_clauses("auto-policy-synthetic"), "mechanical_failure", "Engine failure.")
    assert [r.clause.clause_id for r in got if r.rule_match] == ["C-02", "C-03", "C-04", "C-05"]


@pytest.mark.parametrize("repair,ded,exp", [("1850", "300", "1550.00"), ("200", "500", "0.00"),
                                            ("1000.005", "0", "1000.01")])
def test_eligible_amount(repair, ded, exp):
    assert eligible_amount(money(repair), money(ded)) == Decimal(exp)
