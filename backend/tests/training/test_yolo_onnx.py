"""Shared YOLO ONNX adapter (training/yolo_onnx.py): decoder, NMS, letterbox and contract checks.

Synthetic tensors only, plus an OPTIONAL check against the two community models when they exist in the
gitignored var/external/models directory (skipped otherwise; they are never committed).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "training"))
pytest.importorskip("onnxruntime")
Image = pytest.importorskip("PIL.Image")

from app.vision import yolo_onnx as Y  # noqa: E402  (canonical; training/yolo_onnx.py re-exports it)

K = len(Y.VEHIDE_CLASSES)
RELU = ROOT / "var/external/models/relu/o2m_export/vehide_yolo26s_o2m.onnx"
RELU_SHA = "1ba9eb619bebd965847d37a1f1ec67c9a187c2b77d443d85652b62dad79d6df3"
TWIN = ROOT / "var/external/models/twinneurons/vehide-yolo.onnx"
TWIN_SHA = "592505d787bec83d4c2629b56b2435f5d67dd730fdfaae1dd92cbeb3fa1efe36"


def rows(*anchors):
    """anchors: (cx, cy, w, h, class_id, score) -> [1, 4+K, A]."""
    out = np.zeros((1, 4 + K, len(anchors)), dtype=np.float32)
    for i, (cx, cy, w, h, c, s) in enumerate(anchors):
        out[0, :4, i] = (cx, cy, w, h)
        out[0, 4 + c, i] = s
    return out


IDENTITY = Y.Letterbox(scale=1.0, pad_x=0.0, pad_y=0.0, width=640, height=640)


def test_decode_nms_per_class_and_threshold():
    out = rows((100, 100, 40, 40, 2, 0.9), (102, 101, 40, 40, 2, 0.8),  # same class, overlapping -> suppressed
               (101, 100, 40, 40, 5, 0.7),                              # other class, same place -> kept
               (400, 400, 20, 20, 0, 0.1))                              # below conf
    dets = Y.decode(Y.validate_output(out, K), IDENTITY, Y.VEHIDE_CLASSES, conf=0.25, iou=0.7)
    assert [(d.label, round(d.score, 2)) for d in dets] == [("dent", 0.9), ("scratch", 0.7)]
    assert dets[0].box_xyxy == (80.0, 80.0, 120.0, 120.0)


def test_letterbox_roundtrip_maps_back_to_original_pixels():
    img = Image.new("RGB", (1280, 720), "white")
    tensor, lb = Y.letterbox(img, 640)
    assert tensor.shape == (1, 3, 640, 640) and tensor.dtype == np.float32
    assert (lb.scale, lb.pad_x, lb.pad_y) == (0.5, 0.0, 140.0)
    assert abs(float(tensor[0, 0, 0, 0]) - 114 / 255) < 1e-6  # grey padding
    # a box covering the original (100..300, 50..150) in letterboxed coordinates:
    out = rows((100, 140 + 50, 100, 50, 1, 0.95))
    d = Y.decode(Y.validate_output(out, K), lb, Y.VEHIDE_CLASSES, conf=0.25, iou=0.7)[0]
    assert d.box_xyxy == (100.0, 50.0, 300.0, 150.0) and d.label == "missing_part"


@pytest.mark.parametrize("bad,why", [
    (np.zeros((1, 10, 50), np.float32), "shape"),
    (np.zeros((1, 1000, 6), np.float32), "shape"),        # an end-to-end head's output
    (np.full((1, 11, 5), np.nan, np.float32), "non-finite"),
    (np.full((1, 11, 5), 3.0, np.float32), "outside"),
    (np.zeros((1, 11, 5), np.int32), "non-float"),
])
def test_invalid_model_output_is_rejected_explicitly(bad, why):
    with pytest.raises(Y.ModelError, match=why):
        Y.validate_output(bad, K)


def test_boxes_are_clipped_and_degenerate_boxes_dropped():
    out = rows((-50, -50, 40, 40, 3, 0.9), (320, 320, 900, 900, 4, 0.8))
    dets = Y.decode(Y.validate_output(out, K), IDENTITY, Y.VEHIDE_CLASSES, conf=0.25, iou=0.7)
    assert [d.label for d in dets] == ["puncture"] and dets[0].box_xyxy == (0.0, 0.0, 640.0, 640.0)


def test_max_detections_cap():
    out = rows(*[(10 + 6 * i, 10, 4, 4, 5, 0.5) for i in range(150)])
    assert len(Y.decode(Y.validate_output(out, K), IDENTITY, Y.VEHIDE_CLASSES, conf=0.25, iou=0.7)) == 100


@pytest.mark.parametrize("path,sha,arch", [(RELU, RELU_SHA, "YOLO26s"), (TWIN, TWIN_SHA, "YOLO11n")])
def test_community_models_share_one_interface(path, sha, arch):
    if not path.exists():
        pytest.skip(f"{path.name} not present (gitignored external artifact)")
    m = Y.YoloOnnx(path, expected_sha256=sha, threads=2)
    assert m.size == 640 and m.classes == Y.VEHIDE_CLASSES
    assert "AGPL" in (m.describe()["license"] or "")
    dets, ms = m.predict(Image.new("RGB", (800, 600), (90, 90, 90)), conf=0.25)
    assert isinstance(dets, list) and ms > 0
    with pytest.raises(Y.ModelError, match="hash"):
        Y.YoloOnnx(path, expected_sha256="0" * 64)


def test_vietnamese_vehide_names_map_to_the_same_order():
    names = ("be_den", "mat_bo_phan", "mop_lom", "rach", "thung", "tray_son", "vo_kinh")
    assert tuple(Y._normalise(n) for n in names) == Y.VEHIDE_CLASSES
    assert tuple(Y._normalise(n) for n in ("broken lamp", "missing part", "dent", "tear", "puncture", "scratch",
                                           "broken glass")) == Y.VEHIDE_CLASSES


def test_comparison_harness_runs_end_to_end_on_synthetic_images(tmp_path):
    """The fair-comparison harness (training/compare_detectors.py) is ready; synthetic images only."""
    if not (RELU.exists() and TWIN.exists()):
        pytest.skip("community models not present (gitignored external artifacts)")
    import json

    import compare_detectors as C
    imgs, anns = [], []
    for i in range(3):
        Image.new("RGB", (320 + 40 * i, 240), (60 + 40 * i, 80, 90)).save(tmp_path / f"im{i}.jpg")
        imgs.append({"id": i + 1, "file_name": f"im{i}.jpg", "width": 320 + 40 * i, "height": 240})
        anns.append({"id": i + 1, "image_id": i + 1, "category_id": 3, "bbox": [20, 20, 60, 40], "area": 2400,
                     "iscrowd": 0})
    cats = [{"id": k + 1, "name": n} for k, n in enumerate(Y.VEHIDE_CLASSES)]
    (tmp_path / "_annotations.coco.json").write_text(json.dumps({"images": imgs, "annotations": anns,
                                                                 "categories": cats}))
    rep = C.run(tmp_path, [f"relu={RELU}@{RELU_SHA}", f"twin={TWIN}@{TWIN_SHA}"], threads=2, bootstrap=20,
                log=lambda *_: None)
    assert rep["protocol"]["images"] == 3 and set(rep["models"]) == {"relu", "twin"}
    for m in rep["models"].values():
        assert 0.0 <= m["map50"] <= 1.0 and m["latency_ms"]["n"] == 3
        assert m["map50_95"] is None or 0.0 <= m["map50_95"] <= m["map50"] + 1e-9
        assert set(m["ap50_95_per_class"]) == set(Y.VEHIDE_CLASSES) and "matrix" in m["confusion_at_0.25"]
    assert set(rep["paired_map50_difference"]) == {"relu-twin"}


def test_ap_per_class_at_stricter_iou_gives_coco_map50_95():
    """A box with IoU 0.6 counts at IoU 0.50/0.55/0.60 and not at 0.65..0.95: mAP50-95 = 3/10."""
    import compare_detectors as C
    names = ["dent"]
    gt = [[0.0, 0.0, 100.0, 100.0]]
    det = [[0.0, 0.0, 100.0, 60.0]]  # IoU = 0.6
    aps = []
    for t in [round(0.5 + 0.05 * k, 2) for k in range(10)]:
        e = C.det_metrics.Evaluator(names, iou=t)
        e.add(gt, [0], det, [0], [0.9])
        aps.append(C.ap_per_class(e)[0])
    assert aps[:3] == [1.0, 1.0, 1.0] and aps[3:] == [0.0] * 7
    assert sum(aps) / len(aps) == pytest.approx(0.3)


def test_paired_bootstrap_uses_identical_resamples():
    """Same images, same seed: replicate-wise differences of a model with itself are exactly zero."""
    import compare_detectors as C
    a, b = C.det_metrics.Evaluator(["dent"]), C.det_metrics.Evaluator(["dent"])
    for k in range(20):
        gt, det = [[0, 0, 50, 50]], [[0, 0, 50, 50]] if k % 3 else [[60, 60, 90, 90]]
        for e in (a, b):
            e.add(gt, [0], det, [0], [0.5 + k / 100])
    ra, rb = C.bootstrap_map(a, 50, seed=3), C.bootstrap_map(b, 50, seed=3)
    assert ra == rb and len(set(ra)) > 1


def test_eval_split_builder_keeps_original_bytes_and_prep_box_rules(tmp_path):
    """training/vehide_eval_split.py: official val only, hard-linked originals, clipped/degenerate boxes."""
    import json

    import vehide_eval_split as S
    root = tmp_path / "raw"
    (root / "validation").mkdir(parents=True)
    Image.new("RGB", (100, 80), (90, 90, 90)).save(root / "validation" / "a.jpg")
    (root / "validation" / "b.jpg").write_bytes(b"\xff\xd8\xff not a jpeg")
    via = {"a.jpg": {"name": "a.jpg", "regions": [
        {"all_x": [10, 120, 120], "all_y": [10, 10, 50], "class": "mop_lom"},     # clipped to width 100
        {"all_x": [5, 6, 6], "all_y": [5, 5, 40], "class": "tray_son"},          # 1 px wide: dropped
        {"all_x": [1, 9, 9], "all_y": [1, 1, 9], "class": "unknown_damage"}]},   # refused
           "b.jpg": {"name": "b.jpg", "regions": [{"all_x": [1, 50], "all_y": [1, 50], "class": "rach"}]}}
    (root / "0Val_via_annos.json").write_text(json.dumps(via))
    rep = S.build(root, tmp_path / "out")
    assert rep["images"] == 1 and rep["boxes"] == 1 and len(rep["unreadable_images"]) == 1
    assert rep["boxes_clipped"] == 1 and rep["boxes_degenerate_dropped"] == 1
    coco = json.loads((tmp_path / "out" / "_annotations.coco.json").read_text())
    assert coco["annotations"][0]["bbox"] == [10.0, 10.0, 90.0, 40.0]
    linked = tmp_path / "out" / coco["images"][0]["file_name"]
    assert linked.read_bytes() == (root / "validation" / "a.jpg").read_bytes()
    with pytest.raises(FileExistsError):
        S.build(root, tmp_path / "out")
