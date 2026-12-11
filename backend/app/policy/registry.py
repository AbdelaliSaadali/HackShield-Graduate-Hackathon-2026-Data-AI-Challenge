"""Trusted policy/contract registry, pinned by SHA-256 (architecture sections 3.4, 7.1).

The claim's policy_id is used only as a lookup key. A user-uploaded document can never add or
change a policy or clause: the registry is built from pinned repository files at startup.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml

from ..domain.policy import Clause, ClauseRule, Policy, PolicyBinding
from ..paths import CONFIG_DIR, REPO_ROOT


class RegistryUntrusted(RuntimeError):
    pass


_CLAUSE_HEADING = re.compile(r"^##\s+Clause\s+(C-\d{2})\s*[-–—]\s*(.+?)\s*$")


def normalize_clause_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def text_sha256(text: str) -> str:
    return hashlib.sha256(normalize_clause_text(text).encode("utf-8")).hexdigest()


def parse_contract(markdown: str) -> list[tuple[str, str, str]]:
    """Split the contract into (clause_id, title, text) at clause granularity."""
    out: list[tuple[str, str, str]] = []
    current: list | None = None
    for line in markdown.splitlines():
        m = _CLAUSE_HEADING.match(line)
        if m:
            if current:
                out.append((current[0], current[1], normalize_clause_text(" ".join(current[2]))))
            current = [m.group(1), m.group(2), []]
        elif current is not None and not line.startswith("#"):
            current[2].append(line)
    if current:
        out.append((current[0], current[1], normalize_clause_text(" ".join(current[2]))))
    ids = [c[0] for c in out]
    if len(ids) != len(set(ids)):
        raise RegistryUntrusted("duplicate clause id in contract")
    return out


@dataclass(frozen=True)
class PolicyRegistry:
    rule_version: str
    policies: tuple[Policy, ...]
    clauses: dict[str, tuple[Clause, ...]]  # contract_id -> clauses
    source_hashes: dict[str, str]

    @classmethod
    def load(cls, rules_path: Path | None = None, root: Path = REPO_ROOT) -> PolicyRegistry:
        rules = yaml.safe_load((rules_path or CONFIG_DIR / "policy-rules.yaml").read_text(encoding="utf-8"))
        hashes: dict[str, str] = {}
        for rel, pinned in rules["trusted_sources"].items():
            actual = hashlib.sha256((root / rel).read_bytes()).hexdigest()
            if actual != pinned:
                raise RegistryUntrusted(f"trusted source changed: {rel}")
            hashes[rel] = actual

        contracts: dict[str, tuple[Clause, ...]] = {}
        for cid, spec in rules["contracts"].items():
            if spec["file"] not in hashes:
                raise RegistryUntrusted(f"contract {cid} is not a pinned trusted source")
            parsed = parse_contract((root / spec["file"]).read_text(encoding="utf-8"))
            if {p[0] for p in parsed} != set(spec["clauses"]):
                raise RegistryUntrusted(f"contract {cid} clauses do not match the rule file")
            contracts[cid] = tuple(
                Clause(clause_id=c_id, title=title, text=text, text_sha256=text_sha256(text), contract_id=cid,
                       contract_version=spec["version"],
                       rule=ClauseRule(**{k: tuple(v) if isinstance(v, list) else v
                                          for k, v in spec["clauses"][c_id].items()}))
                for c_id, title, text in parsed)

        pol_rel = rules["policies_file"]
        if pol_rel not in hashes:
            raise RegistryUntrusted("policies file is not pinned")
        policies = []
        for row in json.loads((root / pol_rel).read_text(encoding="utf-8")):
            contract_id = rules["product_contract"].get(row["product"])
            if contract_id not in contracts:
                raise RegistryUntrusted(f"no trusted contract for product {row['product']}")
            policies.append(Policy(
                policy_id=row["policy_id"], version=rules["policy_version"], product=row["product"],
                effective_from=date.fromisoformat(row["effective_from"]),
                effective_to=date.fromisoformat(row["effective_to"]),
                coverage=tuple(row["coverage"]), deductible_eur=Decimal(str(row["deductible_eur"])).quantize(Decimal("0.01")),
                contract_id=contract_id, source_sha256=hashes[pol_rel]))
        return cls(rules["rule_version"], tuple(policies), contracts, hashes)

    def bind(self, policy_id: str, incident_date: date | None) -> PolicyBinding:
        matches = [p for p in self.policies if p.policy_id == policy_id]
        if not matches:
            return PolicyBinding(status="not_found", reason=f"policy {policy_id} is not in the trusted registry")
        if incident_date is None:
            return PolicyBinding(status="ambiguous", reason="incident date unavailable for policy binding")
        in_force = [p for p in matches if p.effective_from <= incident_date <= p.effective_to]
        if len(in_force) > 1:
            return PolicyBinding(status="ambiguous", reason="several policy versions in force on the incident date")
        if not in_force:
            return PolicyBinding(status="not_in_force", policy=matches[0],
                                 reason=f"incident date {incident_date} is outside the policy period")
        return PolicyBinding(status="bound", policy=in_force[0], reason="policy in force on the incident date")

    def clause(self, contract_id: str, clause_id: str) -> Clause | None:
        return next((c for c in self.clauses.get(contract_id, ()) if c.clause_id == clause_id), None)

    def contract_clauses(self, contract_id: str) -> tuple[Clause, ...]:
        return self.clauses.get(contract_id, ())

    def contract_sha(self, contract_id: str) -> str:
        return next(h for rel, h in self.source_hashes.items() if rel.endswith(".md") and contract_id in rel)
