"""Raster (PNG/JPEG) damage-photo analysis with a pinned YOLO ONNX detector. EXPERIMENTAL, OFF by default.

What it produces: damage TYPES with boxes and scores (VehiDE classes). What it does NOT produce: the car
zone or view, the severity, a repair cost, or any statement about coverage or fraud. The decision
engine reads the result only through the risk rules (risk/rules.py: raster_findings), where it can
only leave an outcome unchanged (confident damage) or send it to human review (uncertain or no damage).

Every input is validated before inference (declared type = real format, size and pixel limits, full
decode, EXIF orientation applied), and every model output is validated by the shared adapter
(vision/yolo_onnx.py): wrong shape, NaN or out-of-range scores raise `ModelError`, never repaired.
"""

from __future__ import annotations

import io
import time
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

from .yolo_onnx import ModelError, YoloOnnx

METHOD = "yolo-onnx-v1"
FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG"}


class RasterRejected(Exception):
    """The photo cannot be analysed (not a valid PNG/JPEG within limits). Reported as low quality."""

    def __init__(self, flag: str):
        super().__init__(flag)
        self.flag = flag


@dataclass(frozen=True)
class RasterResult:
    value: dict[str, Any]   # the `image_damage_detection` evidence value (validated by the gateway)
    details: dict[str, Any]  # provenance extras (licence, source, latency)


def load_detector(opts: dict[str, Any]) -> YoloOnnx:
    """Read the pinned model file once, verify its SHA-256, build the session from the verified bytes."""
    limits = opts["limits"]
    path = Path(opts["path"])
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 200 * 1024 * 1024:
            raise ModelError("model file missing, not a regular file, or too large")
        data = path.read_bytes()
    except OSError as exc:
        raise ModelError(f"model file unreadable: {type(exc).__name__}") from exc
    return YoloOnnx(model_bytes=data, expected_sha256=opts["sha256"], classes=tuple(opts["classes"]),
                    threads=int(limits["threads"]))


def decode_photo(content: bytes, media_type: str, limits: dict[str, Any]) -> Image.Image:
    if media_type not in FORMATS:
        raise RasterRejected("unsupported_media_type")
    if len(content) > int(limits["max_bytes"]):
        raise RasterRejected("file_too_large")
    max_pixels = int(limits["max_pixels"])
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            Image.MAX_IMAGE_PIXELS = max_pixels
            img = Image.open(io.BytesIO(content))
            if img.format != FORMATS[media_type]:
                raise RasterRejected("format_does_not_match_declared_type")
            w, h = img.size
            if w * h > max_pixels:
                raise RasterRejected("too_many_pixels")
            if min(w, h) < int(limits["min_side_px"]):
                raise RasterRejected("image_too_small")
            img.load()  # full decode: truncated or corrupt data raises here
            img = ImageOps.exif_transpose(img).convert("RGB")
    except RasterRejected:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise RasterRejected("too_many_pixels") from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, EOFError):
        raise RasterRejected("undecodable_image") from None
    return img


def analyse(detector: YoloOnnx, img: Image.Image, opts: dict[str, Any]) -> RasterResult:
    th = opts["thresholds"]
    t0 = time.perf_counter()
    dets, _ = detector.predict(img, conf=float(th["detect"]), iou=float(th["nms_iou"]))
    ms = round((time.perf_counter() - t0) * 1000, 1)
    dets = dets[: int(th["max_detections"])]
    max_score = max((d.score for d in dets), default=0.0)
    reported = [{"label": d.label, "score": round(d.score, 4), "box": [round(v, 1) for v in d.box_xyxy]}
                for d in dets[: int(th["max_reported"])]]
    value = {
        "method": METHOD,
        "model_id": opts["model_id"],
        "model_sha256": detector.sha256,
        "damage_detected": bool(dets),
        "confident": max_score >= float(th["confident"]),
        "categories": sorted({d.label for d in dets}),
        "max_score": round(max_score, 4),
        "detections": reported,
        "image_size": [img.width, img.height],
        "thresholds": {"detect": float(th["detect"]), "confident": float(th["confident"])},
    }
    details = {"model_license": opts["license"], "model_source": opts["source"], "inference_ms": ms,
               "detections_total": len(dets), "experimental": True,
               "note": "Damage types only (no car zone, view or severity). Supporting evidence only."}
    return RasterResult(value, details)


def statement(value: dict[str, Any]) -> str:
    if not value["damage_detected"]:
        return ("The experimental photo detector found no damage above its threshold. This is insufficient "
                "visual evidence, not proof of anything.")
    top = ", ".join(f"{d['label'].replace('_', ' ')} ({d['score']:.2f})" for d in value["detections"][:3])
    level = "clear" if value["confident"] else "uncertain"
    return f"The experimental photo detector reports {level} damage: {top}. Supporting evidence only."[:240]
