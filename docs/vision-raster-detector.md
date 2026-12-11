# Raster damage-photo detector (EXPERIMENTAL, off by default)

**Status:** integrated behind a feature flag for evaluation and demonstration. **Not production-suitable.**
The default behaviour is unchanged: PNG/JPEG photos are recorded as `unsupported` and only the SVG drawings
are analysed (by the unchanged geometry analyser, `extractors/vision.py`).

## What it is

- **Model:** a third-party YOLO26s fine-tuned on VehiDE (`MEDBOUAYOUNE/...@84ab55cc`, `models/vehide_yolo26s.pt`,
  sha256 `15927588…0cdfb`), exported by us to ONNX with the one-to-many head in a disposable Colab VM.
  The pinned file is `vehide_yolo26s_o2m.onnx`, sha256 `1ba9eb619bebd965847d37a1f1ec67c9a187c2b77d443d85652b62dad79d6df3`.
- **Why this model:** it won a comparison against a published YOLO11n on the VehiDE held-out test
  (mAP50 0.496 vs 0.441, paired Δ +0.055 [+0.044, +0.068]): [training/vehide-detector-comparison.md](training/vehide-detector-comparison.md).
- **Code:** `app/vision/yolo_onnx.py` (shared adapter, also used by the benchmark harness), `app/vision/raster.py`
  (input validation, inference, evidence value), the `VisionExtractor` raster branch, the gateway validator
  `image_damage_detection`, and the risk rule `raster_findings`.

## How to enable

```bash
# the model file is NOT in Git; place it at the default path or point to it
export VERICLAIM_RASTER_DETECTOR=relu_yolo26s_o2m
export VERICLAIM_RASTER_MODEL_PATH=/path/to/vehide_yolo26s_o2m.onnx   # optional
```

Flags are read **once in the parent process** (`extractors/options.py`) and passed in each extraction job, because
sandboxed extractor children get a scrubbed environment. An unknown model id is refused at start-up.

## Safety properties (tested)

| Property | How | Test |
|---|---|---|
| Model hash verified before loading | file read once (no symlink, ≤ 200 MB), SHA-256 compared with `configs/raster-detector.yaml`, session built from the verified bytes; loaded before the sandbox lockdown | `test_model_with_wrong_hash_is_refused_before_loading`, `test_symlinked_model_is_refused`, `test_real_model_runs_in_the_extractor_sandbox_with_hash_pinning` |
| Missing/unloadable model | `MODEL_UNAVAILABLE` → `IMAGE_NOT_ANALYSED` → human review | `test_missing_model_is_model_unavailable_not_a_crash` |
| Input validation | declared type = real format, ≥ 64 px per side, ≤ 40 MP, ≤ 20 MB, full decode, EXIF orientation applied; otherwise `low_quality` and the model is not called | `test_invalid_photos_are_low_quality_and_never_reach_the_model`, `test_exif_orientation_is_applied_before_inference` |
| Output validation | shape, finite values, scores in [0,1], class list from metadata; violations raise `ModelError` → `EXTRACTION_FAILED` → review; the gateway re-validates every value (exact keys, known classes, boxes, hash) | `test_invalid_model_output_is_rejected_explicitly`, `test_gateway_refuses_malformed_detection_values` |
| Timeouts | the extractor deadline kills the child: `JOB_TIMEOUT` → review | `test_real_model_timeout_is_a_safe_job_timeout` |
| Recorded | boxes, damage types, scores, image size, thresholds, model id + SHA-256, licence and source (evidence details), extractor `vision-raster-detector@yolo-onnx-v1+<model>@<sha12>` in the provenance sidecar | `test_detections_are_recorded_with_…`, `test_detection_evidence_and_sidecar_carry_model_identity` |
| Supporting evidence only | the detector reports damage **types** (no zone, view, severity, cost). Rule `raster_findings`: clear damage (score ≥ 0.50) → no finding; damage only below 0.50 → `IMAGE_DAMAGE_UNCERTAIN`; nothing ≥ 0.25 → `NO_VISIBLE_DAMAGE`. Both are reliability findings with fraud weight 0: they send a coverage decision to **human review**, never to fraud review | `test_rules_confident_supports_…`, `test_uncertain_or_absent_damage_sends_an_automatic_coverage_decision_to_review` |
| Images never establish coverage, payout or fraud | the arbiter and validator never read image fields; over 24 generated claim settings × 5 detector outcomes, a photo leaves the decision unchanged or turns it into `undetermined` + `human_review` with no amount | `test_raster_detector_can_only_leave_unchanged_or_push_to_review`, `test_decision_modules_never_read_image_fields` |

**Image/document conflicts.** The detector does not localise damage on the car, so it cannot detect a zone
conflict; it never reports one (no false contradictions). Zone conflicts remain the job of the SVG analyser and of
the document/form rules. "Declared damage, no damage seen" is the `NO_VISIBLE_DAMAGE` review path.

**Operating points.** `detect` 0.25 and `confident` 0.50 were fixed before any evaluation and were **not** tuned on
the VehiDE test split. They are not validated operating points; choosing them properly needs a separate
validation set (e.g. 10 % of VehiDE train), never the test split.

**Cost.** About 1 s per photo in the sandbox on an Intel i7-9750H (model load + about 200 ms of inference at 2
threads).

## Measured limits

From the VehiDE held-out test (2,322 images, all damaged):
- About 20 % of damaged photos get no correct box at 0.25. Dent, tear and scratch have AP50 ≈ 0.30 and most of
  those boxes are missed. Such claims go to review, which is the intended safe failure.
- False alarms on **undamaged** cars, other cameras, night photos, non-car images are **not measured** (no such
  data in the test). A clear detection on a non-damaged photo would not change a decision (support only), but it
  would give a reviewer misleading support. Treat the detector output as a hint.
- Single source domain (VehiDE, Vietnamese insurance photos).

## Licence and data obligations (legal review needed before any production or network use)

- **AGPL-3.0.** The weights were trained with Ultralytics and carry `AGPL-3.0` in their metadata; the ONNX export
  is a derivative. Distributing the model, or letting users interact with it over a network, triggers AGPL
  obligations (offer the corresponding source of the covered work, keep the licence and notices). Our inference
  code does not import Ultralytics. Whether the obligations extend to the surrounding service has not been
  assessed. **Safe alternative in place:** the model is not committed, not served by default, and documented as
  research/demo only. Options for production: obtain a commercial Ultralytics licence, or retrain a detector on
  a non-AGPL stack (for example RF-DETR, Apache-2.0, for which `training/` already has a Colab kit).
- **VehiDE.** Listed on Kaggle as Apache-2.0, but the archive contains no licence file and the images are
  third-party car photos. We use the official validation split **for evaluation only**, keep it under the
  ignored `var/external/`, and never commit or redistribute images. The model card of the weights notes non-commercial
  photo sources; confirm the rights before any commercial use of the weights.
- **Attribution.** Sources, commits and licences of the model and of the benchmark reference are listed in
  [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). Used with the authors' permission.
- **Never commit:** the `.onnx`/`.pt` files, VehiDE images, or derived image sets.
