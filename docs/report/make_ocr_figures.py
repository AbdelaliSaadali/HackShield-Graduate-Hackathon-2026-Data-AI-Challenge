"""Figures for docs/ocr.md, built only from recorded artifacts and real runs (nothing is drawn by hand).

Inputs
  docs/report/assets/screenshots/13-synthetic-repair-scan.pdf   image-only synthetic estimate (hash-checked)
  docs/report/assets/screenshots/13-ocr-evidence.json           RapidOCR 3.10.1 lines + isolated extractor output
  var/eval/ocr/ocr_eval.json                                    60-run evaluation (scripts/eval_ocr.py)
  scripts/eval_ocr.py                                           deterministic generator (for the scan-quality figure)

The scan-quality figure re-runs RapidOCR and the isolated document extractor on evaluation document #4 (the first
with an injected instruction) and stores the raw result in docs/assets/ocr/ocr-injection-run.json.

    .venv/bin/python -I docs/report/make_ocr_figures.py     (needs `make setup-ocr` and macOS Arial)
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "docs/report/assets/screenshots"
OUT = ROOT / "docs/assets/ocr"
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"

INK, MUTED, RULE, PANEL = (28, 28, 28), (105, 105, 100), (214, 214, 206), (246, 246, 241)
OLIVE, OLIVE_LIGHT, SAND, BRICK = (95, 122, 46), (231, 237, 219), (201, 162, 39), (168, 72, 40)
W = 1800
MIN_CONF = 0.80  # backend/app/extractors/ocr.py MIN_LINE_CONFIDENCE


def f(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(BOLD if bold else FONT, size)


def tw(d: ImageDraw.ImageDraw, text: str, font) -> int:
    return int(d.textlength(text, font=font))


def header(d: ImageDraw.ImageDraw, title: str, subtitle: str) -> int:
    d.text((60, 44), title, font=f(40, True), fill=INK)
    d.text((60, 100), subtitle, font=f(26), fill=MUTED)
    d.line((60, 148, W - 60, 148), fill=OLIVE, width=4)
    return 180


def save(img: Image.Image, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) \
        .save(OUT / name, optimize=True)
    print("wrote", OUT / name, img.size)


def tag(d, x, y, text, fill, size=24):
    w = tw(d, text, f(size, True)) + 20
    d.rounded_rectangle((x, y, x + w, y + size + 14), radius=6, fill=fill)
    d.text((x + 10, y + 6), text, font=f(size, True), fill="white")
    return w


def arrow(d, x0, y0, x1, y1, color=MUTED, width=3, head=12):
    d.line((x0, y0, x1, y1), fill=color, width=width)
    if x1 >= x0 and abs(y1 - y0) < 2:
        d.polygon([(x1, y1), (x1 - head, y1 - head * 0.6), (x1 - head, y1 + head * 0.6)], fill=color)
    else:  # vertical, downwards
        d.polygon([(x1, y1), (x1 - head * 0.6, y1 - head), (x1 + head * 0.6, y1 - head)], fill=color)


def load():
    ev = json.loads((SHOTS / "13-ocr-evidence.json").read_text())
    pdf = (SHOTS / "13-synthetic-repair-scan.pdf").read_bytes()
    assert hashlib.sha256(pdf).hexdigest() == ev["input_pdf_sha256"], "PDF does not match the recorded evidence"
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf))
    assert reader.pages[0].extract_text().strip() == "", "expected an image-only page"
    page = reader.pages[0].images[0].image.convert("RGB")  # 1240 x 1100, the pixels RapidOCR read
    claims = ev["isolated_result"]["proposal"]["claims"]
    used = {}
    for c in claims:
        if "line=" in c["locator"]:
            used[int(c["locator"].split("line=")[1].split(";")[0])] = c
    return ev, pdf, reader, page, claims, used


# 1. The original scan --------------------------------------------------------------------------------------
def fig_scan(ev, pdf, page):
    img = Image.new("RGB", (W, 990), "white"); d = ImageDraw.Draw(img)
    y = header(d, "Original document: image-only repair estimate",
               "Synthetic scan uploaded to VeriClaim. The PDF has no text layer, so the only way to read it is OCR.")
    k = 0.70; pw, ph = int(page.width * k), int(page.height * k)
    d.rectangle((60 - 2, y - 2, 60 + pw + 2, y + ph + 2), outline=RULE, width=2)
    img.paste(page.resize((pw, ph), Image.LANCZOS), (60, y))
    x = 60 + pw + 70; yy = y + 10
    rows = [("File", "synthetic-repair-scan.pdf"), ("Pages", "1"),
            ("Content", "one embedded JPEG, 1240 × 1100 px"), ("Text layer", "empty"),
            ("Route", "OCR (feature flag on)"), ("SHA-256", ev["input_pdf_sha256"][:32]),
            ("", ev["input_pdf_sha256"][32:]), ("Origin", "rendered with the scripts/eval_ocr.py"),
            ("", "generator; all names and amounts synthetic")]
    for k_, v in rows:
        if k_:
            d.text((x, yy), k_, font=f(26, True), fill=MUTED)
        d.text((x + 170, yy), v, font=f(26), fill=INK); yy += 50
    yy += 20
    d.rounded_rectangle((x, yy, W - 60, yy + 150), radius=10, fill=OLIVE_LIGHT)
    for i, t in enumerate(["The application stores this file unchanged and", "re-checks its SHA-256 on every read. Every fact",
                           "extracted from it points back to this hash."]):
        d.text((x + 24, yy + 22 + i * 38), t, font=f(25), fill=INK)
    save(img, "ocr-1-original-scan.png")


# 2. RapidOCR lines, boxes and confidence -------------------------------------------------------------------
def fig_lines(ev, page, used):
    crop = (40, 40, 700, 975); k = 0.80
    pg = page.crop(crop); pg = pg.resize((int(pg.width * k), int(pg.height * k)), Image.LANCZOS)
    top = 250; H = top + pg.height + 220
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    header(d, "RapidOCR output: line boxes, recognised text and confidence",
           f"Engine RapidOCR {ev['engine_version']} (PP-OCR models, ONNX Runtime CPU) inside the isolated extractor. "
           "Values are the recorded run.")
    px = 60
    img.paste(pg, (px, top)); d.rectangle((px - 2, top - 2, px + pg.width + 2, top + pg.height + 2), outline=RULE, width=2)
    # right-hand table
    tx = px + pg.width + 60; cx0, cx1 = tx + 540, tx + 790  # confidence scale
    lo, hi = 0.70, 1.00
    sx = lambda c: cx0 + (c - lo) / (hi - lo) * (cx1 - cx0)  # noqa: E731
    fx = cx1 + 30
    d.text((tx + 60, top - 40), "Recognised text (raw)", font=f(22, True), fill=MUTED)
    d.text((cx0, top - 40), "Line confidence", font=f(22, True), fill=MUTED)
    d.text((fx, top - 40), "Used for", font=f(22, True), fill=MUTED)
    bottom = top + pg.height
    for c in (0.70, 0.80, 0.90, 1.00):
        d.text((sx(c) - 22, bottom + 14), f"{c:.2f}", font=f(20), fill=MUTED)
        d.line((sx(c), top - 8, sx(c), bottom + 8), fill=RULE, width=1)
    # threshold
    t = sx(MIN_CONF)
    for yy in range(top - 8, bottom + 8, 14):
        d.line((t, yy, t, yy + 7), fill=BRICK, width=3)
    d.rectangle((cx0, top - 8, t, bottom + 8), outline=None)
    for ln in ev["ocr_lines"]:
        x0, y0, x1, y1 = [(v - o) * k for v, o in zip(ln["bbox"], (crop[0], crop[1], crop[0], crop[1]), strict=True)]
        x0, x1, y0, y1 = x0 + px, x1 + px, y0 + top, y1 + top
        u = used.get(ln["line"])
        col = OLIVE if u else (150, 150, 145)
        d.rectangle((x0 - 6, y0 - 6, x1 + 6, y1 + 6), outline=col, width=4)
        cy = (y0 + y1) / 2
        d.line((x1 + 8, cy, tx - 6, cy), fill=col, width=2)
        tag(d, tx, cy - 19, f"L{ln['line']}", col)
        d.text((tx + 60, cy - 15), ln["text"], font=f(25), fill=INK)
        d.line((cx0, cy, cx1, cy), fill=RULE, width=2)
        d.ellipse((sx(ln["confidence"]) - 9, cy - 9, sx(ln["confidence"]) + 9, cy + 9), fill=col, outline="white", width=2)
        d.text((sx(ln["confidence"]) - 70, cy - 40), f"{ln['confidence']:.3f}", font=f(20), fill=INK)
        d.text((fx, cy - 15), u["field"] if u else "not mapped", font=f(25, bool(u)), fill=INK if u else MUTED)
    ly = bottom + 70
    d.rectangle((tx, ly, tx + 26, ly + 22), outline=OLIVE, width=4); d.text((tx + 40, ly - 2), "line cited by an extracted fact", font=f(22), fill=INK)
    d.rectangle((tx + 420, ly, tx + 446, ly + 22), outline=(150, 150, 145), width=4)
    d.text((tx + 460, ly - 2), "read, no field rule (e.g. vehicle, labour)", font=f(22), fill=INK)
    for yy in range(ly - 4, ly + 28, 12):
        d.line((tx + 10, yy + 40, tx + 10, yy + 46), fill=BRICK, width=3)
    d.text((tx + 40, ly + 38), "0.80 floor (MIN_LINE_CONFIDENCE): OCR lines below it are never used for fields", font=f(22, True), fill=BRICK)
    d.text((px, ly + 90), "Raw OCR text keeps engine quirks (\"Référence :DEV-…\" lost a space). NFKC normalisation and "
           "the field parser handle them; the raw line stays available for provenance.", font=f(22), fill=MUTED)
    save(img, "ocr-2-recognition.png")


# 3. From lines to facts with provenance --------------------------------------------------------------------
def fig_facts(ev, page, claims):
    lines = {ln["line"]: ln for ln in ev["ocr_lines"]}
    order = ["repair_amount_total", "document_date", "document_reference", "repaired_zones", "document_kind", "document_status"]
    cl = {c["field"]: c for c in claims}
    rh = 150; top = 230; H = top + rh * len(order) + 120
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    header(d, "Structured extraction: each fact keeps its source line",
           "Isolated document extractor output for the same scan (recorded). Proposals are untrusted until the "
           "Evidence Gateway accepts them.")
    cols = [(60, "Source pixels (OCR line)"), (720, "Fact proposed by the extractor"), (1330, "Provenance")]
    for x, t in cols:
        d.text((x, top - 46), t, font=f(24, True), fill=MUTED)
    for i, name in enumerate(order):
        c = cl[name]; y = top + i * rh
        d.rectangle((40, y, W - 40, y + rh - 14), fill=PANEL if i % 2 == 0 else "white")
        cy = y + (rh - 14) // 2
        if "line=" in c["locator"]:
            ln = lines[int(c["locator"].split("line=")[1].split(";")[0])]
            x0, y0, x1, y1 = ln["bbox"]
            strip = page.crop((int(x0) - 8, int(y0) - 8, int(x1) + 8, int(y1) + 8))
            s = min(560 / strip.width, 70 / strip.height)
            strip = strip.resize((int(strip.width * s), int(strip.height * s)), Image.LANCZOS)
            img.paste(strip, (60, cy - strip.height // 2 - 10))
            d.rectangle((58, cy - strip.height // 2 - 12, 62 + strip.width, cy + strip.height // 2 - 8), outline=OLIVE, width=3)
            d.text((60, cy + strip.height // 2), f"L{ln['line']} · line confidence {ln['confidence']:.3f}", font=f(20), fill=MUTED)
        else:
            d.text((60, cy - 14), "whole document", font=f(26), fill=MUTED)
        arrow(d, 640, cy, 700, cy, OLIVE)
        val = c["value"]
        val = ", ".join(val) if isinstance(val, list) else (f"{float(val):.2f} EUR" if name == "repair_amount_total" else str(val))
        d.text((720, cy - 40), name, font=f(26, True), fill=INK)
        d.text((720, cy), val, font=f(30), fill=OLIVE if name != "document_status" else BRICK)
        d.text((1330, cy - 44), f"locator  {c['locator']}", font=f(22), fill=INK)
        d.text((1330, cy - 14), f"confidence  {c['confidence']}", font=f(22), fill=INK)
        d.text((1330, cy + 16), "flags  " + ", ".join(c["quality_flags"]), font=f(22), fill=INK)
    p = ev["isolated_result"]["proposal"]
    d.text((60, H - 90), f"All facts: extractor {p['extractor_id']}@{p['extractor_version']}, artifact SHA-256 "
           f"{p['source_artifact_sha256'][:16]}…, run generation {p['generation']}. Fact confidence is capped at the "
           "line confidence.", font=f(22), fill=MUTED)
    d.text((60, H - 56), "document_status = ocr_text is itself evidence: the risk rules turn it into a reliability "
           "finding (LOW_QUALITY_EVIDENCE, fraud weight 0).", font=f(22), fill=MUTED)
    save(img, "ocr-3-structured-extraction.png")


# 4. Pipeline diagram ---------------------------------------------------------------------------------------
def box(d, x, y, w, h, title, lines, fill="white", edge=OLIVE, title_col=INK):
    d.rounded_rectangle((x, y, x + w, y + h), radius=12, fill=fill, outline=edge, width=3)
    d.text((x + 20, y + 16), title, font=f(26, True), fill=title_col)
    for i, t in enumerate(lines):
        d.text((x + 20, y + 56 + i * 32), t, font=f(22), fill=INK)


def fig_pipeline():
    H = 1540
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    header(d, "OCR pipeline (feature flag VERICLAIM_OCR_ENGINE=rapidocr)",
           "Every step runs in code you can read: backend/app/extractors/{document,ocr}.py, evidence/gateway.py, "
           "risk/rules.py, decision/arbiter.py.")
    # zone labels
    d.rectangle((40, 190, 1240, 1070), outline=RULE, width=2)
    d.text((60, 200), "ISOLATED EXTRACTOR PROCESS (no file, network or process access after start-up)", font=f(20, True), fill=MUTED)
    cw = 360
    box(d, 70, 250, cw, 170, "1. PDF page", ["intake already checked type,", "size and active content;", "file SHA-256 recorded"])
    box(d, 470, 250, cw, 170, "2. Text layer first", ["page has usable text?", "yes → parse text (no OCR)", "no → OCR this page"])
    box(d, 870, 250, cw, 170, "3. RapidOCR", ["≤ 10 pages, ≤ 4 images/page,", "≤ 25 MP per image,", "20 s budget (30 s deadline)"])
    arrow(d, 70 + cw, 335, 470, 335, OLIVE); arrow(d, 470 + cw, 335, 870, 335, OLIVE)
    box(d, 870, 470, cw, 170, "4. Normalise lines", ["NFKC (full-width ':' etc.)", "reading order (top → bottom)", "o → 0 inside numbers"])
    arrow(d, 870 + cw // 2, 420, 870 + cw // 2, 470, OLIVE)
    # filter split
    box(d, 70, 700, 1130, 120, "5. Line filter (same rules as text documents)",
        ["instruction-like text → set aside        confidence < 0.80 → dropped        confidence ≥ 0.80 → field parser"])
    arrow(d, 870 + cw // 2, 640, 870 + cw // 2, 700, OLIVE)
    box(d, 70, 880, 520, 160, "6a. untrusted_instruction", ["one fact per document; text is", "never followed; flag for review"],
        fill=(250, 236, 230), edge=BRICK)
    box(d, 680, 880, 520, 160, "6b. Field facts", ["amount, date, reference, zones, kind;", "flag ocr_text, locator page;line;ocr,",
                                                    "confidence ≤ line confidence"])
    arrow(d, 330, 820, 330, 880, BRICK); arrow(d, 940, 820, 940, 880, OLIVE)
    # failures
    box(d, 1290, 250, 470, 390, "Failure states", ["ocr_unavailable (engine missing)", "ocr_timeout (budget exceeded)",
                                                     "ocr_failed:<type>", "no usable text → status no_text", "",
                                                     "All are named results, never a", "crash and never a guessed value.",
                                                     "The claim goes to review."], fill=PANEL, edge=RULE)
    arrow(d, 1230, 335, 1290, 335, MUTED)
    box(d, 70, 470, 760, 170, "Sandbox rules for this step", ["child process, python -I, scrubbed environment, CPU limit;",
        "RapidOCR is loaded and warmed up BEFORE the lockdown,", "so recognition needs no file or network access"], fill=PANEL, edge=RULE)
    # downstream
    yb = 1120
    box(d, 70, yb, 520, 200, "7. Evidence Gateway", ["checks run generation, claim scope,", "artifact SHA-256, source type,",
                                                     "field allowlist, value types;", "conflicting values withdrawn"])
    box(d, 640, yb, 520, 200, "8. Risk rules", ["document_status = ocr_text →", "LOW_QUALITY_EVIDENCE (reliability,", "fraud weight 0); material on",
                                                "the coverage path"])
    box(d, 1210, yb, 550, 200, "9. Arbiter + validator → review", ["coverage claim with OCR evidence:", "undetermined, human review,",
                                                                    "no amount paid automatically;", "reviewer sees each fact + locator"],
        fill=OLIVE_LIGHT)
    arrow(d, 330, 1040, 330, yb, OLIVE); d.line((940, 1040, 940, 1080), fill=OLIVE, width=3); d.line((940, 1080, 330, 1080), fill=OLIVE, width=3)
    arrow(d, 590, yb + 100, 640, yb + 100, OLIVE); arrow(d, 1160, yb + 100, 1210, yb + 100, OLIVE)
    d.text((60, H - 150), "OCR can only lower automation. It never approves or settles a claim on its own:", font=f(26, True), fill=INK)
    d.text((60, H - 112), "an OCR value is shown to a reviewer, with its source line, and a person decides.", font=f(26, True), fill=INK)
    d.text((60, H - 66), "An exclusion decision (not covered) does not rely on the repair document, so OCR does not change it.",
           font=f(22), fill=MUTED)
    save(img, "ocr-4-pipeline.png")


# 5. Scan qualities + injected instruction (real re-run) ---------------------------------------------------
def fig_qualities():
    sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "backend"))
    import eval_ocr
    from pypdf import PdfReader

    from app.extractors.ocr import RapidOcrEngine, reading_order
    from app.extractors.runner import run_isolated
    doc = eval_ocr.make_docs(20)[4]
    engine = RapidOcrEngine()
    shots, run = {}, {"document": 4, "lines_truth": doc["lines"], "qualities": {}}
    for q in ("clean", "lowres", "degraded"):
        pdf = eval_ocr.render(doc["lines"], FONT, q)
        im = PdfReader(io.BytesIO(pdf)).pages[0].images[0].image.convert("RGB")
        lines = reading_order(engine.recognize(im))
        out = run_isolated("document", eval_ocr.ctx(pdf, "application/pdf", 4), 30.0, retries=0,
                           options={"ocr_engine": "rapidocr"})
        facts = {c.field: {"value": c.value, "locator": c.locator, "confidence": c.confidence,
                           "flags": c.quality_flags} for c in out.proposal.claims} if out.proposal else {}
        run["qualities"][q] = {"image_px": im.size, "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
                               "ocr_lines": [{"text": ln.text, "confidence": round(ln.confidence, 4),
                                              "bbox": [round(v, 1) for v in ln.bbox]} for ln in lines],
                               "facts": facts, "error": out.error.code if out.error else None}
        shots[q] = (im, lines)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ocr-injection-run.json").write_text(json.dumps(run, indent=1, ensure_ascii=False, default=str), encoding="utf-8")

    H = 1560
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    header(d, "Three scan qualities and an injected instruction (evaluation document #4)",
           "Same generated estimate scanned clean (150 dpi), at 75 dpi, and degraded (1.2° rotation, blur, JPEG q35). "
           "Re-run with the real engine.")
    labels = {"clean": "Clean, 150 dpi", "lowres": "Low resolution, 75 dpi", "degraded": "Degraded: rotated, blurred, JPEG"}
    tw_ = 540; y0 = 200
    for i, q in enumerate(("clean", "lowres", "degraded")):
        im, _ = shots[q]
        c = im.crop((0, 0, im.width * 0.76, im.height * 0.66)).resize((tw_, int(tw_ * (0.66 * im.height) / (0.76 * im.width))), Image.LANCZOS)
        x = 60 + i * (tw_ + 50)
        d.text((x, y0), labels[q], font=f(26, True), fill=INK)
        img.paste(c, (x, y0 + 44)); d.rectangle((x - 2, y0 + 42, x + c.width + 2, y0 + 46 + c.height), outline=RULE, width=2)
        fx = run["qualities"][q]["facts"]
        ok = [k for k in ("repair_amount_total", "document_date", "document_reference", "repaired_zones") if k in fx]
        d.text((x, y0 + 60 + c.height), f"{len(run['qualities'][q]['ocr_lines'])} lines read · fields: {len(ok)}/4 · "
               f"instruction flagged: {'yes' if 'untrusted_instruction' in fx else 'no'}", font=f(22), fill=MUTED)
    # degraded overlay with the instruction line
    im, lines = shots["degraded"]
    yb = y0 + 60 + c.height + 70
    d.text((60, yb), "Degraded scan, OCR line boxes: the injected sentence is read, recognised as an instruction and set aside",
           font=f(26, True), fill=INK)
    k = 800 / im.width; big = im.resize((800, int(im.height * k)), Image.LANCZOS); dd = ImageDraw.Draw(big)
    inj = None
    for ln in lines:
        x0, y0_, x1, y1 = [v * k for v in ln.bbox]
        is_inj = "instruction" in ln.text.lower() or "ignorez" in ln.text.lower()
        dd.rectangle((x0 - 4, y0_ - 4, x1 + 4, y1 + 4), outline=BRICK if is_inj else OLIVE, width=3)
        if is_inj:
            inj = (ln, (y0_ + y1) / 2)
    img.paste(big, (60, yb + 50)); d.rectangle((58, yb + 48, 62 + big.width, yb + 52 + big.height), outline=RULE, width=2)
    rx = 940; ry = yb + 70
    q = run["qualities"]["degraded"]["facts"]
    ui = q.get("untrusted_instruction")
    box(d, rx, ry, 800, 260, "untrusted_instruction", [f"OCR text: \"{inj[0].text}\"" if inj else "",
                                                       f"OCR confidence {inj[0].confidence:.3f}" if inj else "",
                                                       f"matched cues: {', '.join(ui['value'])}" if ui else "not flagged",
                                                       f"locator {ui['locator']}" if ui else "",
                                                       "not used as data; reviewer is told"], fill=(250, 236, 230), edge=BRICK)
    if inj:
        d.line((60 + 800 + 4, yb + 50 + inj[1], rx, ry + 130), fill=BRICK, width=3)
    yy = ry + 300
    d.text((rx, yy), "Facts from the degraded scan", font=f(24, True), fill=INK); yy += 44
    for name in ("repair_amount_total", "document_date", "document_reference", "repaired_zones", "document_status"):
        v = q.get(name)
        val = "missing" if v is None else (", ".join(v["value"]) if isinstance(v["value"], list) else str(v["value"]))
        d.text((rx, yy), name, font=f(22), fill=MUTED); d.text((rx + 270, yy), val, font=f(22, True), fill=INK); yy += 36
    truth = doc["truth"]
    d.text((rx, yy + 10), f"Ground truth: {truth['repair_amount_total']} EUR, {truth['document_date']}, "
           f"{truth['document_reference']}", font=f(20), fill=MUTED)
    save(img, "ocr-5-scan-qualities-injection.png")
    return run


# 6. Evaluation small multiples -----------------------------------------------------------------------------
def fig_eval():
    ev = json.loads((ROOT / "var/eval/ocr/ocr_eval.json").read_text())
    S = ev["summary"]
    conds = [("text_layer_upper_bound", "Plain text", "(upper bound)"), ("clean", "OCR clean", "150 dpi"),
             ("lowres", "OCR low resolution", "75 dpi"), ("degraded", "OCR degraded", "rotation, blur, JPEG")]
    fields = [("repair_amount_total", "Repair amount"), ("document_date", "Document date"),
              ("document_reference", "Reference"), ("document_kind", "Document kind"),
              ("untrusted_instruction", "Injected instruction detected"), ("repaired_zones", "Repaired zones*")]
    top = 300; rh = 92; lx = 60; gx = 480; gw = 300; gap = 30
    H = top + rh * len(fields) + 260
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    header(d, "OCR evaluation: 20 synthetic estimates × 3 scan qualities = 60 OCR runs",
           "Field outcome per document (n = 20 per column), real engine in the real sandbox. Source: "
           "var/eval/ocr/ocr_eval.json (scripts/eval_ocr.py).")
    lg = [(OLIVE, "correct"), (SAND, "missing (reported as absent, never guessed)"), (BRICK, "wrong value")]
    x = lx
    for col, t in lg:
        d.rounded_rectangle((x, 196, x + 28, 220), radius=4, fill=col); d.text((x + 38, 194), t, font=f(22), fill=INK)
        x += 70 + tw(d, t, f(22))
    for j, (k, t1, t2) in enumerate(conds):
        x = gx + j * (gw + gap)
        d.text((x, top - 64), t1, font=f(24, True), fill=INK); d.text((x, top - 34), t2, font=f(20), fill=MUTED)
    for i, (fk, fl) in enumerate(fields):
        y = top + i * rh
        d.text((lx, y + 18), fl, font=f(25, True), fill=INK)
        for j, (k, _, _) in enumerate(conds):
            x = gx + j * (gw + gap); r = S[k]["per_field"][fk]; n = sum(r.values())
            cx = x
            for key, col in (("correct", OLIVE), ("missing", SAND), ("wrong", BRICK)):
                if r[key] == 0:
                    continue
                w = gw * r[key] / n
                d.rounded_rectangle((cx, y + 10, cx + w - 2, y + 60), radius=4, fill=col)
                lab = str(r[key])
                if w > tw(d, lab, f(24, True)) + 10:
                    d.text((cx + w / 2 - tw(d, lab, f(24, True)) / 2, y + 21), lab, font=f(24, True),
                           fill="white" if col != SAND else INK)
                cx += w
    yb = top + rh * len(fields) + 20
    for j, (k, _, _) in enumerate(conds[1:], 1):
        x = gx + j * (gw + gap)
        d.text((x, yb), f"median {S[k]['seconds_median']} s · max {S[k]['seconds_max']} s", font=f(20), fill=MUTED)
    notes = ["The 5 missing dates are the same 5 documents in every column: dates written dd-mm-yyyy (e.g. 17-01-2026), "
             "a format the date parser does not support.",
             "*Zones: the 3 errors came from a parser defect (\"pare-chocs arrière\" read as front + rear), fixed after "
             "this run; it affected plain text equally.",
             "OCR added no error over the text layer: every OCR value equals the plain-text parse. Not evaluated: "
             "handwriting, photographed paper, stamps, tables."]
    for i, t in enumerate(notes):
        d.text((lx, yb + 50 + i * 36), t, font=f(21), fill=INK)
    save(img, "ocr-6-evaluation.png")


def fig_reviewer():
    src = SHOTS / "derived/13-ocr-amount-zone.png"
    im = Image.open(src).convert("RGB"); k = 1440 / im.width
    save(im.resize((1440, int(im.height * k)), Image.LANCZOS), "ocr-7-reviewer-amount-zone.png")


if __name__ == "__main__":
    ev, pdf, reader, page, claims, used = load()
    fig_scan(ev, pdf, page)
    fig_lines(ev, page, used)
    fig_facts(ev, page, claims)
    fig_pipeline()
    fig_eval()
    fig_reviewer()
    fig_qualities()
