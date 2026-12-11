# Test results

Each result below names the exact code it was obtained on. A run is attributed to a commit only if it was executed
on that commit.

## 1. Verified run on the submitted commit

| Item | Value |
|---|---|
| Date | 11 December 2026, 01:14–01:18 UTC |
| Code | Commit `dba6a71` (`BRANCH_Admins7`, identical to `origin/BRANCH_Admins7`). The working tree differed from the commit only in documentation files; no application, test or configuration file was modified |
| Command | `make test`: official fixture SHA-256 check, then the full pytest suite including PostgreSQL integration tests, with coverage |
| Environment | macOS, Intel Core i7-9750H, Python 3.13.16, PostgreSQL 16 (Docker), ONNX Runtime 1.23.2, RapidOCR 3.10.1 installed, pinned YOLO26s ONNX file present under `var/` (so the real-model tests ran) |
| Result | **561 passed, 0 failed, 0 skipped** in 233.69 s |
| Coverage (`backend/app`) | **89 %**: 4,412 statements, 387 missed; 1,086 branches, 155 partial |
| Official fixtures | 13 files, all `OK` |

Without the optional model file or RapidOCR, the real-engine tests are skipped by design (binaries are not in Git).
Modules that run only in child processes are exercised by the isolation tests but are not counted by coverage (see
[known-limitations.md](known-limitations.md#measurement)).

## 2. Official synthetic claims

Command: `.venv/bin/python -m app.cli run-cases --claims data/synthetic-dataset/claims.json --out <dir>`
(the target behind `make demo`; isolated extractor and arbiter processes). Run on 11 December 2026 on commit
`dba6a71`, same machine.

| Claim | Decision | Route | Amount | Fraud risk (score) | Clauses | Validator | Latency |
|---|---|---|---|---|---|---|---|
| CLM-SYN-001 | covered | automatic | 1,550.00 EUR | low (0.0) | C-01, C-05 | passed | 760 ms |
| CLM-SYN-002 | undetermined | human_review | – | unknown (not scored) | C-03 | passed | 516 ms |
| CLM-SYN-003 | undetermined | fraud_review | – | high (0.8) | C-04, C-01 | passed | 734 ms |
| CLM-SYN-004 | not_covered | automatic | – | low (0.0) | C-02 | passed | 492 ms |

All four match `data/synthetic-dataset/expected-results.json`. Mean 626 ms, maximum 760 ms (n = 4; not a p95);
whole run 3.16 s wall clock. External API calls: 0. The run on 10 December (commit `1bba1d8`, used in the final
report) gave the same decisions, routes, risks and clauses, with latencies of 484–771 ms. The end-to-end tests in
section 1 re-check the four outcomes.

## 3. Focused evaluations

| Evaluation | Result | Details |
|---|---|---|
| Damage detector, VehiDE held-out split (2,322 images, 6,029 boxes) | YOLO26s mAP50 0.496 [0.480, 0.515]; YOLO11n 0.441 | [vehide-detector-comparison.md](training/vehide-detector-comparison.md) |
| OCR, 20 synthetic French estimates × 3 scan qualities | Amounts read correctly 20/20 at each quality | [ocr.md](ocr.md#6-evaluation-60-ocr-runs); `scripts/eval_ocr.py` |
| Idempotency race (6 threads) | 15/15 repeated passes after the fix; deterministic regression test added | `backend/tests/integration/` |

## 4. Historical development runs

Kept for traceability. They were run on earlier code and are not results of the submitted commit.

| Code | Result | Note |
|---|---|---|
| M1 milestone, 9 December | 194 passed, 86 % | Offline core |
| M2 checkpoint (`6fa7608`), 10 December | 301 passed, 88 % | Persistence, API, review |
| `5ff213e` | 348 passed, 88 % | Training kit added |
| After the four decision-engine fixes | 490 passed, 89 % | Before the detector and OCR work |
| `9d5fc34` in a clean worktree | 519 passed, 6 skipped, 88 % | No model file in the clean copy |
| Screenshot `10-automated-tests.png` | 542 passed, 7 skipped, 88 % | Real-model tests skipped in that environment |
| `8c517a1` | 559 passed, 89 % | Before the idempotency race test |
| `1bba1d8` + uncommitted frontend/API changes, 10 December | 561 passed, 0 skipped, 89 % (251.75 s) | Used in the first version of the final report |
