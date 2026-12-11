# SVG sanitizer (allowlists, local-reference check, canvas bounds, element cap) adapted from
#   0xseljarida/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge @ 6e98376 :
#   src/vericlaim/evidence/image_agent.py, used with the author's permission.
# Upgrade: no rasterizer/OpenCV/numpy. Damage is measured directly from the sanitized vector
#   geometry (exact coordinates, transforms resolved, every path command handled), which keeps the
#   extractor dependency-free and deterministic; raster photos are reported as unsupported.
"""Damage-photo extractor for the supported SVG fixtures (architecture section 6.5, P0 adapter).

Honesty rules:
- `<title>`, `<desc>`, `<text>`, `aria-*`, comments and metadata are REMOVED and never read: the
  synthetic drawings describe their damage in words, and reading that would be cheating.
- Only drawing geometry and colours are measured: the damage marking is a saturated-red shape.
- "No visible damage" is reported as an observation, never as a contradiction or fraud signal
  (ADR-0002 amendment): a drawing or photo can miss damage.
- Raster photos (PNG/JPEG): recorded as `unsupported` unless the EXPERIMENTAL detector is enabled
  (VERICLAIM_RASTER_DETECTOR, see vision/raster.py and docs/vision-raster-detector.md). It reports damage
  types only, as supporting evidence; the SVG analysis below is unchanged.
"""

from __future__ import annotations

import colorsys
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring as safe_fromstring

from ..domain.errors import ErrorCode
from ..domain.proposals import EvidenceProposal, ExtractedClaim
from .base import ExtractionContext, failure, make_proposal

EXTRACTOR_ID, VERSION = "vision-svg-geometry", "1.0.0"
MAX_ELEMENTS, MAX_CANVAS = 2000, 8192
ALLOWED_TAGS = {"svg", "g", "defs", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
                "linearGradient", "radialGradient", "stop", "clipPath"}
TEXT_TAGS = {"title", "desc", "text", "tspan", "textPath", "metadata"}
ALLOWED_ATTRS = {"xmlns", "width", "height", "viewBox", "preserveAspectRatio", "id", "x", "y", "x1", "y1", "x2",
                 "y2", "cx", "cy", "r", "rx", "ry", "d", "points", "transform", "fill", "fill-opacity", "fill-rule",
                 "stroke", "stroke-width", "stroke-opacity", "stroke-dasharray", "stroke-linecap", "stroke-linejoin",
                 "opacity", "offset", "stop-color", "stop-opacity", "gradientUnits", "gradientTransform", "clip-path",
                 "clipPathUnits"}
SHAPES = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}
NAMED = {"red": "#ff0000", "darkred": "#8b0000", "crimson": "#dc143c", "firebrick": "#b22222",
         "indianred": "#cd5c5c", "tomato": "#ff6347", "orangered": "#ff4500", "black": "#000000",
         "white": "#ffffff", "none": None, "transparent": None}


