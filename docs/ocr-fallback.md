# OCR fallback for scanned repair documents (off by default)

**Enable:** `make setup-ocr` (installs the optional `rapidocr` package) and `VERICLAIM_OCR_ENGINE=rapidocr`.
**Credit:** the routing idea, the choice of RapidOCR, reading order and the OCR-only o→0 correction come from team
Douaa / Ibtissam (`douaaelarif12`, `feature/ibtissam-multimodal` @`beb9da1`), re-implemented; their cloud LLM
fallback is not reproduced.

## How it works

1. The PDF text layer is always read first. OCR runs **only** on pages without usable text.
2. Engine: RapidOCR 3.x (`rapidocr`, Apache-2.0; PP-OCRv6 multilingual models shipped inside the wheel, ONNX
   Runtime CPU, 2 threads). It is built and warmed up in the extractor's `prepare()`, **before** the sandbox
   lockdown (see "Sandbox" below).
3. OCR lines go through the same instruction filter and field parser as text. Lines with confidence below 0.80
   are never used for fields.
4. Every OCR-derived fact carries the `ocr_text` flag, a `page=…;line=…;ocr` locator and its line confidence
   (the fact confidence is capped at it). The document status becomes `ocr_text`.
5. `document_status != readable` is a reliability finding (LOW_QUALITY_EVIDENCE, fraud weight 0): on a coverage
   decision it is **ambiguous**, so the claim goes to **human review**. **An OCR-derived amount, date or zone can
   inform a reviewer but can never authorise an automatic payment.**

Limits: 10 OCR pages, 4 images per page, 25 MP per image, 20 s OCR budget inside the 30 s extraction deadline;
errors end in named states (`ocr_timeout`, `ocr_failed:<type>`, `ocr_unavailable`), never in a crash.

## Defects found and fixed while testing the real engine

| Defect | Effect | Fix |
|---|---|---|
| The OCR flag was read from the environment **inside** the extractor, but sandboxed children get a scrubbed environment | OCR could never turn on in the real (isolated) pipeline; only in-process unit tests used it | Flags resolved once in the parent (`extractors/options.py`) and passed in each job |
| The declared extra `rapidocr-onnxruntime` has no Python 3.13 build | `pip install .[ocr]` failed | Extra switched to `rapidocr>=3.10,<4` (API adapted) |
| RapidOCR initialises lazily on the first call (`os.mkdir` of its model directory) | Inside the sandbox the first page failed with `CapabilityDenied` (safe: `no_text` → review, but OCR never worked) | One warm-up recognition in `prepare()`, before the lockdown; the sandbox was **not** weakened |
| Full-width punctuation in OCR output (`Date ：12/05/2026`) | Parser would miss the field | NFKC normalisation of OCR text |
| `pare-chocs` (bumper) was a *front* zone term (pre-existing, text and OCR) | "pare-chocs arrière" became front+rear and could hide a front/rear contradiction | The side comes only from avant/arrière; regression test |

## Measured results (`scripts/eval_ocr.py`, real engine, real sandbox)

20 generated French repair estimates: garage names with accents, 4 amount formats (`1 284,50 €`, `980,00 EUR`,
`2.350,00`, `1,850.00 EUR`), 3 date formats, 4 zones, one injected instruction in every fifth document. Each was
scanned at three qualities: clean at 150 dpi, low resolution at 75 dpi, and degraded (1.2° rotation, blur, JPEG
quality 35). That makes 60 OCR runs, plus the same 20 documents parsed from plain text as the upper bound.

| Field (correct / missing / wrong) | Plain text (upper bound) | OCR clean | OCR 75 dpi | OCR degraded |
|---|---|---|---|---|
| Amount | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 |
| Date | 15 / 5 / 0 | 15 / 5 / 0 | 15 / 5 / 0 | 15 / 5 / 0 |
| Reference | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 |
| Document kind | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 |
| Injected instruction detected | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 |
| Zones (before the bumper fix) | 17 / 0 / 3 | 17 / 0 / 3 | 17 / 0 / 3 | 17 / 0 / 3 |

- **OCR added no error over the text layer.** Every OCR value is identical to the plain-text parse.
- The 5 missing dates are in the `dd-mm-yyyy` format, which the date parser does not support: the date is
  reported missing, never guessed. The 3 wrong zones were the `pare-chocs arrière` parser defect, now fixed.
- Time per scanned document in the sandbox: median 5.3–6.2 s, max 13.3 s (Intel i7-9750H), including the engine
  start and warm-up.
- RapidOCR's line confidence stays high (≥ 0.95) on lines it reads wrongly when the font lacks glyphs (seen with
  Pillow's default font: `Référence` → `Røførence`). **Confidence alone does not catch OCR errors**, which is why
  OCR values are never trusted for an automatic decision.

These are synthetic, cleanly typeset documents. Real scans (photos of paper, handwriting, stamps, tables, skew
above about 2°) are not measured.

## Tests

`tests/unit/test_ocr_fallback.py` (fake engine: routing, flags, locators, limits, end to end) and
`tests/unit/test_ocr_real_engine.py`. The latter uses the real engine in the real sandbox: French text identical
to the text layer, amount formats, injection, confidence floor, malformed PDFs, an oversized embedded image, the
deadline kill, the time budget, and an isolated end-to-end run with no automatic payment plus provenance. It is
skipped when `rapidocr` or a TrueType font is missing.
