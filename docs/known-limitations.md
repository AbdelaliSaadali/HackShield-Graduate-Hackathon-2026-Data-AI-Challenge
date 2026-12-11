# Known limitations (M2)

- **Images: SVG only.** Damage drawings are analysed from their vector geometry (saturated-red marking vs vehicle
  outline). Raster photos (PNG/JPEG) are recorded as `unsupported`. A trained damage model is P1. The view is
  only `side` vs `front_or_rear`: a drawing cannot tell front from rear without reading its text, which we refuse
  to do. "No visible damage" is a reliability finding, never fraud (ADR-0002 amendment 1). Audio is disabled.
- **Sandbox is process-level.** Audit hooks + rlimits + `-I` + scrubbed env. CPython audit hooks can be
  bypassed by native code; production needs containers/seccomp/no-network namespaces.
- **Database role:** the dev database user owns the schema, so it could drop the append-only triggers.
  Production needs a migration role separate from a runtime role without DDL rights, plus WORM/off-site copies of
  the audit chain head. The chain is tamper-evident, not tamper-proof.
- **Rate limiting is in-process** (one API replica). Several replicas need a shared store (e.g. Redis).
- **Orphan objects:** a file written to the object store before a failed transaction stays on disk unreferenced.
  No garbage collector yet.
- **Auth:** local username/password with opaque tokens. No SSO/OIDC, MFA, password reset or token refresh. TLS is
  expected from a reverse proxy; the dev server listens on 127.0.0.1 only.
- **Secrets** are in a local `.env` (mode 600, gitignored). No secret manager.
- **Worker** runs one job at a time per process. Scaling means more processes (tested with concurrent workers).
  There are no metrics or alerting on dead-lettered jobs beyond the review task each one creates.
- **No UI.** The reviewer workflow is API-only (`/docs` gives an interactive client).
- **Fraud score is a heuristic triage index** (noisy-or of configured weights), not a calibrated
  probability; `confidence_status` is `heuristic`. Thresholds are uncalibrated (4 dev cases only).
- **Retrieval:** applicability is rule-based (trusted YAML mapping of clauses); BM25 is recorded for
  recall measurement only. The contract-to-rule mapping is hand-written and must be reviewed by business.
- **Language coverage:** keyword lexicons (FR/EN) for event types and zones; negation within 3 tokens.
  Paraphrases outside the lexicon are missed (results then go to review, never to payment, only when
  required facts are missing).
- **Latency** numbers come from 4 cases on one dev machine (~0.5 s each, mostly process start-up); not a p95.
- **Coverage:** code that only runs inside child processes (`sandbox.py`, `extractors/worker.py`,
  `decision/arbiter_entry.py`) shows 0% in the coverage report but is exercised by the isolation tests.

## M3 community-reuse round (2026-12-10)

- OCR fallback (`VERICLAIM_OCR_ENGINE=rapidocr`, off by default): real RapidOCR tested in the real sandbox on 60
  synthetic, cleanly typeset French scans only (no added error over the text layer); real photos of paper,
  handwriting and tables are unmeasured. `dd-mm-yyyy` dates are reported missing. OCR-read documents always go to
  human review.
- Raster detector (`VERICLAIM_RASTER_DETECTOR`, off by default): reLU YOLO26s, mAP50 0.496 on VehiDE held-out test;
  dent/tear/scratch AP50 is about 0.30 and every test image is damaged, so false alarms on clean cars are unmeasured.
  AGPL-3.0 and VehiDE non-commercial: research only. Its output is review-only evidence. With the flag off,
  PNG/JPEG photos are reported `unsupported`; SVG drawings are analysed as before.
- The evidence-graph source-line resolver is display-only and not yet wired to the API's object store.
