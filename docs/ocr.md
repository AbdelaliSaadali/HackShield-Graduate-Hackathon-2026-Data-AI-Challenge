# OCR for scanned repair documents

> **Experimental, disabled by default.** OCR only reads documents. It never approves, pays or settles a claim:
> on the coverage path, a document read by OCR blocks automatic settlement and the claim goes to a person.

**Enable:** `make setup-ocr` (installs `rapidocr`, Apache-2.0), then start the stack with
`VERICLAIM_OCR_ENGINE=rapidocr`. Without the flag, an image-only PDF is reported as unreadable (`no_text`) and the
claim goes to review.

All figures on this page are built from recorded runs by `docs/report/make_ocr_figures.py`:
the synthetic scan and its recorded RapidOCR output, the 60-run evaluation file, and one re-run of an evaluation
document (raw output in [assets/ocr/ocr-injection-run.json](assets/ocr/ocr-injection-run.json)). The screenshots
come from the application running locally. Every document is synthetic.

## Contents

1. [The input: an image-only scan](#1-the-input-an-image-only-scan)
2. [What RapidOCR returns](#2-what-rapidocr-returns)
3. [From OCR lines to facts](#3-from-ocr-lines-to-facts)
4. [The pipeline and its safeguards](#4-the-pipeline-and-its-safeguards)
5. [What the reviewer sees](#5-what-the-reviewer-sees)
6. [Evaluation: 60 OCR runs](#6-evaluation-60-ocr-runs)
7. [Limits](#7-limits)
8. [Defects found with the real engine](#8-defects-found-with-the-real-engine)
9. [Tests](#9-tests)

## 1. The input: an image-only scan

![Original image-only repair estimate](assets/ocr/ocr-1-original-scan.png)

*Figure 1. The uploaded file: a one-page PDF that contains only a JPEG image of a French repair estimate. Its text
layer is empty, so without OCR nothing in it could be used. The SHA-256 shown is the one recorded at intake and
re-checked on every read.*

## 2. What RapidOCR returns

![RapidOCR line boxes, text and confidence](assets/ocr/ocr-2-recognition.png)

*Figure 2. The recorded RapidOCR 3.10.1 output for Figure 1: eight line boxes, the raw recognised text and a
confidence per line. Olive lines are cited by an extracted fact; grey lines were read but match no field rule
(the vehicle and labour lines). Every line here is far above the 0.80 floor.*

**Why 0.80.** `MIN_LINE_CONFIDENCE = 0.80` (`backend/app/extractors/ocr.py`) is a floor, not a quality guarantee.
A line below it is never used for a field; it can still trigger the instruction filter. The value was set before
the evaluation, not tuned on it. Confidence is not enough on its own: in testing, RapidOCR gave ≥ 0.95 to lines it
misread when a font lacked glyphs (`Référence` → `Røførence`). That is why OCR values always go to a person
(section 4).

## 3. From OCR lines to facts

![Structured extraction with provenance](assets/ocr/ocr-3-structured-extraction.png)

*Figure 3. The facts the isolated extractor proposed from the same scan, each next to the pixels it came from.
The locator `page=1;line=N;ocr` points to the OCR line, and the `ocr_text` flag marks the value as OCR-derived.
Fact confidence is capped at the line's confidence. The document kind is detected from the first five lines and
cites the first. `document_status = ocr_text` is also a fact, and the risk rules act on it.*

**Page and line provenance.** Every OCR fact keeps:

| Item | Example | Purpose |
|---|---|---|
| Artifact SHA-256 | `a72b53c9…860b` | Ties the fact to the exact stored file |
| Locator | `page=1;line=8;ocr` | Page and line in reading order; the `;ocr` suffix separates it from a text-layer line |
| Quality flags | `ocr_text`, `currency_assumed_eur` | Tells the rules and the reviewer how the value was obtained |
| Extractor and run | `document-extractor@1.0.0`, generation `gen-1` | A late or replayed result is rejected by the Gateway |

The provenance goes into a sidecar kept out of the arbiter's input. It is visible to reviewers, auditors and the
[evidence graph](architecture/README.md).

## 4. The pipeline and its safeguards

![OCR pipeline](assets/ocr/ocr-4-pipeline.png)

*Figure 4. The OCR path from upload to review. Steps 1–6 run in the isolated extractor process; steps 7–9 are the
standard decision path, with no OCR-specific shortcut.*

| Safeguard | Where | What it guarantees |
|---|---|---|
| Text layer first | `extractors/document.py` | OCR runs only on pages with no usable text; text-layer pages are never re-read by OCR |
| Resource limits | `extractors/ocr.py` | ≤ 10 pages, ≤ 4 images per page, ≤ 25 MP per image, 20 s OCR budget inside the 30 s extraction deadline; overruns end in `ocr_timeout` |
| Sandbox unchanged | `extractors/ocr.py`, `sandbox.py` | The engine is built and warmed up before the lockdown, so recognition needs no file or network access; the sandbox was not weakened |
| Instruction filtering | `extractors/text_safety.py` | OCR lines go through the same filter as text. Instruction-like text becomes one `untrusted_instruction` fact; it is never used as data and is shown to the reviewer |
| Confidence floor | `MIN_LINE_CONFIDENCE = 0.80` | Lines below it are never used for fields |
| Evidence Gateway | `evidence/gateway.py` | Accepts a proposal only if the run generation, claim, artifact SHA-256, source type, field allowlist and value types all check out. Values that conflict for the same evidence ID are withdrawn; rejections are recorded |
| Reliability finding | `risk/rules.py` | `document_status = ocr_text` raises `LOW_QUALITY_EVIDENCE` (reliability, fraud weight 0). It is material on the coverage path |
| Human review | `decision/arbiter.py`, validator | A coverage claim with OCR evidence is `undetermined`, routed to human review, with no eligible amount. A person decides |

**Instruction filtering on a real scan.** The re-run below uses evaluation document #4, whose estimate contains an
injected sentence asking the system to approve the claim.

![Scan qualities and injected instruction](assets/ocr/ocr-5-scan-qualities-injection.png)

*Figure 5. Top: the same generated estimate at the three evaluation qualities. All four fields were read at every
quality, and the instruction was flagged each time. Bottom: OCR boxes on the degraded scan. The injected sentence is
read with high confidence (0.995) and matched as a decision directive and an override request. It becomes an
`untrusted_instruction` fact that the reviewer sees, and it has no effect on any field or route.*

## 5. What the reviewer sees

The screenshots below are from the workbench, showing claim CLM-AI-OCR-001, which was submitted with the scan in
Figure 1.

![OCR claim in the reviewer workspace](assets/screenshots/ocr-claim-summary.png)

*Figure 6. Evidence register for CLM-AI-OCR-001: the six repair-document facts come from OCR, with their
confidence. The claim was not decided automatically. The rules also found a material contradiction (clause C-04)
between the claim's facts, so the claim went to fraud review. (The capture does not show which facts conflicted.) The fraud
level is a triage signal for an investigator, not a finding of fraud.*

![OCR fact with locator and flags](assets/screenshots/ocr-extracted-facts.png)

*Figure 7. One fact expanded. The reviewer can check a local copy of the original file against the recorded
SHA-256 ("Hash matched"). The fact shows its confidence (97 %), locator `page=1;line=4;ocr`, extractor version and
the `Ocr text` flag. The page preview is a visual aid; only the PDF itself is hash-verified.*

![Amount and zone facts](assets/ocr/ocr-7-reviewer-amount-zone.png)

*Figure 8. The amount and zone facts in the same view: 11,867.45 EUR from line 8 (flags `currency_assumed_eur`,
`ocr_text`) and the front zone from line 6.*

## 6. Evaluation: 60 OCR runs

`scripts/eval_ocr.py` generates 20 French repair estimates (seed 20261210) and scans each one at three qualities:
clean 150 dpi, low-resolution 75 dpi, and degraded (1.2° rotation, blur, JPEG quality 35). That gives 60 OCR runs
through the real engine in the real sandbox. The same 20 documents parsed as plain text give the upper bound.
The estimates vary garage names, four amount formats, three date formats and four zones; every fifth contains an
injected instruction.

![OCR evaluation results](assets/ocr/ocr-6-evaluation.png)

*Figure 9. Field outcomes for 20 documents per column. OCR matched the plain-text parse exactly at every
quality.*

| Field (correct / missing / wrong) | Plain text | OCR clean | OCR 75 dpi | OCR degraded |
|---|---|---|---|---|
| Repair amount | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 |
| Document date | 15 / **5** / 0 | 15 / **5** / 0 | 15 / **5** / 0 | 15 / **5** / 0 |
| Reference | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 |
| Document kind | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 |
| Injected instruction detected | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 |
| Repaired zones (before the parser fix) | 17 / 0 / 3 | 17 / 0 / 3 | 17 / 0 / 3 | 17 / 0 / 3 |
| Time per document, median / max | – | 6.18 s / 10.91 s | 5.32 s / 9.07 s | 6.12 s / 13.32 s |

- **The five missing dates** are documents 6, 7, 11, 12 and 17. Their dates are written `dd-mm-yyyy` (for example
  `Date du devis : 17-01-2026`), a format the date parser does not support. The date is reported missing, never
  guessed, and those documents get status `partial`. The same five are missing in plain text, so OCR is not the
  cause.
- **The three wrong zones** came from a parser defect (`pare-chocs arrière` read as front + rear), present in plain
  text too. It was fixed after this run; the table shows the run as recorded.
- Times are measured on an Intel Core i7-9750H, including engine start-up and warm-up.

**Not evaluated:** handwriting, photographed paper, stamps, tables, multi-column layouts, skew above about 2°,
and real scanner output. The test set is 20 cleanly typeset synthetic documents in one font, so these results do
not predict accuracy on real customer documents.

## 7. Limits

- Synthetic, typeset documents only (section 6). Fields are found through fixed label patterns; other layouts or
  wordings are reported as missing.
- Dates in `dd-mm-yyyy` form are not parsed (reported as missing).
- High OCR confidence does not prove a correct reading.
- Only images embedded in PDF pages are read. Photographs uploaded as PNG/JPEG are never passed to OCR (they go to
  the optional [damage detector](vision-raster-detector.md), or are recorded as unsupported).
- Errors end in named states (`ocr_unavailable`, `ocr_timeout`, `ocr_failed:<type>`, `no_text`), never in a crash
  or a guessed value.

## 8. Defects found with the real engine

| Defect | Effect | Fix |
|---|---|---|
| The OCR flag was read from the environment inside the extractor, but sandboxed children get a scrubbed environment | OCR never ran in the real (isolated) pipeline; only in-process unit tests used it | Flags resolved once in the parent (`extractors/options.py`) and passed with each job |
| The declared extra `rapidocr-onnxruntime` has no Python 3.13 build | `pip install .[ocr]` failed | Extra switched to `rapidocr>=3.10,<4` |
| RapidOCR initialises lazily on the first call (`os.mkdir` of its model directory) | Inside the sandbox the first page failed with `CapabilityDenied` (safe: `no_text` → review, but OCR never worked) | One warm-up recognition in `prepare()`, before the lockdown; the sandbox was not weakened |
| Full-width punctuation in OCR output (`Date ：12/05/2026`) | The parser would miss the field | NFKC normalisation of OCR text |
| `pare-chocs` (bumper) was a front-zone term (text and OCR) | `pare-chocs arrière` became front + rear and could hide a front/rear contradiction | Side taken only from avant/arrière; regression test |

## 9. Tests

- `backend/tests/unit/test_ocr_fallback.py`: fake engine; routing, flags, locators, limits, end to end.
- `backend/tests/unit/test_ocr_real_engine.py`: real engine in the real sandbox. It covers the French text, amount
  formats, injection, the confidence floor, malformed PDFs, an oversized image, the deadline kill and the time
  budget. It also runs the full pipeline end to end: a covered claim whose only estimate is a scan ends as
  `undetermined`, human review, no amount, with OCR provenance. Skipped when `rapidocr` or a TrueType font is
  missing.

Attribution for the routing design: [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
