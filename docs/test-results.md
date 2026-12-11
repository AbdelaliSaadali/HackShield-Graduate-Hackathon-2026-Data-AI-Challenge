# Verified test results

## Final run (used in the report)

| Item | Value |
|---|---|
| Date | 10 December 2026 |
| Command | `make test` (official fixture SHA-256 check, then the full pytest suite incl. PostgreSQL integration tests, with coverage) |
| Code | Branch `BRANCH_Admins7`, HEAD `1bba1d8` plus the uncommitted working-tree changes present at that time (frontend/API work) |
| Environment | macOS, Intel Core i7-9750H, Python 3.13.16, PostgreSQL 16 in Docker, ONNX Runtime 1.23.2, RapidOCR 3.10.1 installed, YOLO26s ONNX file present under `var/` |
| Result | **561 passed, 0 failed, 0 skipped** in 251.75 s |
| Coverage (`backend/app`) | **89 %**: 4,412 statements, 387 missed; 1,086 branches, 155 partial |
| Official fixtures | 13 files, all `OK` |

The 9 extractor and arbiter modules that run only in child processes are exercised by the isolation tests but are not
counted by coverage (see `docs/known-limitations.md`).

## Official cases (`python -m app.cli run-cases`, isolated processes, same day)

| Claim | Decision | Route | Amount | Fraud risk (score) | Clauses | Validator | Latency |
|---|---|---|---|---|---|---|---|
| CLM-SYN-001 | covered | automatic | 1,550.00 EUR | low (0.0) | C-01, C-05 | passed | 771 ms |
| CLM-SYN-002 | undetermined | human_review | – | unknown (not scored) | C-03 | passed | 484 ms |
| CLM-SYN-003 | undetermined | fraud_review | – | high (0.8) | C-04, C-01 | passed | 733 ms |
| CLM-SYN-004 | not_covered | automatic | – | low (0.0) | C-02 | passed | 490 ms |

Mean 620 ms, max 771 ms (n = 4; not a p95). The full CLI run took 2.98 to 3.54 s over three runs. External API calls: 0.

## Earlier runs (superseded, listed so they are not confused with the final run)

| Run | Result | Why it differs |
|---|---|---|
| Before the community-reuse round (commit `5ff213e`) | 348 passed, 88 % | Earlier code |
| After the four decision-engine fixes | 490 passed, 89 % | Before the detector/OCR work |
| After the detector integration | 542 passed, 89 % | Before the OCR real-engine tests |
| Screenshot `10-automated-tests.png` | 542 passed, 7 skipped, 88 % | Captured in an environment where the real-model tests were skipped |
| Commit `9d5fc34` tested in a clean worktree | 519 passed, 6 skipped, 88 % | No model file in the clean copy (by design: binaries stay out of Git) |
| Commit `8c517a1` | 559 passed, 89 % | Before the idempotency race test was added |

## Focused evaluations

- Detector comparison (VehiDE held-out, 2,322 images, 6,029 boxes): `docs/training/vehide-detector-comparison.md`.
- OCR (60 sandboxed runs on 20 synthetic French estimates): `docs/ocr-fallback.md`; reproduce with
  `.venv/bin/python scripts/eval_ocr.py`.
- Idempotency race: 15/15 passes of the 6-thread race test after the fix; deterministic regression test added.
