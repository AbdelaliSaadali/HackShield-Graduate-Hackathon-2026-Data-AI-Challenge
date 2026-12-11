"""One ONNX Runtime adapter for YOLO-family damage detectors (EXPERIMENTAL).

Why: two teams published VehiDE detectors with the SAME interface (input `images` [1,3,640,640] float
RGB 0..1, output `output0` [1, 4+K, A] = cx,cy,w,h in input pixels + K class scores, no NMS):
  * team reLU (MEDBOUAYOUNE @84ab55c): YOLO26s, exported by us in Colab from their .pt with the
    one-to-many head (end2end=False) -- see var/external/models/relu/PROVENANCE.json;
  * team TwinNeurons (lamii21 @1a6827d): YOLO11n `models/vehide-yolo.onnx`.
Both use class order broken_lamp, missing_part, dent, tear, puncture, scratch, broken_glass, which is
also our COCO category order 1..7 (training/vehide_prep.py). One adapter lets the comparison harness
apply IDENTICAL preprocessing, decoding, thresholds and NMS to both.

This module is written for this project (standard letterbox + per-class greedy NMS); it does not copy
either team's code and does not depend on Ultralytics (AGPL-3.0). The MODEL FILES remain AGPL-3.0
(Ultralytics) and VehiDE-derived: they are never committed (see docs/vision-raster-detector.md).

Shared by the benchmark harness (training/compare_detectors.py, via the training/yolo_onnx.py re-export)
and the feature-flagged raster path of the vision extractor, so both run exactly the same code.

Invalid model output is rejected explicitly (`ModelError`), never repaired.
"""

from __future__ import annotations

import ast
import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

VEHIDE_CLASSES = ("broken_lamp", "missing_part", "dent", "tear", "puncture", "scratch", "broken_glass")
# VehiDE's original (Vietnamese) label names, as found in TwinNeurons' ONNX metadata, mapped to ours.
# Verified 2026-12-10: same order as reLU's English names (be_den = broken lamp ... vo_kinh = broken glass).
CLASS_ALIASES = {"be_den": "broken_lamp", "mat_bo_phan": "missing_part", "mop_lom": "dent", "rach": "tear",
                 "thung": "puncture", "tray_son": "scratch", "vo_kinh": "broken_glass"}
PAD_VALUE = 114
MAX_DETECTIONS = 100
MAX_CANDIDATES = 30_000
MAX_MODEL_BYTES = 200 * 1024 * 1024


class ModelError(Exception):
    """The model file, its metadata or one of its outputs violates the expected contract."""


@dataclass(frozen=True)
class Detection:
    label: str
    class_id: int  # 0-based model index; COCO category id = class_id + 1
    score: float
    box_xyxy: tuple[float, float, float, float]  # original-image pixels


