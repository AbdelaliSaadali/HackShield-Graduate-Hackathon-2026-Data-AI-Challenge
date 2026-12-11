"""Property: an image can never create, flip or pay a coverage outcome (non-negotiable rule 4).

For every claim setting below, the decision WITHOUT an image is the baseline. Adding any image
(damage seen, no damage seen, damage seen elsewhere, other view) may only leave the outcome
unchanged or push it to review: `undetermined`, a non-automatic route and no amount. It may never
turn `not_covered` into `covered` (or back), never change an amount, and never make a claim
automatic that was not. Missing visual evidence must never be read as fraud.

Generated claims only (three policies x four incident shapes x in/out of period dates); none of
the official CLM-SYN cases. Promoted from the M3 ad-hoc check (120 runs, 0 violations).
"""

from __future__ import annotations

import ast
import itertools
import json
from pathlib import Path

import pytest

from app.orchestration.pipeline import Pipeline, PipelineConfig

from .test_adr0002_generalization import drawing, estimate

FRONT_DAMAGE = ("photo.svg", (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="700" viewBox="0 0 1200 700">'
    b'<rect width="1200" height="700" fill="#eef2f5"/><path d="M250 450 L300 200 L900 200 L950 450 Z" fill="#fff" '
    b'stroke="#243746" stroke-width="12"/><rect x="500" y="260" width="200" height="140" fill="#dc4b4b"/></svg>'))

IMAGES = {
    "side_damage": drawing(True, True),
    "side_clean": drawing(False, True),
    "front_clean": drawing(False, False),
    "front_damage": FRONT_DAMAGE,
}
POLICIES = ["POL-SYN-AUTO-001", "POL-SYN-AUTO-002", "POL-SYN-AUTO-003"]
SHAPES = [
    ("collision", "Front impact at a junction.", "pare-chocs avant"),
    ("collision", "Lateral impact on the door.", "portiere avant gauche"),
    ("mechanical_failure", "Engine breakdown on the motorway.", None),
    ("theft", "Vehicle stolen overnight.", None),
]
DATES = ["2026-05-10", "2019-01-10"]  # in period / before every policy period
SETTINGS = list(itertools.product(POLICIES, SHAPES, DATES))


@pytest.fixture(scope="module")
def pipe() -> Pipeline:
    return Pipeline(config=PipelineConfig(isolate_extractors=False, isolate_arbiter=False))


def _outcome(pipe: Pipeline, policy: str, shape, date: str, image) -> dict:
    itype, desc, zone = shape
    attachments = [("e.txt", estimate("1200", date, zone=zone))] if zone else []
    if image is not None:
        attachments.append(image)
    form = {"claim_id": "CLM-ISO-1", "policy_id": policy, "reported_by": "policyholder",
            "estimated_amount_eur": 1200, "incident": {"date": date, "type": itype, "description": desc}}
    return pipe.process(json.dumps(form).encode(), attachments).decision


def _key(d: dict) -> tuple:
    return d["decision"], d["route"], d.get("eligible_amount_eur_text")


@pytest.mark.parametrize("policy,shape,date", SETTINGS,
                         ids=[f"{p[-3:]}-{s[0]}-{s[2] or 'none'}-{d[:4]}" for p, s, d in SETTINGS])
def test_image_can_only_leave_unchanged_or_push_to_review(pipe, policy, shape, date):
    base = _outcome(pipe, policy, shape, date, None)
    for name, image in IMAGES.items():
        d = _outcome(pipe, policy, shape, date, image)
        assert d["status"] not in ("invalid_input",), name
        if _key(d) == _key(base):
            continue
        # The only permitted change is a downgrade to review, with no conclusion and no amount.
        assert d["decision"] == "undetermined", (name, _key(base), _key(d))
        assert d["route"] != "automatic", (name, _key(base), _key(d))
        assert d.get("eligible_amount_eur") is None, (name, _key(base), _key(d))
        # An image never creates a payment and never flips covered <-> not_covered.
        assert not (base["decision"] != "covered" and d["decision"] == "covered")
        # Visual uncertainty alone is never escalated to a fraud accusation.
        if name in ("side_clean", "front_clean"):
            assert d["route"] != "fraud_review", (name, _key(d))


@pytest.mark.parametrize("module", ["arbiter.py", "validator.py"])
def test_decision_modules_never_read_image_fields(module):
    """Static guard: coverage and amount logic cannot depend on image evidence fields."""
    src = (Path(__file__).resolve().parents[2] / "app" / "decision" / module).read_text(encoding="utf-8")
    strings = {n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not {s for s in strings if s.startswith("image_")}, module


# ------------------------------------------------------------------ raster photos (experimental detector)
# Same property for PNG/JPEG photos analysed by the feature-flagged detector. The detector is replaced by a
# stub whose outcome is chosen by the photo colour, so every detector outcome is exercised on every setting.
def _photo(rgb: tuple[int, int, int], fmt: str = "JPEG") -> tuple[str, bytes]:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (320, 240), rgb).save(buf, format=fmt)
    return (f"photo.{'jpg' if fmt == 'JPEG' else 'png'}", buf.getvalue())


RASTER = {
    "confident_damage": _photo((200, 0, 0)),
    "uncertain_damage": _photo((0, 200, 0)),
    "no_damage": _photo((0, 0, 200), "PNG"),
    "model_output_invalid": _photo((10, 10, 10)),
    "not_a_photo": ("photo.jpg", b"\xff\xd8\xff\xe0 truncated jpeg"),
}


class StubDetector:
    sha256 = "0" * 64

    def predict(self, img, *, conf, iou):
        from app.vision.yolo_onnx import Detection, ModelError

        r, g, b = img.getpixel((5, 5))
        if r > 150:
            return [Detection("broken_glass", 6, 0.91, (10.0, 10.0, 200.0, 150.0))], 1.0
        if g > 150:
            return [Detection("scratch", 5, 0.31, (10.0, 10.0, 60.0, 40.0))], 1.0
        if b > 150:
            return [], 1.0
        raise ModelError("non-finite output")


@pytest.fixture(scope="module")
def raster_pipe():
    from app.extractors.options import raster_options
    from app.vision import raster

    mp = pytest.MonkeyPatch()
    mp.setattr(raster, "load_detector", lambda opts: StubDetector())
    yield Pipeline(config=PipelineConfig(isolate_extractors=False, isolate_arbiter=False, extractor_options={
        "vision": {"raster": raster_options("relu_yolo26s_o2m")}, "document": {}}))
    mp.undo()


@pytest.mark.parametrize("policy,shape,date", SETTINGS,
                         ids=[f"{p[-3:]}-{s[0]}-{s[2] or 'none'}-{d[:4]}" for p, s, d in SETTINGS])
def test_raster_detector_can_only_leave_unchanged_or_push_to_review(raster_pipe, policy, shape, date):
    base = _outcome(raster_pipe, policy, shape, date, None)
    for name, image in RASTER.items():
        d = _outcome(raster_pipe, policy, shape, date, image)
        assert d["status"] != "invalid_input", name
        if name == "confident_damage":  # clear support never changes a decision: it supports, it does not decide
            assert _key(d) == _key(base), (name, _key(base), _key(d))
            continue
        if _key(d) == _key(base):
            continue
        assert d["decision"] == "undetermined", (name, _key(base), _key(d))
        assert d["route"] == "human_review", (name, _key(base), _key(d))  # never fraud review, never automatic
        assert d.get("eligible_amount_eur") is None, (name, _key(base), _key(d))
