"""Re-export of the shared YOLO ONNX adapter, which lives in the backend package so that the benchmark
harness (training/compare_detectors.py) and the feature-flagged raster extractor run the SAME code.

    backend/app/vision/yolo_onnx.py  <- single source of truth
"""

from app.vision.yolo_onnx import (  # noqa: F401
    CLASS_ALIASES,
    MAX_CANDIDATES,
    MAX_DETECTIONS,
    PAD_VALUE,
    VEHIDE_CLASSES,
    Detection,
    Letterbox,
    ModelError,
    YoloOnnx,
    decode,
    letterbox,
    nms,
    sha256_file,
    validate_output,
)