class ImageRejected(Exception):
    def __init__(self, code: ErrorCode, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _safe_value(value: str) -> bool:
    for ref in re.findall(r"url\(\s*([^)]*)\)", value):
        if not ref.strip().strip("'\"").startswith("#"):
            return False
    return "javascript:" not in value.lower()


@dataclass
class Sanitized:
    root: ET.Element
    width: float
    height: float
    removed_elements: int = 0
    removed_attributes: int = 0
    text_ignored: int = 0


def _canvas(root: ET.Element) -> tuple[float, float, float, float]:
    vb = root.get("viewBox")
    try:
        if vb:
            x, y, w, h = (float(v) for v in re.split(r"[\s,]+", vb.strip()))
        else:
            x = y = 0.0
            w = float(re.sub(r"px$", "", root.get("width", "")))
            h = float(re.sub(r"px$", "", root.get("height", "")))
    except ValueError as exc:
        raise ImageRejected(ErrorCode.LOW_QUALITY, "SVG has no usable canvas size") from exc
    if not (0 < w <= MAX_CANVAS and 0 < h <= MAX_CANVAS):
        raise ImageRejected(ErrorCode.LOW_QUALITY, "SVG canvas out of bounds")
    return x, y, w, h


def sanitize_svg(data: bytes) -> tuple[Sanitized, tuple[float, float, float, float]]:
    try:
        root = safe_fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException as exc:
        raise ImageRejected(ErrorCode.INVALID_INPUT, f"forbidden XML construct: {type(exc).__name__}") from exc
    except ET.ParseError as exc:
        raise ImageRejected(ErrorCode.LOW_QUALITY, "malformed SVG") from exc
    if _local(root.tag) != "svg":
        raise ImageRejected(ErrorCode.INVALID_INPUT, "root element is not <svg>")
    if sum(1 for _ in root.iter()) > MAX_ELEMENTS:
        raise ImageRejected(ErrorCode.LOW_QUALITY, "SVG has too many elements")
    canvas = _canvas(root)
    s = Sanitized(root, canvas[2], canvas[3])

    def clean(node: ET.Element) -> None:
        for child in list(node):
            name = _local(child.tag)
            if name not in ALLOWED_TAGS:
                n = sum(1 for _ in child.iter())
                s.removed_elements += n
                if name in TEXT_TAGS:
                    s.text_ignored += n
                node.remove(child)
                continue
            clean(child)
        node.text = None
        for child in node:
            child.tail = None
        for attr in list(node.attrib):
            if _local(attr) not in ALLOWED_ATTRS or not _safe_value(node.attrib[attr]):
                del node.attrib[attr]
                s.removed_attributes += 1

    clean(root)
    return s, canvas


# ----------------------------------------------------------------------------- geometry
Affine = tuple[float, float, float, float, float, float]  # a b c d e f
IDENTITY: Affine = (1, 0, 0, 1, 0, 0)
_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _mul(m: Affine, n: Affine) -> Affine:
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (a * a2 + c * b2, b * a2 + d * b2, a * c2 + c * d2, b * c2 + d * d2, a * e2 + c * f2 + e,
            b * e2 + d * f2 + f)


def parse_transform(value: str | None) -> Affine:
    m = IDENTITY
    for name, args in re.findall(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)", value or ""):
        v = [float(x) for x in _NUM.findall(args)]
        if name == "matrix" and len(v) == 6:
            t = tuple(v)
        elif name == "translate":
            t = (1, 0, 0, 1, v[0] if v else 0, v[1] if len(v) > 1 else 0)
        elif name == "scale":
            sx = v[0] if v else 1
            t = (sx, 0, 0, v[1] if len(v) > 1 else sx, 0, 0)
        elif name == "rotate":
            r = math.radians(v[0] if v else 0)
            t = (math.cos(r), math.sin(r), -math.sin(r), math.cos(r), 0, 0)
            if len(v) == 3:
                t = _mul(_mul((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        elif name == "skewX":
            t = (1, 0, math.tan(math.radians(v[0] if v else 0)), 1, 0, 0)
        else:
            t = (1, math.tan(math.radians(v[0] if v else 0)), 0, 1, 0, 0)
        m = _mul(m, t)  # type: ignore[arg-type]
    return m


def _path_points(d: str) -> list[tuple[float, float]]:
    """Every on-curve and control point of a path (a superset of its extent; arcs add their radii box)."""
    tokens = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|" + _NUM.pattern, d)
    pts: list[tuple[float, float]] = []
    x = y = sx = sy = 0.0
    cmd, i = "", 0
    arity = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
            if cmd in "Zz":
                x, y = sx, sy
                pts.append((x, y))
                continue
        if not cmd:
            break
        n = arity[cmd.upper()]
        if i + n > len(tokens) or any(t.isalpha() for t in tokens[i:i + n]):
            break
        v = [float(t) for t in tokens[i:i + n]]
        i += n
        rel = cmd.islower()
        up = cmd.upper()
        if up == "H":
            x = x + v[0] if rel else v[0]
        elif up == "V":
            y = y + v[0] if rel else v[0]
        elif up == "A":
            ex, ey = (x + v[5], y + v[6]) if rel else (v[5], v[6])
            pts += [(min(x, ex) - v[0], min(y, ey) - v[1]), (max(x, ex) + v[0], max(y, ey) + v[1])]
            x, y = ex, ey
        else:
            for k in range(0, n, 2):
                px, py = (x + v[k], y + v[k + 1]) if rel else (v[k], v[k + 1])
                pts.append((px, py))
            x, y = pts[-1]
        pts.append((x, y))
        if up == "M":
            sx, sy = x, y
            cmd = "l" if rel else "L"  # implicit lineto after the first moveto pair
    return pts


def _num(el: ET.Element, name: str, default: float = 0.0) -> float:
    m = _NUM.match(el.get(name, "") or "")
    return float(m.group(0)) if m else default


def _shape_points(el: ET.Element) -> list[tuple[float, float]]:
    tag = _local(el.tag)
    if tag == "rect":
        x, y, w, h = _num(el, "x"), _num(el, "y"), _num(el, "width"), _num(el, "height")
        return [(x, y), (x + w, y), (x, y + h), (x + w, y + h)] if w > 0 and h > 0 else []
    if tag in ("circle", "ellipse"):
        cx, cy = _num(el, "cx"), _num(el, "cy")
        rx = _num(el, "r") if tag == "circle" else _num(el, "rx")
        ry = _num(el, "r") if tag == "circle" else _num(el, "ry")
        return [(cx - rx, cy - ry), (cx + rx, cy - ry), (cx - rx, cy + ry), (cx + rx, cy + ry)] if rx > 0 and ry > 0 else []
    if tag == "line":
        return [(_num(el, "x1"), _num(el, "y1")), (_num(el, "x2"), _num(el, "y2"))]
    if tag in ("polyline", "polygon"):
        v = [float(t) for t in _NUM.findall(el.get("points", ""))]
        return list(zip(v[::2], v[1::2], strict=False))
    if tag == "path":
        return _path_points(el.get("d", ""))
    return []


def _rgb(value: str | None) -> tuple[float, float, float] | None:
    if value is None:
        return None
    v = value.strip().lower()
    v = NAMED.get(v, v) if v in NAMED else v
    if v is None:
        return None
    if m := re.fullmatch(r"#([0-9a-f]{3})", v):
        return tuple(int(ch * 2, 16) / 255 for ch in m.group(1))  # type: ignore[return-value]
    if m := re.fullmatch(r"#([0-9a-f]{6})", v):
        h = m.group(1)
        return tuple(int(h[k:k + 2], 16) / 255 for k in (0, 2, 4))  # type: ignore[return-value]
    if m := re.fullmatch(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", v):
        return tuple(min(255, int(x)) / 255 for x in m.groups())  # type: ignore[return-value]
    return None


def is_damage_red(rgb: tuple[float, float, float] | None) -> bool:
    if rgb is None:
        return False
    h, s, v = colorsys.rgb_to_hsv(*rgb)
    return (h <= 15 / 360 or h >= 345 / 360) and s >= 0.45 and v >= 0.35


@dataclass
class Shape:
    bbox: tuple[float, float, float, float]
    red_fill: bool
    red_stroke: bool
    tag: str


@dataclass
class Observation:
    damage_visible: bool
    view: str
    observed_zones: list[str]
    damage_bbox: list[float] | None
    vehicle_bbox: list[float] | None
    damage_area_ratio: float
    severity: str
    horizontal_position: str | None
    flags: list[str] = field(default_factory=list)


def _inherit(el: ET.Element, parent: dict[str, str]) -> dict[str, str]:
    out = dict(parent)
    for k in ("fill", "stroke", "opacity", "fill-opacity", "stroke-opacity", "stroke-width"):
        if el.get(k) is not None:
            out[k] = el.get(k, "")
    return out


def _f(v: str | None, default: float) -> float:
    try:
        return float(v) if v not in (None, "") else default
    except ValueError:
        return default


def collect_shapes(s: Sanitized) -> list[Shape]:
    shapes: list[Shape] = []

    def walk(el: ET.Element, m: Affine, style: dict[str, str]) -> None:
        tag = _local(el.tag)
        if tag in ("defs", "clipPath", "linearGradient", "radialGradient"):
            return  # definitions are not drawn by themselves
        m = _mul(m, parse_transform(el.get("transform")))
        style = _inherit(el, style)
        if tag in SHAPES:
            pts = [(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) for x, y in _shape_points(el)]
            if len(pts) >= 2:
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                opacity = _f(style.get("opacity"), 1.0)
                fill_vis = opacity * _f(style.get("fill-opacity"), 1.0) >= 0.2
                stroke_vis = (opacity * _f(style.get("stroke-opacity"), 1.0) >= 0.2
                              and _f(style.get("stroke-width"), 1.0) >= 4)
                fill = style.get("fill", "#000000")
                shapes.append(Shape((min(xs), min(ys), max(xs), max(ys)),
                                    red_fill=fill_vis and is_damage_red(_rgb(fill)),
                                    red_stroke=stroke_vis and is_damage_red(_rgb(style.get("stroke"))), tag=tag))
        for child in el:
            walk(child, m, style)

    walk(s.root, IDENTITY, {})
    return shapes


def _union(boxes: list[tuple[float, float, float, float]]) -> tuple[float, float, float, float] | None:
    if not boxes:
        return None
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def _area(b: tuple[float, float, float, float]) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def analyze(s: Sanitized, canvas: tuple[float, float, float, float]) -> Observation:
    cx0, cy0, cw, ch = canvas
    shapes = [sh for sh in collect_shapes(s)  # clip to the visible canvas
              if sh.bbox[2] > cx0 and sh.bbox[3] > cy0 and sh.bbox[0] < cx0 + cw and sh.bbox[1] < cy0 + ch]
    flags = ["embedded_text_ignored"] if s.text_ignored else []
    damage = [sh for sh in shapes if (sh.red_fill or sh.red_stroke) and _area(sh.bbox) >= 0.0005 * cw * ch]
    body = [sh for sh in shapes if sh not in damage and (sh.bbox[2] - sh.bbox[0]) < 0.9 * cw]
    vehicle = _union([sh.bbox for sh in body])
    dmg = _union([sh.bbox for sh in damage])
    if vehicle is None:
        return Observation(False, "unknown", [], None, None, 0.0, "none", None, flags + ["no_vehicle_found"])
    aspect = (vehicle[2] - vehicle[0]) / max(1e-6, vehicle[3] - vehicle[1])
    view = "side" if aspect >= 2.4 else "front_or_rear"
    if dmg is None:
        return Observation(False, view, [], None, _r(vehicle), 0.0, "none", None, flags)
    ratio = round(sum(_area(sh.bbox) for sh in damage if sh.red_fill or sh.red_stroke) / max(1e-6, _area(vehicle)), 4)
    severity = "minor" if ratio < 0.03 else "moderate" if ratio < 0.15 else "severe"
    rx = ((dmg[0] + dmg[2]) / 2 - vehicle[0]) / max(1e-6, vehicle[2] - vehicle[0])
    horiz = "left_third" if rx < 1 / 3 else "middle_third" if rx < 2 / 3 else "right_third"
    return Observation(True, view, [view], _r(dmg), _r(vehicle), ratio, severity, horiz, flags)


def _r(b):
    return [round(x, 1) for x in b] if b else None


@dataclass(frozen=True)
class _RasterIdentity:
    """Extractor identity recorded in provenance for detector-based evidence (model id + hash prefix)."""
    extractor_id: str
    extractor_version: str
    source_type: str = "image"


class VisionExtractor:
    extractor_id, extractor_version, source_type = EXTRACTOR_ID, VERSION, "image"

    def __init__(self, raster: dict | None = None):
        self._raster_opts = raster  # None = raster detector disabled (default)
        self._detector = None
        self._load_error: str | None = None

    def prepare(self) -> None:
        """Load and hash-verify the raster model. Runs BEFORE the sandbox lockdown (it reads a file).
        A failure is remembered and reported per photo as MODEL_UNAVAILABLE (-> human review)."""
        if self._raster_opts is None or self._detector is not None:
            return
        from ..vision.raster import load_detector
        from ..vision.yolo_onnx import ModelError

        try:
            self._detector = load_detector(self._raster_opts)
        except ModelError as exc:
            self._load_error = str(exc)[:200]

    def _raster(self, ctx: ExtractionContext) -> EvidenceProposal:
        from ..vision import raster
        from ..vision.yolo_onnx import ModelError

        if self._detector is None and self._load_error is None:
            self.prepare()
        if self._detector is None:
            return failure(self, ctx, ErrorCode.MODEL_UNAVAILABLE,
                           f"raster damage model unavailable: {self._load_error or 'not loaded'}")
        opts = self._raster_opts
        ident = _RasterIdentity("vision-raster-detector",
                                f"{raster.METHOD}+{opts['model_id']}@{self._detector.sha256[:12]}")
        try:
            img = raster.decode_photo(ctx.content, ctx.artifact.media_type, opts["limits"])
        except raster.RasterRejected as exc:
            return make_proposal(ident, ctx, [ExtractedClaim(
                field="image_status", value="low_quality", confidence=1.0, locator="raster",
                statement="The photo could not be analysed.", quality_flags=[exc.flag])], status="low_quality")
        try:
            res = raster.analyse(self._detector, img, opts)
        except ModelError as exc:  # invalid model output: rejected explicitly, never repaired
            return failure(ident, ctx, ErrorCode.EXTRACTION_FAILED, f"invalid model output: {str(exc)[:200]}")
        v = res.value
        flags = ["experimental_detector"] + ([] if v["confident"] else ["below_confident_threshold"])
        return make_proposal(ident, ctx, [
            ExtractedClaim(field="image_damage_detection", value=v, statement=raster.statement(v),
                           confidence=round(min(0.7, v["max_score"]), 4) if v["damage_detected"] else 0.3,
                           locator="raster#detector", quality_flags=flags, extra=res.details),
            ExtractedClaim(field="image_status", value="analyzed", confidence=1.0, locator="raster",
                           statement="The photo was analysed by the experimental damage-type detector."),
        ], status="ok")

    def extract(self, ctx: ExtractionContext) -> EvidenceProposal:
        if ctx.artifact.media_type in ("image/png", "image/jpeg"):
            if self._raster_opts is not None:
                return self._raster(ctx)
            return make_proposal(self, ctx, [ExtractedClaim(
                field="image_status", value="unsupported", confidence=1.0, locator="image",
                statement="Raster photos need a trained damage model (not enabled); the photo was not analysed.",
                quality_flags=["cv_model_not_enabled"])], status="not_applicable")
        if ctx.artifact.media_type != "image/svg+xml":
            return failure(self, ctx, ErrorCode.INVALID_INPUT, "unsupported image type")
        try:
            sanitized, canvas = sanitize_svg(ctx.content)
            obs = analyze(sanitized, canvas)
        except ImageRejected as exc:
            return make_proposal(self, ctx, [ExtractedClaim(
                field="image_status", value="low_quality", confidence=1.0, locator="svg",
                statement="The image could not be analysed.", quality_flags=[exc.code.value])],
                status="low_quality")
        value = {"damage_visible": obs.damage_visible, "view": obs.view, "observed_zones": obs.observed_zones,
                 "damage_bbox": obs.damage_bbox, "vehicle_bbox": obs.vehicle_bbox,
                 "damage_area_ratio": obs.damage_area_ratio, "severity": obs.severity,
                 "horizontal_position": obs.horizontal_position, "method": "svg-geometry-v1"}
        statement = (f"The image shows a marked damage area ({obs.severity}) on a {obs.view.replace('_', ' ')} view."
                     if obs.damage_visible else
                     f"No damage marking is visible in the image ({obs.view.replace('_', ' ')} view); "
                     f"this is insufficient visual evidence, not proof of anything.")
        status = "ok" if "no_vehicle_found" not in obs.flags else "low_quality"
        return make_proposal(self, ctx, [
            ExtractedClaim(field="image_damage_observation", value=value, statement=statement[:240],
                           confidence=0.7 if status == "ok" else 0.3, locator="svg#geometry",
                           quality_flags=obs.flags),
            ExtractedClaim(field="image_status", value="analyzed" if status == "ok" else "low_quality",
                           confidence=1.0, locator="svg", statement="The image was analysed from its geometry only."),
        ], status=status)
