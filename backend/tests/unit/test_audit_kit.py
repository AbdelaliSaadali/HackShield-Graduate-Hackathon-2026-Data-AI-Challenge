"""Traceability audit kit (format credited to team ORTwins; see app/reporting/audit_kit.py)."""

from __future__ import annotations

import json

import pytest

from app.cli import main
from app.orchestration.pipeline import Pipeline, PipelineConfig
from app.reporting.audit_kit import load_results, render_audit_kit, select_sample

from ..generalization.test_adr0002_generalization import estimate


@pytest.fixture(scope="module")
def records(tmp_path_factory):
    pipe = Pipeline(config=PipelineConfig(isolate_extractors=False, isolate_arbiter=False))
    out = tmp_path_factory.mktemp("results")
    shapes = [(1200, "2026-05-11", "collision", "Front impact at a junction."),
              (1500, "2026-05-11", "collision", "Front impact at a junction."),
              (1200, "2026-04-01", "collision", "Front impact at a junction."),
              (None, None, "mechanical_failure", "Engine breakdown on the motorway."),
              (None, None, "collision", "Front impact at a junction.")]
    for i, (declared, doc_date, itype, desc) in enumerate(shapes * 3):
        cid = f"CLM-AUD-{i:03d}"
        form = {"claim_id": cid, "policy_id": "POL-SYN-AUTO-001", "reported_by": "policyholder",
                "estimated_amount_eur": declared or 1200,
                "incident": {"date": "2026-05-10", "type": itype, "description": desc}}
        att = [("e.txt", estimate("1200", doc_date, zone="pare-chocs avant"))] if doc_date else []
        res = pipe.process(json.dumps(form).encode(), att)
        d = out / "cases" / cid
        d.mkdir(parents=True)
        (d / "decision.json").write_text(json.dumps(res.decision, default=str))
        (d / "evidence-store.json").write_text(json.dumps(res.snapshot.document()))
        (d / "provenance.json").write_text(json.dumps(res.sidecar.model_dump(mode="json")))
    return out


def test_sample_is_deterministic_stratified_and_complete(records):
    recs = load_results(records)
    a = [r["decision"]["claim_id"] for r in select_sample(recs, clear=3, borderline=3)]
    b = [r["decision"]["claim_id"] for r in select_sample(recs, clear=3, borderline=3)]
    assert a == b and len(set(a)) == 6
    routes = {r["decision"]["route"] for r in select_sample(recs, clear=3, borderline=3)}
    assert {"automatic", "human_review", "fraud_review"} <= routes


def test_kit_leaves_the_human_column_blank_and_passes_automatic_checks(records):
    from app.policy.registry import PolicyRegistry
    md, summary = render_audit_kit(load_results(records), PolicyRegistry.load(), clear=3, borderline=3)
    assert summary == {"sampled": 6, "auto_pass": 6, "borderline": 3}
    rows = [ln for ln in md.splitlines() if ln.startswith("| ") and "`CLM-AUD" in ln]
    assert len(rows) == 6 and all(ln.endswith("| all pass |  |  |") for ln in rows)


def test_cli(records, tmp_path):
    out = tmp_path / "kit.md"
    assert main(["audit-kit", "--results", str(records), "--out", str(out)]) == 0
    assert "Text supports conclusion" in out.read_text()
