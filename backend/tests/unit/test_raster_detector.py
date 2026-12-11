"""Experimental raster damage detector (vision/raster.py, VisionExtractor raster branch, options, gateway, rules).

Fast tests use a stub detector; tests marked `real model` use the pinned reLU ONNX file when it is present
(it is never committed: var/external/models/relu/...) and are skipped otherwise.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from PIL import Image

from app.domain.errors import ErrorCode
from app.evidence.gateway import ALLOWED_FIELDS
from app.extractors import options as O
from app.extractors.runner import run_inprocess, run_isolated
from app.extractors.vision import VisionExtractor
from app.orchestration.pipeline import Pipeline, PipelineConfig
from app.paths import REPO_ROOT
from app.risk import rules
from app.risk.assess import FraudConfig
from app.vision import raster
from app.vision.yolo_onnx import Detection, ModelError

from ..generalization.test_adr0002_generalization import estimate
from ..helpers import ctx

OPTS = O.raster_options("relu_yolo26s_o2m")
REAL = Path(OPTS["path"])
VEHIDE = REPO_ROOT / "var/external/vehide/test_coco"
needs_model = pytest.mark.skipif(not REAL.is_file(), reason="pinned model not present (kept outside Git)")


def jpeg(rgb=(120, 120, 120), size=(320, 240), fmt="JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, rgb).save(buf, format=fmt)
    return buf.getvalue()


class Stub:
    sha256 = "ab" * 32

    def __init__(self, dets=None, error: Exception | None = None):
        self.dets, self.error, self.seen = dets or [], error, []

    def predict(self, img, *, conf, iou):
        self.seen.append((img.size, conf, iou))
        if self.error:
            raise self.error
        return [d for d in self.dets if d.score >= conf], 1.0


def extractor(stub: Stub) -> VisionExtractor:
    ex = VisionExtractor(raster=OPTS)
    ex._detector = stub
    return ex


def photo_ctx(data: bytes, media="image/jpeg"):
    return ctx(data, media, role="damage_photo")


# ------------------------------------------------------------------ flag and options
def test_flag_off_by_default_keeps_raster_photos_unsupported(monkeypatch):
    for k in (O.RASTER_FLAG, O.RASTER_PATH, O.OCR_FLAG):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(O, "_env", lambda env: dict(env or {}))  # ignore any local .env
    assert O.load_extractor_options() == {"vision": {}, "document": {}}
    assert PipelineConfig(extractor_options=O.load_extractor_options()).extractor_options["vision"] == {}
    p = VisionExtractor().extract(photo_ctx(jpeg()))
    assert p.status == "not_applicable" and p.claims[0].value == "unsupported"


def test_flags_resolve_to_explicit_options_and_unknown_values_are_refused(monkeypatch):
    monkeypatch.setattr(O, "_env", lambda env: dict(env or {}))
    got = O.load_extractor_options({O.RASTER_FLAG: "relu_yolo26s_o2m", O.OCR_FLAG: "rapidocr"})
    assert got["vision"]["raster"]["sha256"] == OPTS["sha256"] and got["document"] == {"ocr_engine": "rapidocr"}
    with pytest.raises(O.OptionsError):
        O.load_extractor_options({O.RASTER_FLAG: "some_other_model"})
    with pytest.raises(O.OptionsError):
        O.load_extractor_options({O.OCR_FLAG: "cloud_ocr"})


def test_pinned_hash_matches_the_benchmarked_export():
    """The pinned SHA-256 is the exact file evaluated in docs/training/vehide-detector-comparison.md."""
    doc = (REPO_ROOT / "docs/training/vehide-detector-comparison.md").read_text(encoding="utf-8")
    assert OPTS["sha256"] == "1ba9eb619bebd965847d37a1f1ec67c9a187c2b77d443d85652b62dad79d6df3"
    assert "1ba9eb61" in doc and OPTS["thresholds"]["detect"] == 0.25 and OPTS["thresholds"]["confident"] == 0.5


# ------------------------------------------------------------------ model loading
def test_missing_model_is_model_unavailable_not_a_crash(tmp_path):
    ex = VisionExtractor(raster={**OPTS, "path": str(tmp_path / "absent.onnx")})
    ex.prepare()
    p = ex.extract(photo_ctx(jpeg()))
    assert p.status == "failed" and p.errors[0].code == ErrorCode.MODEL_UNAVAILABLE


def test_model_with_wrong_hash_is_refused_before_loading(tmp_path):
    bad = tmp_path / "m.onnx"
    bad.write_bytes(b"not the pinned model")
    with pytest.raises(ModelError, match="differs from the pinned"):
        raster.load_detector({**OPTS, "path": str(bad)})
    ex = VisionExtractor(raster={**OPTS, "path": str(bad)})
    ex.prepare()
    assert ex.extract(photo_ctx(jpeg())).errors[0].code == ErrorCode.MODEL_UNAVAILABLE


def test_symlinked_model_is_refused(tmp_path):
    link = tmp_path / "m.onnx"
    link.symlink_to(tmp_path / "elsewhere.onnx")
    with pytest.raises(ModelError):
        raster.load_detector({**OPTS, "path": str(link)})


# ------------------------------------------------------------------ input validation
@pytest.mark.parametrize("data,media,flag", [
    (jpeg(fmt="PNG"), "image/jpeg", "format_does_not_match_declared_type"),
    (jpeg()[:200], "image/jpeg", "undecodable_image"),
    (b"\xff\xd8\xff\xe0 not really a jpeg", "image/jpeg", "undecodable_image"),
    (jpeg(size=(40, 300)), "image/jpeg", "image_too_small"),
    (jpeg(size=(4000, 3000)), "image/jpeg", "too_many_pixels"),
], ids=["png_declared_jpeg", "truncated", "garbage", "too_small", "too_many_pixels"])
def test_invalid_photos_are_low_quality_and_never_reach_the_model(data, media, flag):
    stub = Stub()
    ex = VisionExtractor(raster={**OPTS, "limits": {**OPTS["limits"], "max_pixels": 5_000_000}})
    ex._detector = stub
    p = ex.extract(photo_ctx(data, media))
    assert p.status == "low_quality" and p.claims[0].value == "low_quality" and p.claims[0].quality_flags == [flag]
    assert stub.seen == []


def test_exif_orientation_is_applied_before_inference():
    img = Image.new("RGB", (300, 100), (90, 90, 90))
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    stub = Stub()
    extractor(stub).extract(photo_ctx(buf.getvalue()))
    assert stub.seen[0][0] == (100, 300)


# ------------------------------------------------------------------ outputs and evidence
def test_detections_are_recorded_with_boxes_categories_scores_model_and_provenance():
    stub = Stub([Detection("broken_glass", 6, 0.91, (10.0, 12.0, 200.0, 150.0)),
                 Detection("scratch", 5, 0.30, (1.0, 2.0, 30.0, 40.0))])
    p = extractor(stub).extract(photo_ctx(jpeg()))
    assert p.status == "ok" and p.extractor_id == "vision-raster-detector"
    assert p.extractor_version == f"yolo-onnx-v1+relu_yolo26s_o2m@{'ab' * 6}"
    det = next(c for c in p.claims if c.field == "image_damage_detection")
    v = det.value
    assert v["damage_detected"] and v["confident"] and v["categories"] == ["broken_glass", "scratch"]
    assert v["detections"][0] == {"label": "broken_glass", "score": 0.91, "box": [10.0, 12.0, 200.0, 150.0]}
    assert v["model_id"] == "relu_yolo26s_o2m" and v["model_sha256"] == "ab" * 32 and v["image_size"] == [320, 240]
    assert "AGPL-3.0" in det.extra["model_license"] and det.extra["experimental"] is True
    assert "experimental_detector" in det.quality_flags and ALLOWED_FIELDS["image"]["image_damage_detection"](v)


def test_invalid_model_output_is_rejected_explicitly():
    p = extractor(Stub(error=ModelError("non-finite or non-float output"))).extract(photo_ctx(jpeg()))
    assert p.status == "failed" and p.errors[0].code == ErrorCode.EXTRACTION_FAILED and not p.claims


@pytest.mark.parametrize("mutate", [
    lambda v: v.update(extra=1),
    lambda v: v["detections"][0].update(label="rust"),
    lambda v: v["detections"][0].update(score=1.5),
    lambda v: v["detections"][0].update(box=[5, 5, 1, 1]),
    lambda v: v["detections"][0].update(box=[0, 0, float("nan"), 3]),
    lambda v: v.update(damage_detected=False),  # inconsistent with the detection list
    lambda v: v.update(model_sha256="xyz"),
    lambda v: v.update(categories=["covered"]),
])
def test_gateway_refuses_malformed_detection_values(mutate):
    p = extractor(Stub([Detection("dent", 2, 0.8, (1.0, 1.0, 50.0, 50.0))])).extract(photo_ctx(jpeg()))
    v = json.loads(json.dumps(next(c for c in p.claims if c.field == "image_damage_detection").value))
    assert ALLOWED_FIELDS["image"]["image_damage_detection"](v)
    mutate(v)
    assert not ALLOWED_FIELDS["image"]["image_damage_detection"](v)


# ------------------------------------------------------------------ rules: review only, never fraud
def _findings(dets):
    from app.domain.evidence import Evidence

    v = extractor(Stub(dets)).extract(photo_ctx(jpeg())).claims[0].value
    ev = Evidence(evidence_id="ev-img-image-damage-detection", source_type="image", source_ref="artifact:a#raster",
                  claim="x", confidence=0.5, attributes={"field": "image_damage_detection", "value": v})
    return rules.raster_findings(rules.Facts([ev]))


def test_rules_confident_supports_uncertain_and_none_go_to_review_with_zero_fraud_weight():
    assert _findings([Detection("dent", 2, 0.8, (1.0, 1.0, 50.0, 50.0))]) == []
    unc = _findings([Detection("dent", 2, 0.3, (1.0, 1.0, 50.0, 50.0))])
    none = _findings([])
    assert [f.code for f in unc] == ["IMAGE_DAMAGE_UNCERTAIN"] and [f.code for f in none] == ["NO_VISIBLE_DAMAGE"]
    weights = FraudConfig.load().weights
    for f in unc + none:
        assert f.category == "reliability" and weights[f.code] == 0.0


# ------------------------------------------------------------------ pipeline: the property is not vacuous
@pytest.fixture
def stub_pipe(monkeypatch):
    holder = {}
    monkeypatch.setattr(raster, "load_detector", lambda opts: holder["stub"])
    pipe = Pipeline(config=PipelineConfig(isolate_extractors=False, isolate_arbiter=False,
                                          extractor_options={"vision": {"raster": OPTS}, "document": {}}))
    return pipe, holder


def _claim(pipe, photo):
    form = {"claim_id": "CLM-RAS-1", "policy_id": "POL-SYN-AUTO-001", "reported_by": "policyholder",
            "estimated_amount_eur": 1200, "incident": {"date": "2026-05-10", "type": "collision",
                                                       "description": "Lateral impact on the door."}}
    att = [("e.txt", estimate("1200", "2026-05-10", zone="portiere avant gauche"))] + ([photo] if photo else [])
    return pipe.process(json.dumps(form).encode(), att)


def test_uncertain_or_absent_damage_sends_an_automatic_coverage_decision_to_review(stub_pipe):
    pipe, holder = stub_pipe
    holder["stub"] = Stub()
    base = _claim(pipe, None).decision
    assert (base["decision"], base["route"]) == ("covered", "automatic")
    holder["stub"] = Stub([Detection("dent", 2, 0.8, (1.0, 1.0, 50.0, 50.0))])
    clear = _claim(pipe, ("p.jpg", jpeg())).decision
    assert (clear["decision"], clear["route"], clear["eligible_amount_eur_text"]) == \
        (base["decision"], base["route"], base["eligible_amount_eur_text"])
    for dets, code in (([Detection("scratch", 5, 0.3, (1.0, 1.0, 50.0, 50.0))], "IMAGE_DAMAGE_UNCERTAIN"),
                       ([], "NO_VISIBLE_DAMAGE")):
        holder["stub"] = Stub(dets)
        res = _claim(pipe, ("p.jpg", jpeg()))
        d = res.decision
        assert (d["decision"], d["route"], d["fraud_risk"]) == ("undetermined", "human_review", "low"), code
        issues = {i["code"]: i["materiality"] for i in res.snapshot.document()["consistency"]["issue_details"]}
        assert issues == {code: "ambiguous"}
    holder["stub"] = Stub(error=ModelError("bad"))
    d = _claim(pipe, ("p.jpg", jpeg())).decision
    assert (d["decision"], d["route"]) == ("undetermined", "human_review")


def test_detection_evidence_and_sidecar_carry_model_identity(stub_pipe):
    pipe, holder = stub_pipe
    holder["stub"] = Stub([Detection("broken_lamp", 0, 0.7, (5.0, 5.0, 90.0, 60.0))])
    res = _claim(pipe, ("p.jpg", jpeg()))
    ev = next(e for e in res.snapshot.document()["evidences"]
              if e["attributes"]["field"] == "image_damage_detection")
    assert ev["attributes"]["value"]["detections"][0]["label"] == "broken_lamp"
    assert ev["attributes"]["provenance"]["extractor"].startswith("vision-raster-detector@yolo-onnx-v1+relu_yolo26s_o2m@")
    prov = res.sidecar.get(ev["evidence_id"])
    assert prov.extractor_id == "vision-raster-detector" and prov.artifact_sha256 and prov.origin == "artifact"
    # the decision never cites the photo as a reason for coverage or amount
    cited = {c for a in res.decision.get("assertions", []) for c in a.get("evidence_ids", [])}
    assert ev["evidence_id"] not in cited


# ------------------------------------------------------------------ real model, real sandbox
@needs_model
def test_real_model_runs_in_the_extractor_sandbox_with_hash_pinning():
    out = run_isolated("vision", photo_ctx(jpeg((128, 128, 128), (640, 480))), 30, options={"raster": OPTS})
    assert out.error is None and out.proposal.status == "ok"
    assert out.proposal.extractor_version.endswith("@1ba9eb619beb")
    v = next(c for c in out.proposal.claims if c.field == "image_damage_detection").value
    assert ALLOWED_FIELDS["image"]["image_damage_detection"](v)


@needs_model
def test_real_model_timeout_is_a_safe_job_timeout():
    out = run_isolated("vision", photo_ctx(jpeg()), deadline_s=0.2, retries=0, options={"raster": OPTS})
    assert out.proposal is None and out.error.code == ErrorCode.JOB_TIMEOUT


@needs_model
@pytest.mark.skipif(not VEHIDE.is_dir(), reason="VehiDE evaluation split not present (kept outside Git)")
def test_real_model_finds_damage_on_a_vehide_test_photo_identically_in_and_out_of_the_sandbox():
    coco = json.loads((VEHIDE / "_annotations.coco.json").read_text())
    data = (VEHIDE / coco["images"][0]["file_name"]).read_bytes()
    iso = run_isolated("vision", photo_ctx(data), 30, options={"raster": OPTS}).proposal
    inp = run_inprocess("vision", photo_ctx(data), options={"raster": OPTS}).proposal
    vi = next(c for c in iso.claims if c.field == "image_damage_detection").value
    vp = next(c for c in inp.claims if c.field == "image_damage_detection").value
    assert vi["damage_detected"] and vi == vp
