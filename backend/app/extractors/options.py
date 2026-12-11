"""Feature flags for extractors, resolved in the PARENT process and passed to each job explicitly.

Isolated extractor children run with a scrubbed environment (runner._child_env), so a flag read from
`os.environ` inside an extractor would silently be OFF in production while ON in in-process tests.
Every optional extractor capability is therefore resolved here, once, and shipped in the job.

Flags (all OFF by default):
    VERICLAIM_RASTER_DETECTOR=<model id in configs/raster-detector.yaml>   PNG/JPEG damage detector
    VERICLAIM_RASTER_MODEL_PATH=<path to the pinned .onnx>                 optional path override
    VERICLAIM_OCR_ENGINE=rapidocr                                           OCR for text-less PDF pages
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from ..paths import CONFIG_DIR, REPO_ROOT

RASTER_FLAG, RASTER_PATH, OCR_FLAG = "VERICLAIM_RASTER_DETECTOR", "VERICLAIM_RASTER_MODEL_PATH", "VERICLAIM_OCR_ENGINE"
OCR_ENGINES = ("rapidocr",)


class OptionsError(ValueError):
    """A flag names something that does not exist: refuse to start rather than silently run without it."""


def _env(env: dict[str, str] | None) -> dict[str, str]:
    from ..settings import _dotenv

    return {**_dotenv(REPO_ROOT / ".env"), **os.environ, **(env or {})}


def raster_options(model_id: str, path: str | None = None) -> dict[str, Any]:
    cfg = yaml.safe_load((CONFIG_DIR / "raster-detector.yaml").read_text(encoding="utf-8"))
    model = cfg["models"].get(model_id)
    if model is None:
        raise OptionsError(f"{RASTER_FLAG}={model_id!r} is not in configs/raster-detector.yaml")
    p = Path(path) if path else REPO_ROOT / model["default_path"]
    return {"model_id": model_id, "path": str(p.resolve()), "sha256": model["sha256"],
            "classes": list(model["classes"]), "license": model["license"], "source": model["source"],
            "thresholds": dict(cfg["thresholds"]), "limits": dict(cfg["limits"])}


def load_extractor_options(env: dict[str, str] | None = None) -> dict[str, dict[str, Any]]:
    """extractor name -> constructor keyword arguments. Empty dicts = default (flags off)."""
    e = _env(env)
    out: dict[str, dict[str, Any]] = {"vision": {}, "document": {}}
    model_id = e.get(RASTER_FLAG, "").strip()
    if model_id:
        out["vision"]["raster"] = raster_options(model_id, e.get(RASTER_PATH, "").strip() or None)
    engine = e.get(OCR_FLAG, "").strip().lower()
    if engine:
        if engine not in OCR_ENGINES:
            raise OptionsError(f"{OCR_FLAG}={engine!r} is not one of {OCR_ENGINES}")
        out["document"]["ocr_engine"] = engine
    return out
