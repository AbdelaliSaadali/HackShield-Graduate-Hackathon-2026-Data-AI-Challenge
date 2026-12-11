"""Report-only figures derived from recorded evidence (no new inference, no new OCR).

Inputs: the hash-verified VehiDE test image (kept outside Git under var/), the recorded detector output
(assets/screenshots/11-vehicle-detection-evidence.json), the VehiDE ground-truth annotation, the synthetic OCR PDF
page and the recorded OCR lines (assets/screenshots/13-ocr-evidence.json). Run from the repository root:
    .venv/bin/python docs/report/make_figures.py <rendered OCR page png>
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "docs/report/assets/screenshots"
OUT = SHOTS / "derived"
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
INK, GREY, DET, GT = (28, 28, 28), (110, 110, 110), (200, 140, 20), (95, 122, 46)


def f(size, bold=False):
    return ImageFont.truetype(BOLD if bold else FONT, size)


def dashed_rect(d, box, color, width, dash=10):
    x0, y0, x1, y1 = box
    for (a, b, c, e) in ((x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)):
        n = max(1, int(((c - a) ** 2 + (e - b) ** 2) ** 0.5 // dash))
        for i in range(0, n, 2):
            t0, t1 = i / n, min(1, (i + 1) / n)
            d.line((a + (c - a) * t0, b + (e - b) * t0, a + (c - a) * t1, b + (e - b) * t1), fill=color, width=width)


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def yolo():
    ev = json.loads((SHOTS / "11-vehicle-detection-evidence.json").read_text())
    src = ROOT / "var/external/vehide/test_coco" / ev["input_filename"]
    data = src.read_bytes()
    assert hashlib.sha256(data).hexdigest() == ev["input_sha256"], "input image hash mismatch"
    coco = json.loads((ROOT / "var/external/vehide/test_coco/_annotations.coco.json").read_text())
    img_id = next(i["id"] for i in coco["images"] if i["file_name"] == ev["input_filename"])
    cats = {c["id"]: c["name"] for c in coco["categories"]}
    gts = [(cats[a["category_id"]], [a["bbox"][0], a["bbox"][1], a["bbox"][0] + a["bbox"][2], a["bbox"][1] + a["bbox"][3]])
           for a in coco["annotations"] if a["image_id"] == img_id]
    dets = ev["result"]["detections"]
    im = Image.open(src).convert("RGB")
    K = 4  # display scale (LANCZOS); the analysed image is 204 x 153 px
    big = im.resize((im.width * K, im.height * K), Image.LANCZOS)

    # Panel (a) input, (b) output with ground truth, (c) zooms
    pa = big.copy()
    pb = big.copy(); d = ImageDraw.Draw(pb)
    for _, g in gts:
        dashed_rect(d, [v * K for v in g], GT, 5)
    for k, det in enumerate(dets, 1):
        x0, y0, x1, y1 = [v * K for v in det["box"]]
        d.rectangle((x0, y0, x1, y1), outline=DET, width=5)
        d.rectangle((x0, y0 - 34, x0 + 30, y0), fill=DET); d.text((x0 + 8, y0 - 33), str(k), font=f(28, True), fill="white")
    zooms = []
    for k, det in enumerate(dets, 1):
        x0, y0, x1, y1 = det["box"]; m = 10
        c = im.crop((max(0, x0 - m), max(0, y0 - m), min(im.width, x1 + m), min(im.height, y1 + m)))
        Z = 300 / c.height; z = c.resize((int(c.width * Z), 300), Image.LANCZOS); dz = ImageDraw.Draw(z)
        ox, oy = max(0, x0 - m), max(0, y0 - m)
        dz.rectangle(((x0 - ox) * Z, (y0 - oy) * Z, (x1 - ox) * Z, (y1 - oy) * Z), outline=DET, width=4)
        for _, g in gts:
            dashed_rect(dz, [(g[0] - ox) * Z, (g[1] - oy) * Z, (g[2] - ox) * Z, (g[3] - oy) * Z], GT, 4)
        zooms.append(z)

    W = pa.width * 2 + 60 + 40
    H = 70 + pa.height + 30 + 70 + 30 + 300 + 90
    fig = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(fig)
    d.text((20, 18), "(a) Input photograph, 204 × 153 px (shown ×4)", font=f(26, True), fill=INK)
    d.text((pa.width + 80, 18), "(b) Detector output and VehiDE annotation", font=f(26, True), fill=INK)
    fig.paste(pa, (20, 70)); fig.paste(pb, (pa.width + 80, 70))
    y = 70 + pa.height + 30
    d.rectangle((pa.width + 80, y, pa.width + 110, y + 22), outline=DET, width=4)
    d.text((pa.width + 120, y - 2), "model detection (numbered)", font=f(22), fill=GREY)
    dashed_rect(d, (pa.width + 430, y, pa.width + 460, y + 22), GT, 3, 6)
    d.text((pa.width + 470, y - 2), "ground-truth annotation", font=f(22), fill=GREY)
    y += 70
    d.text((20, y - 10), "(c) Zoom on each detection (crop + 10 px margin)", font=f(26, True), fill=INK)
    x = 20; y += 30
    for k, (z, det) in enumerate(zip(zooms, dets), 1):
        fig.paste(z, (x, y))
        best = max((iou(det["box"], g) for _, g in gts), default=0)
        d.text((x, y + 310), f"Detection {k}: {det['label']}, score {det['score']:.4f}", font=f(23, True), fill=INK)
        note = (f"overlaps the annotated tear (IoU {best:.2f})" if best >= 0.5 else "no matching annotation (false positive)")
        d.text((x, y + 342), note, font=f(22), fill=GREY)
        x += max(z.width, 560) + 60
    fig.save(OUT / "yolo-detection-panel.png", optimize=True)
    return [(k, det, max((iou(det["box"], g) for _, g in gts), default=0)) for k, det in enumerate(dets, 1)]


def ocr(page_png: Path):
    ev = json.loads((SHOTS / "13-ocr-evidence.json").read_text())
    data = (SHOTS / "13-synthetic-repair-scan.pdf").read_bytes()
    assert hashlib.sha256(data).hexdigest() == ev["input_pdf_sha256"], "OCR PDF hash mismatch"
    page = Image.open(page_png).convert("RGB")
    s = page.width / 1240  # OCR boxes are in 1240-px page coordinates
    d = ImageDraw.Draw(page)
    used = {int(c["locator"].split("line=")[1].split(";")[0]): c["field"]
            for c in ev["isolated_result"]["proposal"]["claims"] if "line=" in c["locator"]}
    for ln in ev["ocr_lines"]:
        x0, y0, x1, y1 = [v * s for v in ln["bbox"]]
        col = GT if ln["line"] in used else (170, 170, 170)
        d.rectangle((x0 - 6, y0 - 6, x1 + 6, y1 + 6), outline=col, width=4)
        d.text((x1 + 24, y0 + 2), f"L{ln['line']}  conf {ln['confidence']:.3f}" + (f"  → {used[ln['line']]}" if ln["line"] in used else ""),
               font=f(30), fill=col if ln["line"] in used else GREY)
    page = page.crop((int(40 * s), int(40 * s), int(720 * s), int(970 * s)))
    page.save(OUT / "ocr-lines-overlay.png", optimize=True)


EXAMPLES = [  # VehiDE held-out test images (COCO file names); chosen for visible damage and no visible plate
    ("0fbebd78d4867a18.jpg", "Tear on the front wing"),
    ("5b15bd7ff6938f1e.jpg", "Missing door mirror"),
    ("881feb70acf1c293.jpg", "Scratch beside the rear lamp"),
    ("5343c00d85a7f1bf.jpg", "Puncture near the door handle"),
    ("e89b54166099d25f.jpg", "Broken rear window and dent"),
    ("a3bed944c1197986.jpg", "Long scratch on a dark door (missed)"),
]


def yolo_examples():
    """Run the pinned detector through the production path (hash-checked load, photo validation, analyse)."""
    sys.path.insert(0, str(ROOT / "backend"))
    from app.extractors.options import raster_options
    from app.vision import raster

    opts = raster_options("relu_yolo26s_o2m", None)
    det = raster.load_detector(opts)
    coco = json.loads((ROOT / "var/external/vehide/test_coco/_annotations.coco.json").read_text())
    cats = {c["id"]: c["name"] for c in coco["categories"]}
    by_name = {i["file_name"]: i for i in coco["images"]}
    records = []
    for n, (fname, title) in enumerate(EXAMPLES, 1):
        data = (ROOT / "var/external/vehide/test_coco" / fname).read_bytes()
        mt = "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
        photo = raster.decode_photo(data, mt, opts["limits"]).convert("RGB")
        res = raster.analyse(det, photo, opts)
        v = res.value if hasattr(res, "value") else res[0]
        img_id = by_name[fname]["id"]
        gts = [(cats[a["category_id"]], [a["bbox"][0], a["bbox"][1], a["bbox"][0] + a["bbox"][2], a["bbox"][1] + a["bbox"][3]])
               for a in coco["annotations"] if a["image_id"] == img_id]
        # privacy: blur the inspector stamp area (top-left text overlay with names / plate numbers)
        from PIL import ImageFilter
        w, h = photo.size
        region = (0, 0, int(w * 0.42), int(h * 0.11))
        photo.paste(photo.crop(region).filter(ImageFilter.GaussianBlur(max(8, w // 90))), region[:2])
        W = 1200; k = W / w; H = int(h * k)
        left = photo.resize((W, H), Image.LANCZOS); right = left.copy(); d = ImageDraw.Draw(right)
        lw = 5
        for _, g in gts:
            dashed_rect(d, [v_ * k for v_ in g], GT, lw, 14)
        dets = v["detections"]
        for i, q in enumerate(dets, 1):
            x0, y0, x1, y1 = [v_ * k for v_ in q["box"]]
            d.rectangle((x0, y0, x1, y1), outline=DET, width=lw)
            tag = f"{i} {q['label']} {q['score']:.2f}"
            tw = d.textlength(tag, font=f(30, True)); ty = max(0, y0 - 40)
            d.rectangle((x0, ty, x0 + tw + 16, ty + 40), fill=DET); d.text((x0 + 8, ty + 3), tag, font=f(30, True), fill="white")
        fig = Image.new("RGB", (2 * W + 40, H + 120), "white"); g_ = ImageDraw.Draw(fig)
        g_.text((0, 10), "Input photograph", font=f(32, True), fill=INK)
        g_.text((W + 40, 10), "Detector output (solid) and dataset annotation (dashed)", font=f(32, True), fill=INK)
        fig.paste(left, (0, 60)); fig.paste(right, (W + 40, 60))
        g_.text((0, H + 72), f"{w} × {h} px · inspector stamp area blurred", font=f(26), fill=GREY)
        fig.save(OUT / f"yolo-example-{n}.png", optimize=True)
        def iou_best(q):
            return max((iou(q["box"], g[1]) for g in gts if g[0] == q["label"]), default=0.0)
        records.append({"n": n, "title": title, "file": fname, "coco_image_id": img_id,
                        "sha256": hashlib.sha256(data).hexdigest(), "size": [w, h],
                        "ground_truth": [{"label": g[0], "box": [round(c, 1) for c in g[1]]} for g in gts],
                        "detections": [{**q, "iou_with_annotation": round(iou_best(q), 2)} for q in dets],
                        "confident": v["confident"], "max_score": v["max_score"], "model_sha256": v["model_sha256"]})
        print(n, fname, [(q["label"], q["score"], round(iou_best(q), 2)) for q in dets], [g[0] for g in gts])
    (OUT / "yolo-examples.json").write_text(json.dumps(records, indent=2))


# Wide diagrams are printed in portrait as two consecutive parts, cut in the white gap between two stage columns
# (found from the stage header row). The full-width title band goes on top of part (a); the full-width footer band
# (controls, legend) is cut at its own white gap, its two halves stacked under part (b). OVERLAP px of the body are
# repeated on both sides so arrows crossing the cut stay visible. Nothing is stretched; bands are only scaled down.
# name: (body cut x, title band end y, footer band start y)
DIAGRAM_SPLITS = {"arch-functional": (958, 105, 812), "arch-secure-v6": (938, 95, 795),
                  "arch-functional-earlier": (935, 112, 813), "arch-secure-v6-earlier": (940, 122, 768),
                  "workflow": (745, 112, 820)}
OVERLAP = 12
A_EXTRA = {"arch-functional": 984}  # part (a) extended so the UNTRUSTED call-out on the cut stays whole
B_START = {"arch-functional": 979}  # part (b) starts after that call-out, so no clipped fragment of it is shown


def _fit(im: Image.Image, width: int) -> Image.Image:
    return im if im.width <= width else im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)


def _stack(parts: list[Image.Image], width: int, gap: int = 14) -> Image.Image:
    out = Image.new("RGB", (width, sum(q.height for q in parts) + gap * (len(parts) - 1)), "white")
    y = 0
    for q in parts:
        out.paste(q, (0, y)); y += q.height + gap
    return out


def _split_footer(footer: Image.Image, np):
    """Cut each text row of the footer at its own word gap near the centre, so no word is split; the pieces keep
    their relative x positions, so boxes spanning several rows (the legend) are reassembled exactly."""
    g = np.asarray(footer.convert("L")) < 200
    W, H = footer.size
    blank = ~g[:, : int(W * 0.7)].any(axis=1)
    edges, y = [0], 0
    while y < H:
        if blank[y]:
            z = y
            while z < H and blank[z]:
                z += 1
            if 0 < y and z < H:
                edges.append((y + z) // 2)
            y = z
        else:
            y += 1
    edges.append(H)
    bands, cuts = [], []
    for y0, y1 in zip(edges, edges[1:]):
        ink = g[y0:y1].sum(axis=0)
        c = min(range(W // 2 - 170, W // 2 + 170), key=lambda c: (int(ink[c - 3:c + 4].sum()), abs(c - W // 2)))
        bands.append((y0, y1)); cuts.append(c)
    lo, hi = min(cuts), max(cuts)
    left, right = Image.new("RGB", (hi, H), "white"), Image.new("RGB", (W - lo, H), "white")
    for (y0, y1), c in zip(bands, cuts):
        left.paste(footer.crop((0, y0, c, y1)), (0, y0))
        right.paste(footer.crop((c, y0, W, y1)), (c - lo, y0))
    return left, right, cuts


def split_diagrams():
    import numpy as np
    figs = ROOT / "docs/report/assets/figures"
    for name, (x, top, foot) in DIAGRAM_SPLITS.items():
        im = Image.open(figs / f"{name}.png").convert("RGB")
        W, H = im.size
        body_a = im.crop((0, top, max(x + OVERLAP, A_EXTRA.get(name, 0)), foot))
        body_b = im.crop((B_START.get(name, x - OVERLAP), top, W, foot))
        footer = im.crop((0, foot, W, H))
        fl, fr, mid = _split_footer(footer, np)
        a = _stack([_fit(im.crop((0, 0, W, top)), body_a.width), body_a], body_a.width)
        b = _stack([body_b, _fit(fl, body_b.width), _fit(fr, body_b.width)], body_b.width)
        a.save(figs / f"{name}_a.png", optimize=True)
        b.save(figs / f"{name}_b.png", optimize=True)
        print(name, a.size, b.size, "footer cut", mid)

if __name__ == "__main__":
    if sys.argv[1:] == ["--diagrams"]:
        split_diagrams(); sys.exit()
    OUT.mkdir(parents=True, exist_ok=True)
    for row in yolo():
        print(row)
    ocr(Path(sys.argv[1]))
    yolo_examples()
