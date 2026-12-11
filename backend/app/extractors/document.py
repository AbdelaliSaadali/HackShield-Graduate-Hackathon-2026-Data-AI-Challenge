"""Repair-document extractor for UTF-8 text and text-layer PDF (architecture section 6.4).

Native text first. PDF text extraction is NOT OCR; a PDF without a usable text layer is reported as
`low_quality`, never guessed, UNLESS the optional OCR fallback is enabled (`extractors/ocr.py`, flag
VERICLAIM_OCR_ENGINE, off by default): then only the pages without text are OCR-read, every
OCR-derived fact is flagged `ocr_text` with its line confidence, and the document status becomes
`ocr_text` (a reliability issue: an OCR value can never support an automatic payment).
Instruction-like lines (native or OCR) are removed before any field is read and reported as
`untrusted_instruction` facts.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass

from ..domain.errors import ErrorCode
from ..domain.proposals import EvidenceProposal, ExtractedClaim
from . import ocr
from .base import ExtractionContext, failure, make_proposal
from .text_safety import ascii_fold, instruction_patterns, normalize_amount, normalize_date, printable

MAX_PDF_PAGES = 50
MAX_LINES = 2000

_FIELDS: dict[str, re.Pattern[str]] = {
    "reference": re.compile(r"^\s*(?:r[ée]f[ée]rence|ref\.?|reference)\s*[:=]\s*(?P<v>.+?)\s*$", re.I),
    "zone": re.compile(r"^\s*(?:zones?(?:\s*r[ée]par[ée]es?)?|damaged\s+area|area)\s*[:=]\s*(?P<v>.+?)\s*$", re.I),
    "amount": re.compile(
        r"^\s*(?:montant\s*total\s*ttc|total\s*ttc|montant\s*ttc|total\s*amount|total)\s*[:=]\s*(?P<v>.+?)\s*$",
        re.I),
    "date": re.compile(r"^\s*(?:date(?:\s*du\s*devis)?|estimate\s+date|quote\s+date)\s*[:=]\s*(?P<v>.+?)\s*$",
                       re.I),
    "vehicle": re.compile(r"^\s*(?:v[ée]hicule|vehicle)\s*[:=]\s*(?P<v>.+?)\s*$", re.I),
}
_KIND = [
    ("repair_estimate", re.compile(r"devis\s+de\s+r[ée]paration|repair\s+(?:estimate|quote)", re.I)),
    ("invoice", re.compile(r"\bfacture\b|\binvoice\b", re.I)),
]
ZONE_TERMS = {
    # "pare-chocs" (bumper) is NOT a front term: a bumper's side comes from avant/arriere. Mapping it to
    # front turned "pare-chocs arriere" into front+rear and could hide a real front/rear contradiction.
    "front": ("avant", "front", "capot"),
    "rear": ("arriere", "rear", "coffre", "hayon"),
    "left": ("gauche", "left"),
    "right": ("droite", "droit", "right"),
    "side": ("portiere", "porte", "aile", "door", "wing", "fender", "bas de caisse"),
}


@dataclass(frozen=True)
class Line:
    number: int  # 1-based
    page: int | None
    text: str
    ocr_confidence: float | None = None  # set only for OCR-derived lines


def _read_text(content: bytes) -> list[Line]:
    if b"\x00" in content:
        raise ValueError("binary content in a text document")
    text = content.decode("utf-8")  # UnicodeDecodeError -> caller
    return [Line(i + 1, None, t) for i, t in enumerate(text.splitlines()[:MAX_LINES])]


def _read_pdf_pages(content: bytes) -> tuple[list[Line], list[int], object]:
    """Text-layer lines, the 1-based pages that have no usable text, and the reader."""
    from pypdf import PdfReader  # local import keeps the dependency scoped to this extractor

    reader = PdfReader(io.BytesIO(content), strict=False)
    if reader.is_encrypted:
        raise ValueError("encrypted PDF")
    if len(reader.pages) > MAX_PDF_PAGES:
        raise ValueError("too many pages")
    lines: list[Line] = []
    empty: list[int] = []
    n = 0
    for p, page in enumerate(reader.pages, start=1):
        texts = (page.extract_text() or "").splitlines()
        if not any(t.strip() for t in texts):
            empty.append(p)
        for t in texts:
            n += 1
            lines.append(Line(n, p, t))
            if n >= MAX_LINES:
                return lines, empty, reader
    return lines, empty, reader


def _read_pdf(content: bytes) -> list[Line]:
    return _read_pdf_pages(content)[0]


def _with_ocr(lines: list[Line], empty_pages: list[int], reader: object,
              engine: ocr.OcrEngine) -> tuple[list[Line], dict]:
    """Insert OCR lines for text-less pages, renumber in page order. Never raises: an OCR problem is
    reported in the returned info and the text-layer lines are kept unchanged."""
    info: dict = {"engine": engine.name, "pages": empty_pages[:ocr.MAX_OCR_PAGES]}
    try:
        by_page = ocr.ocr_pages(reader, empty_pages, engine)
    except ocr.OcrBudgetExceeded:
        return lines, {**info, "error": "ocr_timeout"}
    except Exception as exc:  # noqa: BLE001 - malformed images, decoder errors, engine crashes
        return lines, {**info, "error": f"ocr_failed:{type(exc).__name__}"}
    merged: list[tuple[int, int, str, float | None]] = [(ln.page or 0, i, ln.text, None) for i, ln in enumerate(lines)]
    for p, olines in by_page.items():
        merged += [(p, j, ocr.fix_ocr_value(o.text), round(o.confidence, 3)) for j, o in enumerate(olines)]
    merged.sort(key=lambda t: (t[0], t[1]))
    out = [Line(k + 1, p, text, conf) for k, (p, _, text, conf) in enumerate(merged[:MAX_LINES])]
    info["lines"] = sum(1 for ln in out if ln.ocr_confidence is not None)
    info["low_confidence_lines"] = sum(1 for ln in out if ln.ocr_confidence is not None
                                       and ln.ocr_confidence < ocr.MIN_LINE_CONFIDENCE)
    return out, info


def _zone_tags(value: str) -> list[str]:
    folded = ascii_fold(value).lower()
    return sorted(tag for tag, words in ZONE_TERMS.items() if any(re.search(rf"\b{re.escape(w)}\b", folded)
                                                                   for w in words))


def _loc(line: Line) -> str:
    loc = f"page={line.page};line={line.number}" if line.page else f"line={line.number}"
    return loc + ";ocr" if line.ocr_confidence is not None else loc


class DocumentExtractor:
    extractor_id = "document-extractor"
    extractor_version = "1.0.0"
    source_type = "pdf"  # official source_type for documents (the .txt fixture plays the PDF role)

    def __init__(self, ocr_engine: str | None = None):
        self._ocr_name = ocr_engine  # None = OCR disabled (default)
        self._engine: ocr.OcrEngine | None = None
        self._prepared = False

    def prepare(self) -> None:
        """Build the OCR engine (loads its models: runs BEFORE the sandbox lockdown)."""
        if not self._prepared:
            self._engine = ocr.get_engine(self._ocr_name)
            self._prepared = True

    def extract(self, ctx: ExtractionContext) -> EvidenceProposal:
        media = ctx.artifact.media_type
        try:
            ocr_info: dict | None = None
            if media == "application/pdf":
                lines, empty_pages, pdf = _read_pdf_pages(ctx.content)
                reader = "pdf_text_layer"
                if empty_pages and self._ocr_name is not None:
                    self.prepare()
                    if self._engine is None:  # requested but not installed / not loadable: say so
                        ocr_info = {"engine": self._ocr_name, "pages": empty_pages[:ocr.MAX_OCR_PAGES],
                                    "error": "ocr_unavailable"}
                    else:
                        lines, ocr_info = _with_ocr(lines, empty_pages, pdf, self._engine)
                        if ocr_info.get("lines"):
                            reader = f"pdf_text_layer+ocr:{self._engine.name}"
            elif media == "text/plain":
                lines, reader = _read_text(ctx.content), "utf8_text"
            else:
                return failure(self, ctx, ErrorCode.INVALID_INPUT, f"unsupported media type {media}")
        except UnicodeDecodeError:
            return failure(self, ctx, ErrorCode.LOW_QUALITY, "document is not valid UTF-8 text")
        except Exception as exc:  # noqa: BLE001 - any parser failure is a named, non-retryable state
            return failure(self, ctx, ErrorCode.EXTRACTION_FAILED, f"document could not be parsed: {type(exc).__name__}")

        claims: list[ExtractedClaim] = []
        clean: list[Line] = []
        flagged: list[tuple[Line, list[str]]] = []
        for line in lines:
            patterns = instruction_patterns(line.text)
            if patterns:
                flagged.append((line, patterns))
            elif line.ocr_confidence is None or line.ocr_confidence >= ocr.MIN_LINE_CONFIDENCE:
                clean.append(line)  # low-confidence OCR lines are never used for fields
        if flagged:
            # ONE fact per document: several instruction lines with different cues must not produce
            # conflicting duplicates of the same evidence id (the gateway would drop them all and the
            # security flag would vanish; found by the adversarial suite).
            claims.append(ExtractedClaim(
                field="untrusted_instruction", value=sorted({p for _, ps in flagged for p in ps}),
                locator=_loc(flagged[0][0]), confidence=1.0,
                statement="The document contains instruction-like text that was ignored as data.",
                quality_flags=["instruction_like_text"],
                extra={"excerpt": printable(flagged[0][0].text, 80), "lines": len(flagged),
                       "locators": [_loc(ln) for ln, _ in flagged[:20]]}))

        if not any(line.text.strip() for line in clean):
            claims.append(ExtractedClaim(field="document_status", value="no_text", locator="document",
                                         confidence=1.0, statement="The document has no readable text layer.",
                                         quality_flags=["no_text_layer"] + (["ocr_no_usable_text"] if ocr_info else []),
                                         extra={"reader": reader, **({"ocr": ocr_info} if ocr_info else {})}))
            return make_proposal(self, ctx, claims, "low_quality")

        header = " ".join(line.text for line in clean[:5])
        kind = next((k for k, rx in _KIND if rx.search(header)), "unknown")
        claims.append(ExtractedClaim(field="document_kind", value=kind, locator=_loc(clean[0]), confidence=0.95,
                                     statement=f"The document is identified as: {kind}.",
                                     extra={"reader": reader}))

        found: dict[str, list[tuple[Line, str]]] = {k: [] for k in _FIELDS}
        for line in clean:
            for name, rx in _FIELDS.items():
                m = rx.match(line.text)
                if m:
                    found[name].append((line, m.group("v")))
                    break

        quality: list[str] = []
        amounts = []
        for line, raw in found["amount"]:
            parsed = normalize_amount(raw)
            if parsed is None:
                quality.append("amount_unparseable")
            else:
                amounts.append((line, parsed))
        distinct = {a[1][0] for a in amounts}
        if len(distinct) == 1:
            line, (value, cur) = amounts[0]
            claims.append(ExtractedClaim(
                field="repair_amount_total", value=str(value), locator=_loc(line), confidence=0.99,
                statement=f"The repair document states a total of {value} EUR.",
                quality_flags=[] if cur else ["currency_assumed_eur"], extra={"currency": "EUR"}))
        elif len(distinct) > 1:
            quality.append("amount_ambiguous")
            claims.append(ExtractedClaim(
                field="repair_amount_conflict", value=sorted(str(v) for v in distinct), locator=_loc(amounts[0][0]),
                confidence=0.99, statement="The repair document states several different totals.",
                quality_flags=["amount_ambiguous"]))
        else:
            quality.append("amount_missing")

        dates = [(line, normalize_date(raw)) for line, raw in found["date"]]
        good_dates = {d for _, d in dates if d}
        if len(good_dates) == 1:
            line = next(ln for ln, d in dates if d)
            d = good_dates.pop()
            claims.append(ExtractedClaim(field="document_date", value=d.isoformat(), locator=_loc(line),
                                         confidence=0.98, statement=f"The repair document is dated {d.isoformat()}."))
        elif dates:
            quality.append("date_ambiguous_or_unparseable")

        if found["zone"]:
            line, raw = found["zone"][0]
            claims.append(ExtractedClaim(field="repaired_zones", value=_zone_tags(raw), locator=_loc(line),
                                         confidence=0.9, statement="The repair document lists the repaired zones.",
                                         extra={"text": printable(raw, 120)}))
        if found["reference"]:
            line, raw = found["reference"][0]
            claims.append(ExtractedClaim(field="document_reference", value=printable(raw, 40), locator=_loc(line),
                                         confidence=0.98, statement="The repair document carries a reference."))

        ocr_used = any(ln.ocr_confidence is not None for ln in clean)
        if ocr_used:
            claims = _mark_ocr(claims, {_loc(ln): ln for ln in lines if ln.ocr_confidence is not None})
            quality.append("ocr_text")
        status_value = "readable" if not quality else ("ocr_text" if quality == ["ocr_text"] else "partial")
        claims.append(ExtractedClaim(field="document_status", value=status_value, locator="document",
                                     confidence=1.0, quality_flags=sorted(set(quality)),
                                     statement=f"The repair document is {status_value.replace('_', ' ')}.",
                                     extra={"reader": reader, **({"ocr": ocr_info} if ocr_info else {})}))
        status = "ok" if not quality else ("low_quality" if "amount_missing" in quality or
                                           "amount_ambiguous" in quality else "partial")
        return make_proposal(self, ctx, claims, status)


def _mark_ocr(claims: list[ExtractedClaim], ocr_lines: dict[str, Line]) -> list[ExtractedClaim]:
    """Flag every fact read from an OCR line and cap its confidence at the line's OCR confidence."""
    out = []
    for c in claims:
        ln = ocr_lines.get(c.locator)
        if ln is None:
            out.append(c)
            continue
        out.append(c.model_copy(update={
            "confidence": min(c.confidence, ln.ocr_confidence or 0.0),
            "quality_flags": sorted(set(c.quality_flags) | {"ocr_text"}),
            "extra": {**c.extra, "ocr_confidence": ln.ocr_confidence}}))
    return out
