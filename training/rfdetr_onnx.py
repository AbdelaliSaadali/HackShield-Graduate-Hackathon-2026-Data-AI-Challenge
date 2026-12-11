# Idea of a torch-free ONNX detector (numpy pre/post-processing on CPU) from
#   lamii21/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge @ cd35682 : src/vericlaim/vision/onnx_yolo.py,
#   used with the author's permission. Rewritten for RF-DETR (no letterbox, no NMS: DETR outputs a fixed set
#   of queries), following the decoding contract in rf-detr docs/exports/onnx.md (rfdetr 1.13).
# Upgrades: outputs matched by NAME (the num_classes == 3 shape trap), background slot explicit,
#   global top-k over (query, class) pairs like RF-DETR's PostProcess, exact torch bilinear
#   (align_corners=False, no antialias) in numpy, model sha256 verified before loading, CPU provider
#   pinned (no silent CoreML/GPU numerics), per-stage timings.
"""RF-DETR ONNX inference with ONNX Runtime + numpy + Pillow (no torch). Used in Colab and on the Mac."""

from __future__ import annotations

import hashlib
import io
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 60_000_000
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


class ModelError(Exception):
    """The model file is not the expected one, or its signature is not an RF-DETR detector."""


@dataclass(frozen=True)
class Detection:
    class_id: int
    score: float
    x0: float
    y0: float
    x1: float
    y1: float

    def as_list(self) -> list[float]:
        return [self.class_id, round(self.score, 6), round(self.x0, 2), round(self.y0, 2), round(self.x1, 2),
                round(self.y1, 2)]


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_image(src: str | Path | bytes) -> Image.Image:
    """Decode a photo safely: size guard, full decode, EXIF orientation applied, RGB."""
    img = Image.open(io.BytesIO(src) if isinstance(src, bytes) else src)
    img.load()
    img = ImageOps.exif_transpose(img)
    return img.convert("RGB")


