"""Torch-free RF-DETR ONNX pre/post-processing (exactness matters: Colab metrics and Mac inference share it)."""

from __future__ import annotations

import io

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

import rfdetr_onnx as ro  # noqa: E402


def test_bilinear_matches_torch_known_values():
    a = np.array([[0, 1], [2, 3]], np.float32)[:, :, None]
    # torch.nn.functional.interpolate(t, size=(4, 4), mode="bilinear", align_corners=False)
    expected = [[0.0, 0.25, 0.75, 1.0], [0.5, 0.75, 1.25, 1.5], [1.5, 1.75, 2.25, 2.5], [2.0, 2.25, 2.75, 3.0]]
    assert ro.resize_bilinear(a, 4, 4)[:, :, 0].tolist() == expected
    b = np.arange(16, dtype=np.float32).reshape(4, 4, 1)
    assert ro.resize_bilinear(b, 2, 2)[:, :, 0].tolist() == [[2.5, 4.5], [10.5, 12.5]]  # no antialias
    c = np.random.default_rng(0).random((7, 5, 3)).astype(np.float32)
    assert np.allclose(ro.resize_bilinear(c, 7, 5), c)


def test_preprocess_layout_and_normalisation():
    x = ro.preprocess(Image.new("RGB", (30, 20), (255, 0, 255)), 8, 16)
    assert x.shape == (1, 3, 8, 16) and x.dtype == np.float32
    assert np.allclose(x[0, :, 3, 5], (np.array([1, 0, 1]) - ro.MEAN) / ro.STD, atol=1e-6)


def logit(p):
    return float(np.log(p / (1 - p)))


def test_decode_drops_background_and_ranks_globally():
    boxes = np.array([[0.5, 0.5, 0.2, 0.2], [0.1, 0.1, 0.4, 0.4]])
    logits = np.full((2, 4), -10.0)  # 3 classes + background: logits width == box width (the shape trap)
    logits[0, 3] = 10  # background slot: must never be returned
    logits[0, 1] = logit(0.8)
    logits[1, 0] = logit(0.9)
    logits[1, 2] = logit(0.6)  # second class on the same query is kept (multi-label top-k)
    d = ro.decode(boxes, logits, 100, 50, num_select=3)
    assert [(x.class_id, round(x.score, 3)) for x in d] == [(0, 0.9), (1, 0.8), (2, 0.6)]
    top = d[0]
    assert (top.x0, top.y0, top.x1, top.y1) == (0.0, 0.0, pytest.approx(30.0), pytest.approx(15.0))  # clipped
    assert all(x.class_id != 3 for x in ro.decode(boxes, logits, 100, 50))
    assert len(ro.decode(boxes, logits, 100, 50, min_score=0.7)) == 2
    assert any(x.class_id == 3 for x in ro.decode(boxes, logits, 100, 50, background_slot=None))


def test_load_image_applies_exif_orientation_and_rejects_truncated():
    buf = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 on display
    Image.new("RGB", (40, 20), "red").save(buf, "JPEG", exif=exif)
    assert ro.load_image(buf.getvalue()).size == (20, 40)
    with pytest.raises(OSError):
        ro.load_image(buf.getvalue()[:200])


def test_sha_mismatch_refused_before_loading(tmp_path):
    pytest.importorskip("onnxruntime")
    f = tmp_path / "model.onnx"
    f.write_bytes(b"not a model")
    with pytest.raises(ro.ModelError):
        ro.RFDETROnnx(f, expected_sha256="0" * 64)
