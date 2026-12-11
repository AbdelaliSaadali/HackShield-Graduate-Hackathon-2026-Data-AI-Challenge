"""Optional OCR fallback for scanned repair documents (feature flag, OFF by default).

Credit: the routing idea (text layer first, OCR only for pages without usable text), the choice of
RapidOCR (PP-OCR models on ONNX Runtime, Apache-2.0, CPU, no network), reading-order sorting and
the OCR-only o->0 value correction come from team Douaa / Ibtissam (github.com/douaaelarif12, branch
feature/ibtissam-multimodal @beb9da1, `backend/multimodal/ocr/engines.py`,
`backend/multimodal/document/fields.py`). Re-implemented here; their optional cloud-LLM fallback is
deliberately NOT reproduced (no cloud calls).

Safety rules enforced by this module and by the document extractor:
* OCR runs only on pages whose text layer is empty; text-layer pages are never re-read by OCR.
* OCR text goes through the same instruction filter and field parser; nothing is guessed.
* Every OCR-derived fact carries `ocr_text` + page/line provenance + line confidence; lines below
  MIN_LINE_CONFIDENCE are not used for fields. A document read by OCR is reported with
  `document_status = "ocr_text"`, which the risk rules treat as a reliability issue: an OCR value
  can inform a reviewer but can never support an automatic payment.
* Hard limits: pages, embedded images per page, image pixels, total time budget.

Enable with `VERICLAIM_OCR_ENGINE=rapidocr` and `pip install -e '.[ocr]'` (the `rapidocr` package;
the older `rapidocr-onnxruntime` has no Python 3.13 build).
"""

from __future__ import annotations

import io
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

MAX_OCR_PAGES = 10
MAX_IMAGES_PER_PAGE = 4
MAX_IMAGE_PIXELS = 25_000_000
OCR_TIME_BUDGET_S = 20.0  # below the 30 s extraction deadline: a slow OCR ends in a named state
MIN_LINE_CONFIDENCE = 0.80
OCR_THREADS = 2
ENV_FLAG = "VERICLAIM_OCR_ENGINE"  # read by extractors/options.py in the parent only


@dataclass(frozen=True)
class OcrLine:
    text: str
    confidence: float
    bbox: tuple[float, float, float, float]  # x0, y0, x1, y1 in image pixels


class OcrEngine(Protocol):
    name: str

    def recognize(self, image: Any) -> list[OcrLine]: ...


class OcrUnavailable(RuntimeError):
    pass


class OcrBudgetExceeded(RuntimeError):
    pass


class RapidOcrEngine:
    """RapidOCR 3.x (`rapidocr`, Apache-2.0; PP-OCRv6 multilingual models shipped inside the wheel, no
    download at run time). Built in the extractor's `prepare()`, i.e. BEFORE the sandbox lockdown.
    Threads are pinned: CPU time of every thread counts against the sandbox RLIMIT_CPU."""

    name = "rapidocr"

    def __init__(self, threads: int = OCR_THREADS) -> None:
        try:
            from rapidocr import RapidOCR  # type: ignore[import-not-found]
        except ImportError as exc:
            raise OcrUnavailable("the `rapidocr` package is not installed (pip install -e '.[ocr]')") from exc
        self._ocr = RapidOCR(params={
            "Global.log_level": "error",
            "EngineConfig.onnxruntime.intra_op_num_threads": threads,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        })
        self._warm_up()

    def _warm_up(self) -> None:
        """RapidOCR initialises parts of its pipeline lazily on the first call, which touches its model
        directory (os.mkdir on an existing path). Inside the sandbox that is a denied capability, so the
        first real page would fail. One call on a small rendered text image, made here (before the
        lockdown), completes the initialisation; later calls do no file-system operation (tested)."""
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (360, 80), "white")
        ImageDraw.Draw(img).text((10, 15), "Total 1234,50", fill="black", font=ImageFont.load_default(size=40))
        self.recognize(img)

    def recognize(self, image: Any) -> list[OcrLine]:
        import unicodedata

        import numpy as np

        result = self._ocr(np.asarray(image.convert("RGB")))
        boxes, txts, scores = getattr(result, "boxes", None), getattr(result, "txts", None), getattr(result, "scores", None)
        if boxes is None or txts is None or scores is None:
            return []
        out = []
        for box, text, score in zip(boxes, txts, scores, strict=True):
            xs, ys = [float(p[0]) for p in box], [float(p[1]) for p in box]
            # NFKC: RapidOCR can emit full-width punctuation (e.g. "Date ：12/05/2026") that the field
            # parser would not recognise.
            out.append(OcrLine(unicodedata.normalize("NFKC", str(text)), float(score),
                               (min(xs), min(ys), max(xs), max(ys))))
        return out


def get_engine(name: str | None = None) -> OcrEngine | None:
    """The engine called `name`, or None when OCR is disabled (name None) or unavailable. The name comes
    from extractor options resolved in the parent (extractors/options.py), never from this process's
    environment (sandboxed children have none)."""
    if name is None:
        return None
    if name != "rapidocr":
        raise ValueError(f"unknown OCR engine {name!r}")
    try:
        return RapidOcrEngine()
    except OcrUnavailable:
        return None


def reading_order(lines: list[OcrLine]) -> list[OcrLine]:
    """Top-to-bottom, then left-to-right; boxes whose vertical centres are within half a line height
    are treated as the same row."""
    def key(ln: OcrLine) -> tuple[float, float]:
        h = max(1.0, ln.bbox[3] - ln.bbox[1])
        return (round(((ln.bbox[1] + ln.bbox[3]) / 2) / (h / 2)), ln.bbox[0])
    return sorted(lines, key=key)


_O_IN_NUMBER = re.compile(r"(?<=[\d/.,:\-])[oO](?=[\d/.,])|(?<=\d)[oO]")


def fix_ocr_value(text: str) -> str:
    """Letter o/O read inside a number -> digit 0 ('8o1,43' -> '801,43'). OCR text only; the raw line is
    kept for provenance by the caller."""
    return _O_IN_NUMBER.sub("0", text)


def page_images(page: Any) -> list[Any]:
    """Decoded images embedded in one PDF page (pypdf + Pillow), with pixel limits."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS  # decompression-bomb guard (raises DecompressionBombError)
    out = []
    for i, img in enumerate(page.images):
        if i >= MAX_IMAGES_PER_PAGE:
            break
        pil = img.image if getattr(img, "image", None) is not None else Image.open(io.BytesIO(img.data))
        if pil.width * pil.height > MAX_IMAGE_PIXELS:
            raise ValueError("embedded image too large")
        out.append(pil)
    return out


def ocr_pages(reader: Any, page_numbers: list[int], engine: OcrEngine,
              budget_s: float | None = None) -> dict[int, list[OcrLine]]:
    """OCR the given 1-based pages; returns page -> lines in reading order. Raises OcrBudgetExceeded."""
    budget_s = OCR_TIME_BUDGET_S if budget_s is None else budget_s  # read at call time (configurable)
    start = time.monotonic()
    out: dict[int, list[OcrLine]] = {}
    for p in page_numbers[:MAX_OCR_PAGES]:
        lines: list[OcrLine] = []
        for image in page_images(reader.pages[p - 1]):
            lines += engine.recognize(image)
            if time.monotonic() - start > budget_s:
                raise OcrBudgetExceeded(f"OCR exceeded {budget_s:.0f} s")
        out[p] = reading_order(lines)
    return out