def _axis_weights(n_in: int, n_out: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """torch.nn.functional.interpolate(mode='bilinear', align_corners=False, antialias=False), one axis."""
    scale = n_in / n_out
    src = np.maximum((np.arange(n_out, dtype=np.float64) + 0.5) * scale - 0.5, 0.0)
    i0 = np.minimum(np.floor(src).astype(np.int64), n_in - 1)
    i1 = np.minimum(i0 + 1, n_in - 1)
    w1 = (src - i0).astype(np.float32)
    return i0, i1, w1


def resize_bilinear(a: np.ndarray, out_h: int, out_w: int) -> np.ndarray:
    """a: H x W x C float32."""
    h0, h1, wh = _axis_weights(a.shape[0], out_h)
    a = a[h0] * (1 - wh)[:, None, None] + a[h1] * wh[:, None, None]
    w0, w1, ww = _axis_weights(a.shape[1], out_w)
    return a[:, w0] * (1 - ww)[None, :, None] + a[:, w1] * ww[None, :, None]


def preprocess(img: Image.Image, height: int, width: int) -> np.ndarray:
    """to_tensor -> resize (bilinear, no antialias) -> ImageNet normalize -> 1x3xHxW float32."""
    a = np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
    a = resize_bilinear(a, height, width)
    a = (a - MEAN) / STD
    return np.ascontiguousarray(a.transpose(2, 0, 1)[None], dtype=np.float32)


def decode(boxes_cxcywh: np.ndarray, logits: np.ndarray, width: int, height: int, *, background_slot: int | None = -1,
           num_select: int = 300, min_score: float = 0.0) -> list[Detection]:
    """boxes: (Q, 4) normalised cxcywh; logits: (Q, K) raw. Per-class sigmoid, global top-k over (q, k)."""
    boxes_cxcywh = np.asarray(boxes_cxcywh, dtype=np.float64)
    logits = np.asarray(logits, dtype=np.float64)
    slots = np.arange(logits.shape[-1])
    if background_slot is not None:
        bg = background_slot % logits.shape[-1]
        keep = slots != bg
        logits, slots = logits[:, keep], slots[keep]
    prob = 1.0 / (1.0 + np.exp(-np.clip(logits, -88, 88)))
    flat = prob.reshape(-1)
    k = min(num_select, flat.size)
    top = np.argpartition(-flat, k - 1)[:k]
    top = top[np.lexsort((top, -flat[top]))]  # by score desc, ties by index (deterministic)
    q, c = np.divmod(top, prob.shape[1])
    cx, cy, w, h = boxes_cxcywh[q].T
    x0 = np.clip((cx - w / 2) * width, 0, width)
    y0 = np.clip((cy - h / 2) * height, 0, height)
    x1 = np.clip((cx + w / 2) * width, 0, width)
    y1 = np.clip((cy + h / 2) * height, 0, height)
    return [Detection(int(slots[ci]), float(flat[t]), float(a), float(b), float(cc), float(d))
            for t, ci, a, b, cc, d in zip(top, c, x0, y0, x1, y1, strict=True) if flat[t] >= min_score]


class RFDETROnnx:
    def __init__(self, model_path: str | Path, *, expected_sha256: str | None = None, threads: int | None = None,
                 background_slot: int | None = -1, num_select: int = 300):
        import onnxruntime as ort

        self.path = Path(model_path)
        self.sha256 = sha256_file(self.path)
        if expected_sha256 and self.sha256 != expected_sha256:
            raise ModelError("model sha256 does not match the expected value")
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        if threads:
            opts.intra_op_num_threads = threads
        self.session = ort.InferenceSession(str(self.path), sess_options=opts, providers=["CPUExecutionProvider"])
        inputs = self.session.get_inputs()
        if len(inputs) != 1 or len(inputs[0].shape) != 4 or inputs[0].type != "tensor(float)":
            raise ModelError(f"expected one float NCHW input, got {[(i.name, i.shape, i.type) for i in inputs]}")
        self.input_name = inputs[0].name
        _, ch, self.height, self.width = inputs[0].shape
        if ch != 3 or not isinstance(self.height, int) or not isinstance(self.width, int):
            raise ModelError(f"expected a fixed 3xHxW input, got {inputs[0].shape}")
        names = [o.name for o in self.session.get_outputs()]
        self.boxes_name = next((n for n in names if n == "dets"), None) or next((n for n in names if "dets" in n), None)
        self.logits_name = next((n for n in names if n == "labels"), None) or \
            next((n for n in names if "labels" in n), None)
        if not self.boxes_name or not self.logits_name:
            raise ModelError(f"outputs 'dets'/'labels' not found: {names}")
        self.background_slot, self.num_select = background_slot, num_select
        self.metadata = dict(self.session.get_modelmeta().custom_metadata_map)

    def raw(self, img: Image.Image) -> tuple[np.ndarray, np.ndarray, dict[str, float]]:
        t0 = time.perf_counter()
        x = preprocess(img, self.height, self.width)
        t1 = time.perf_counter()
        out = dict(zip([o.name for o in self.session.get_outputs()],
                       self.session.run(None, {self.input_name: x}), strict=True))
        t2 = time.perf_counter()
        return out[self.boxes_name][0], out[self.logits_name][0], {"pre_ms": (t1 - t0) * 1e3,
                                                                   "forward_ms": (t2 - t1) * 1e3}

    def predict(self, img: Image.Image, min_score: float = 0.0) -> tuple[list[Detection], dict[str, float]]:
        boxes, logits, t = self.raw(img)
        t3 = time.perf_counter()
        dets = decode(boxes, logits, img.width, img.height, background_slot=self.background_slot,
                      num_select=self.num_select, min_score=min_score)
        t["post_ms"] = (time.perf_counter() - t3) * 1e3
        t["total_ms"] = t["pre_ms"] + t["forward_ms"] + t["post_ms"]
        return dets, t

    def describe(self) -> dict[str, Any]:
        import onnxruntime as ort

        return {"sha256": self.sha256, "bytes": self.path.stat().st_size, "input": [1, 3, self.height, self.width],
                "outputs": {"boxes": self.boxes_name, "logits": self.logits_name},
                "logit_slots": int(self.session.get_outputs()[[o.name for o in self.session.get_outputs()]
                                                              .index(self.logits_name)].shape[-1]),
                "onnxruntime": ort.__version__, "providers": self.session.get_providers()}