@dataclass(frozen=True)
class Letterbox:
    scale: float
    pad_x: float
    pad_y: float
    width: int
    height: int


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def letterbox(img: Image.Image, size: int = 640) -> tuple[np.ndarray, Letterbox]:
    """Aspect-preserving resize + centred grey padding -> float32 [1,3,size,size] RGB in 0..1."""
    img = img.convert("RGB")
    w, h = img.size
    if w < 1 or h < 1:
        raise ModelError("empty image")
    scale = min(size / w, size / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    canvas = Image.new("RGB", (size, size), (PAD_VALUE,) * 3)
    px, py = (size - nw) // 2, (size - nh) // 2
    canvas.paste(img.resize((nw, nh), Image.Resampling.BILINEAR), (px, py))
    arr = np.asarray(canvas, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
    return np.ascontiguousarray(arr), Letterbox(scale, float(px), float(py), w, h)


def validate_output(out: np.ndarray, num_classes: int) -> np.ndarray:
    """[1, 4+K, A] float, finite, scores in [0,1] -> [A, 4+K]."""
    if not isinstance(out, np.ndarray) or out.ndim != 3 or out.shape[0] != 1 or out.shape[1] != 4 + num_classes:
        raise ModelError(f"unexpected output shape {getattr(out, 'shape', None)}; want [1,{4 + num_classes},A]")
    if out.shape[2] < 1 or out.shape[2] > 200_000:
        raise ModelError(f"implausible anchor count {out.shape[2]}")
    if not np.issubdtype(out.dtype, np.floating) or not np.isfinite(out).all():
        raise ModelError("non-finite or non-float output")
    scores = out[0, 4:]
    if scores.min() < -1e-4 or scores.max() > 1 + 1e-4:
        raise ModelError("class scores outside [0,1] (expected sigmoid outputs)")
    return out[0].T


def _iou(box: np.ndarray, boxes: np.ndarray) -> np.ndarray:
    x0 = np.maximum(box[0], boxes[:, 0])
    y0 = np.maximum(box[1], boxes[:, 1])
    x1 = np.minimum(box[2], boxes[:, 2])
    y1 = np.minimum(box[3], boxes[:, 3])
    inter = np.clip(x1 - x0, 0, None) * np.clip(y1 - y0, 0, None)
    area = lambda b: np.clip(b[..., 2] - b[..., 0], 0, None) * np.clip(b[..., 3] - b[..., 1], 0, None)  # noqa: E731
    union = area(box) + area(boxes) - inter
    return np.where(union > 0, inter / np.maximum(union, 1e-9), 0.0)


def nms(boxes: np.ndarray, scores: np.ndarray, classes: np.ndarray, iou: float) -> list[int]:
    """Per-class greedy NMS; returns kept indices sorted by descending score."""
    order = np.argsort(-scores, kind="stable")
    keep: list[int] = []
    suppressed = np.zeros(len(scores), dtype=bool)
    for idx in order:
        if suppressed[idx]:
            continue
        keep.append(int(idx))
        same = (classes == classes[idx]) & ~suppressed
        same[idx] = False
        cand = np.nonzero(same)[0]
        if cand.size:
            suppressed[cand[_iou(boxes[idx], boxes[cand]) > iou]] = True
    return keep


def decode(rows: np.ndarray, lb: Letterbox, names: tuple[str, ...], *, conf: float, iou: float,
           max_det: int = MAX_DETECTIONS) -> list[Detection]:
    """Best class per anchor, confidence floor, xywh->xyxy, per-class NMS, undo letterbox, clip."""
    scores_all = rows[:, 4:]
    cls = scores_all.argmax(axis=1)
    score = scores_all[np.arange(len(rows)), cls]
    sel = np.nonzero(score >= conf)[0]
    if sel.size > MAX_CANDIDATES:
        sel = sel[np.argsort(-score[sel], kind="stable")[:MAX_CANDIDATES]]
    if sel.size == 0:
        return []
    cx, cy, w, h = rows[sel, 0], rows[sel, 1], rows[sel, 2], rows[sel, 3]
    boxes = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)
    keep = nms(boxes, score[sel], cls[sel], iou)[:max_det]
    out = []
    for k in keep:
        b = boxes[k].copy()
        b[[0, 2]] = np.clip((b[[0, 2]] - lb.pad_x) / lb.scale, 0, lb.width)
        b[[1, 3]] = np.clip((b[[1, 3]] - lb.pad_y) / lb.scale, 0, lb.height)
        if b[2] - b[0] <= 0 or b[3] - b[1] <= 0:
            continue
        c = int(cls[sel][k])
        out.append(Detection(names[c], c, float(score[sel][k]), tuple(float(v) for v in b)))
    return out


def _normalise(name: str) -> str:
    key = name.strip().lower().replace(" ", "_")
    return CLASS_ALIASES.get(key, key)


class YoloOnnx:
    """A pinned YOLO ONNX detector. Refuses files whose hash, interface or class list differ from the
    expectation; refuses end-to-end (one-to-one) heads, which neither team evaluated."""

    def __init__(self, path: str | Path | None = None, *, model_bytes: bytes | None = None,
                 expected_sha256: str | None = None, classes: tuple[str, ...] = VEHIDE_CLASSES,
                 threads: int | None = None, max_model_bytes: int = MAX_MODEL_BYTES):
        """Load from `path` or from `model_bytes`. The file is read ONCE into memory, hashed, and the
        session is built from those same bytes, so the verified bytes are the executed bytes."""
        import onnxruntime as ort

        if (path is None) == (model_bytes is None):
            raise ValueError("give exactly one of path or model_bytes")
        if model_bytes is None:
            p = Path(path)
            if not p.is_file() or p.stat().st_size > max_model_bytes:
                raise ModelError("model file missing, not a regular file, or too large")
            model_bytes = p.read_bytes()
        if len(model_bytes) > max_model_bytes:
            raise ModelError("model too large")
        self.sha256 = hashlib.sha256(model_bytes).hexdigest()
        if expected_sha256 is not None and self.sha256 != expected_sha256:
            raise ModelError(f"model hash {self.sha256} differs from the pinned {expected_sha256}")
        so = ort.SessionOptions()
        if threads:
            so.intra_op_num_threads = threads
            so.inter_op_num_threads = 1
        try:
            self.session = ort.InferenceSession(model_bytes, so, providers=["CPUExecutionProvider"])
        except Exception as exc:  # noqa: BLE001 - an unloadable model is a contract violation
            raise ModelError(f"model could not be loaded: {type(exc).__name__}") from exc
        inp, outs = self.session.get_inputs(), self.session.get_outputs()
        if len(inp) != 1 or len(outs) != 1:
            raise ModelError("expected exactly one input and one output")
        shape = inp[0].shape
        if len(shape) != 4 or shape[1] != 3 or shape[2] != shape[3] or not isinstance(shape[2], int):
            raise ModelError(f"unsupported input shape {shape}")
        self.input_name, self.size = inp[0].name, int(shape[2])
        meta = self.session.get_modelmeta().custom_metadata_map
        self.metadata = dict(meta)
        if str(meta.get("end2end", "False")).lower() == "true":
            raise ModelError("end-to-end (one-to-one) head: export with end2end=False")
        if "names" in meta:
            names = ast.literal_eval(meta["names"])  # a literal dict; never eval
            got = tuple(_normalise(names[i]) for i in sorted(names))
            if got != tuple(classes):
                raise ModelError(f"class list {got} differs from {classes}")
        self.classes = tuple(classes)

    def raw(self, tensor: np.ndarray) -> np.ndarray:
        outs = self.session.run(None, {self.input_name: tensor})
        if len(outs) != 1:
            raise ModelError("expected exactly one output tensor")
        return outs[0]

    def predict(self, img: Image.Image, *, conf: float = 0.25, iou: float = 0.7) -> tuple[list[Detection], float]:
        """Detections in original pixels, and forward latency in ms."""
        tensor, lb = letterbox(img, self.size)
        t0 = time.perf_counter()
        out = self.raw(tensor)
        ms = (time.perf_counter() - t0) * 1000
        return decode(validate_output(out, len(self.classes)), lb, self.classes, conf=conf, iou=iou), ms

    def describe(self) -> dict[str, Any]:
        return {"sha256": self.sha256, "input": [self.input_name, self.size], "classes": list(self.classes),
                "license": self.metadata.get("license"), "version": self.metadata.get("version"),
                "description": self.metadata.get("description")}
