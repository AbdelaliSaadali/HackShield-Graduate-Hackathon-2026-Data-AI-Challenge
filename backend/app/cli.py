"""Offline command line (M1 stand-in for the API).

  python -m app.cli run-cases --claims data/synthetic-dataset/claims.json --out results
  python -m app.cli reject-demo --claims data/synthetic-dataset/claims.json [--claim-id <id>]
  python -m app.cli audit-kit --results results [--out results/traceability-audit-kit.md]

`run-cases` never reads the development label file: it only produces outputs. Evaluation against the
development labels lives in the tests (test oracle) and, later, in `make eval`.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

from .domain.decisions import Assertion
from .intake.fixtures import form_bytes, load_claims, resolve_attachments
from .orchestration.pipeline import Pipeline, PipelineConfig
from .paths import REPO_ROOT


def _dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def run_cases(claims: Path, out: Path, isolate: bool) -> int:
    pipe = Pipeline(config=PipelineConfig(isolate_extractors=isolate, isolate_arbiter=isolate,
                                          artifact_root=REPO_ROOT / "var" / "private-artifacts"))
    rows, summary, example = load_claims(claims), [], None
    for entry in rows:
        res = pipe.process(form_bytes(entry), resolve_attachments(claims, entry))
        cid = res.claim_id
        case_dir = out / "cases" / cid
        if res.snapshot is not None:
            _dump(case_dir / "evidence-store.json", res.snapshot.document())
            _dump(case_dir / "provenance.json", res.sidecar.model_dump(mode="json"))
        _dump(case_dir / "decision.json", res.decision)
        _dump(case_dir / "trace.json", {"stages": res.stages, "materiality": res.materiality_trace,
                                        "gateway_rejections": res.gateway_rejections, "retrieval": res.retrieval,
                                        "audit_events": res.audit})
        d = res.decision
        summary.append({"claim_id": cid, "status": d["status"], "decision": d.get("decision"),
                        "route": d.get("route"), "fraud_risk": d.get("fraud_risk"),
                        "fraud_score": d.get("fraud_score"), "eligible_amount_eur": d.get("eligible_amount_eur"),
                        "clauses": d.get("clause_citations"), "validator": d.get("validator_status"),
                        "latency_ms": d.get("latency_ms")})
        print(f"{cid}: {d.get('decision')} / {d.get('route')} / risk={d.get('fraud_risk')} "
              f"/ clauses={d.get('clause_citations')} / amount={d.get('eligible_amount_eur_text')} "
              f"/ validator={d.get('validator_status')} / {d.get('latency_ms')} ms")
        if example is None and d.get("decision") == "covered" and d.get("route") == "automatic":
            example = d  # first published automatic decision serves as the documented example output
    _dump(out / "example-decision.json", example or (summary and json.loads(
        (out / "cases" / summary[0]["claim_id"] / "decision.json").read_text())))
    lat = [s["latency_ms"] for s in summary if s["latency_ms"] is not None]
    _dump(out / "run-summary.json", {
        "cases": summary, "isolated_processes": isolate,
        "latency_ms": {"n": len(lat), "mean": round(statistics.mean(lat), 1) if lat else None,
                       "max": max(lat) if lat else None,
                       "note": "4-case wall-clock on the dev machine; not a p95 estimate (sample too small)"},
        "external_api_calls": 0, "estimated_cost_eur": 0.0})
    return 0


def reject_demo(claims: Path, claim_id: str) -> int:
    """Live demo: tamper with a valid arbiter proposal and show the validator rejecting it."""
    pipe = Pipeline(config=PipelineConfig())
    rows = load_claims(claims)
    entry = next(e for e in rows if e["claim_id"] == claim_id) if claim_id else rows[0]
    claim_id = entry["claim_id"]
    res = pipe.process(form_bytes(entry), resolve_attachments(claims, entry))
    p = res.proposal
    manifest = res.manifest
    attacks = {
        "invented evidence id": p.model_copy(update={"assertions": p.assertions + (Assertion(
            predicate="INCIDENT_TYPE", value=p.assertions[0].value, evidence_ids=("ev-made-up",)),)}),
        "fabricated clause C-99": p.model_copy(update={"assertions": p.assertions + (Assertion(
            predicate="EXCLUSION_APPLIES", value="collision", evidence_ids=p.assertions[0].evidence_ids,
            clause_ids=("C-99",)),)}),
    }
    if p.eligible_amount_eur is not None:
        attacks["inflated eligible amount"] = p.model_copy(update={
            "eligible_amount_eur": p.eligible_amount_eur + 1000,
            "assertions": tuple(a.model_copy(update={"value": str(p.eligible_amount_eur + 1000)})
                                if a.predicate == "ELIGIBLE_AMOUNT" else a for a in p.assertions)})
    print(f"Original proposal for {claim_id}: {p.disposition}/{p.route}, validator ok={res.validation.ok}")
    for name, bad in attacks.items():
        v = pipe.validator.validate(bad, res.snapshot, res.sidecar, manifest)
        print(f"- {name}: ok={v.ok} -> {[f.code for f in v.failures]}")
    return 0


def seed_users() -> int:
    """Create one demo user per role. New passwords are random and printed ONCE to this terminal."""
    import secrets

    from sqlalchemy import select

    from .services import accounts
    from .settings import get_settings
    from .storage.db import Database
    from .storage.models import User

    db = Database(get_settings().database_url or "")
    with db.session() as s:
        for username, role in (("demo-submitter", "submitter"), ("demo-reviewer", "reviewer"),
                               ("demo-investigator", "investigator"), ("demo-auditor", "auditor"),
                               ("demo-admin", "admin")):
            if s.scalar(select(User).where(User.username == username)) is not None:
                print(f"{username:18} exists (password unchanged)")
                continue
            password = secrets.token_urlsafe(15)
            accounts.create_user(s, username, password, role, actor="system:seed")
            print(f"{username:18} role={role:12} password={password}")
    db.dispose()
    return 0


def export_openapi(out: Path) -> int:
    from .api.main import create_app
    from .settings import get_settings

    app = create_app(get_settings(), database=object(), store=object())  # schema only: no DB connection
    _dump(out, app.openapi())
    print(f"wrote {out} ({len(app.openapi()['paths'])} paths)")
    return 0


def audit_kit(results: Path, out: Path, seed: int | None) -> int:
    from .policy.registry import PolicyRegistry
    from .reporting.audit_kit import AUDIT_SEED, load_results, render_audit_kit
    md, summary = render_audit_kit(load_results(results), PolicyRegistry.load(), seed=seed or AUDIT_SEED)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(f"wrote {out}: {summary}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vericlaim")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run-cases")
    r.add_argument("--claims", type=Path, required=True)
    r.add_argument("--out", type=Path, default=Path("results"))
    r.add_argument("--no-isolation", action="store_true", help="debug only: run stages in-process")
    d = sub.add_parser("reject-demo")
    d.add_argument("--claims", type=Path, required=True)
    d.add_argument("--claim-id", default=None, help="defaults to the first claim in the file")
    sub.add_parser("seed-users")
    o = sub.add_parser("export-openapi")
    o.add_argument("--out", type=Path, default=Path("docs/api/openapi.json"))
    k = sub.add_parser("audit-kit", help="manual traceability audit kit from run-cases outputs")
    k.add_argument("--results", type=Path, default=Path("results"))
    k.add_argument("--out", type=Path, default=Path("results/traceability-audit-kit.md"))
    k.add_argument("--seed", type=int, default=None)
    args = ap.parse_args(argv)
    if args.cmd == "audit-kit":
        return audit_kit(args.results, args.out, args.seed)
    if args.cmd == "seed-users":
        return seed_users()
    if args.cmd == "export-openapi":
        return export_openapi(args.out)
    if args.cmd == "run-cases":
        return run_cases(args.claims.resolve(), args.out, not args.no_isolation)
    return reject_demo(args.claims.resolve(), args.claim_id)


if __name__ == "__main__":
    sys.exit(main())
