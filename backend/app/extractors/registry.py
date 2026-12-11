"""Name -> extractor class. Future modalities (vision, audio, OCR) register here behind feature flags."""

from __future__ import annotations

from .document import DocumentExtractor
from .form import FormExtractor
from .vision import VisionExtractor

EXTRACTORS = {
    "form": FormExtractor,
    "document": DocumentExtractor,
    "vision": VisionExtractor,
}

# role -> extractor name; roles without an enabled extractor are recorded as `not_analyzed`.
ROLE_EXTRACTOR: dict[str, str] = {
    "claim_form": "form",
    "repair_document": "document",
    "damage_photo": "vision",  # SVG fixtures by geometry; raster photos reported as unsupported (CV is P1)
}

DISABLED_ROLES: dict[str, str] = {
    "audio_statement": "audio extractor disabled (AUDIO_ENABLED=false; P2)",
}
