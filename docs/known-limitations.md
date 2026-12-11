# Known limitations

Status of the final prototype on branch `BRANCH_Admins7`. VeriClaim is a research prototype on synthetic data; it is
not suitable for production use without the work listed in [progress.md](progress.md#5-future-production-work).

## Evidence extraction

| Area | Limitation |
|---|---|
| **Default image path: SVG only** | Damage drawings are analysed from their vector geometry. Text inside an SVG is removed and never read. A drawing reports `side` or `front_or_rear` only: front and rear cannot be told apart without reading text. "No visible damage" is a reliability finding, never a fraud signal (ADR-0002, amendment 1). With the raster detector off, PNG/JPEG photos are recorded as `unsupported`. |
| **Raster detector (experimental, off by default)** | YOLO26s on ONNX Runtime, trained on one dataset (VehiDE, single source domain). mAP50 0.496 on 2,322 held-out images; dent, tear and scratch have AP50 of about 0.30, and about 20 % of damaged photos get no correct box at the 0.25 threshold. Every test image shows damage, so false alarms on undamaged vehicles, other cameras or night photos are not measured. The detector reports damage types only (no zone, severity or cost). Thresholds (0.25 report, 0.50 confident) were fixed before evaluation and are not validated operating points. Its output is supporting evidence: uncertain or absent detections send a coverage decision to human review. AGPL-3.0 model; research and demonstration use only. See [vision-raster-detector.md](vision-raster-detector.md). |
| **OCR (experimental, off by default)** | RapidOCR runs only on PDF pages without a usable text layer. Evaluated on 20 synthetic, cleanly typeset French estimates at three scan qualities (60 runs). Handwriting, stamps, tables and photographed paper are untested. Dates in `dd-mm-yyyy` form are not parsed. OCR confidence stayed high on some misread text, so confidence alone cannot detect an OCR error. On the coverage path an OCR-read document blocks automatic settlement and the claim goes to human review. See [ocr.md](ocr.md). |
| **Language coverage** | Event types and damage zones are matched with French and English keyword lists, with negation handled within three tokens. Paraphrases outside the lists are missed; the claim then goes to review when required facts are missing. |
| **Audio** | No audio extractor. |

## Decision and risk

| Area | Limitation |
|---|---|
| **Fraud-score calibration** | The fraud score is a heuristic triage index (noisy-or of hand-set weights in `configs/fraud-rules.yaml`), not a probability. No labelled fraud data exists, so thresholds are uncalibrated. The score orders review priority and never refuses a claim. |
| **Clause selection** | Applicability is rule-based (a trusted YAML mapping of clauses to incident types). BM25 ranks are recorded for transparency only. The mapping is hand-written and needs business review. |
| **Evaluation size** | Four official synthetic claims form an acceptance test. Adversarial and generalisation tests extend it, but no held-out set of realistic claims exists to measure decision accuracy or the review rate. |
| **Latency** | About 0.5–0.8 s per claim from four cases on one development machine, mostly process start-up. Not a p95. |

## Platform and security

| Area | Limitation |
|---|---|
| **Isolation** | Extractors and the arbiter run in child processes with `python -I`, a scrubbed environment, resource limits and a Python audit hook. Audit hooks can be bypassed by native code; production needs containers or seccomp with no-network namespaces. |
| **Database** | The development role owns the schema and could drop the append-only triggers. Production needs a migration role separate from a runtime role without DDL rights, and an off-site (WORM) copy of the audit-chain head. The chain is tamper-evident, not tamper-proof. |
| **Backup and recovery** | Recovery procedures are documented but no restore has been tested. No encryption at rest. |
| **Artifact storage** | Local filesystem stand-in for object storage. A file written before a failed transaction stays on disk unreferenced; there is no garbage collector. |
| **Authentication** | Local accounts with opaque bearer tokens. No SSO/OIDC, MFA, password reset or token refresh. TLS is expected from a reverse proxy; development servers bind to 127.0.0.1. |
| **Rate limiting** | In-process, so correct for a single API replica only. |
| **Secrets** | Local `.env` (mode 600, ignored by Git). No secret manager. |
| **Worker** | One job at a time per process; scale by adding processes (tested with concurrent workers). Dead-lettered jobs create a review task but no alert. |
| **File scanning** | Type, structure and active-content checks only; no antivirus engine. |

## User interface

The workbench (React, `frontend/`) covers claim submission, the claims overview, the decision trace, the evidence
register, review tasks, history and audit. Its scope and known gaps are in [vericlaim-ui.md](vericlaim-ui.md). The
evidence graph's source-line resolver is display-only.

## Measurement

Code that runs only inside child processes (`sandbox.py`, `extractors/worker.py`, `decision/arbiter_entry.py`) shows
0 % in the coverage report, but the isolation tests exercise it.
