# Progress tracker

States: `not_started`, `in_progress`, `implemented`, `tested`, `blocked`. A row reaches `tested` only with a command and a captured result.

| Backlog | Requirement / tests | Owner | State | Test command | Result | Blocker |
|---|---|---|---|---|---|---|
| Plan | – | agent | implemented (approved) | – | `docs/plan/00-initial-assessment.md` | – |
| B-01 skeleton + fixtures | FR-10 | A | tested | `make test` | fixtures sha256-pinned; `make setup` 21 s, .venv 101 MB | – |
| B-02 domain contracts | FR-03, CT-001 | B | tested | pytest backend/tests/contracts | official schema CT-001/002/020 pass | – |
| B-03 form extractor | FR-01, FR-02 | C | tested | pytest backend/tests/unit/test_extractors.py | pass | – |
| B-04 TXT/PDF extractor | FR-02, CT-013/014 | C | tested | pytest backend/tests/unit/test_extractors.py backend/tests/security | pass (pypdf, injection lines quarantined) | – |
| B-05 evidence gateway | FR-03, CT-002/003/020/022 | B | tested | pytest backend/tests/unit/test_gateway.py | pass | – |
| B-06 policy registry/retrieval | FR-04, CT-007/019 | D | tested | pytest backend/tests/unit/test_policy.py | pass | – |
| B-07 consistency/fraud | FR-05, CT-009..012 | B | tested | pytest backend/tests/unit/test_risk.py backend/tests/generalization | pass; ADR-0002 provisional | – |
| B-08 blind arbiter | FR-06, CT-004 | D | tested | pytest backend/tests/security/test_blind_arbiter.py | pass (static + runtime CT-004) | – |
| B-09 independent validator | FR-07, CT-005/006/008/019 | E | tested | pytest backend/tests/security/test_validator_rejections.py | pass (21 attack cases) | – |
| B-10 pipeline + CLI | FR-08, FR-10, FR-11, CT-021/023 | A | tested | `make demo`; pytest backend/tests/e2e | 4/4 official cases match; ~0.5 s/case | – |
| B-11 SVG image extractor | FR-02, FR-12 | C | tested | pytest backend/tests/unit/test_vision.py backend/tests/e2e | SVG geometry analysis in the sandbox; text never read; ADR-0002 amendment 1 | raster CV is P1 |
| B-12 Postgres/intake/jobs | FR-09, CT-016/017/024 | A | tested | pytest backend/tests/integration/test_jobs.py backend/tests/integration/test_db_guarantees.py | leases, fencing, retries, dead letter, append-only triggers, migration roundtrip | – |
| B-13 API/auth/RBAC | CT-015/018 | A/E | tested | pytest backend/tests/integration/test_api_security.py backend/tests/integration/test_api_claims.py | 17 paths; 401/404/role matrix; idempotency; live smoke run | – |
| B-14 review + audit | FR-13, CT-018 | A | tested | pytest backend/tests/integration/test_review.py | overrides appended, never overwrite; hash-chained audit verified | – |
| B-15 eval + held-out set | FR-11, FR-14 | E | not_started | – | – | – |
| B-17 damage-model training kit (M3.4) | FR-12, FR-14 | C/E | tested (Mac side) | `pytest backend/tests/training` | 47 pass: leakage-safe VehiDE prep, metrics (AP@50 = pycocotools rule), ONNX decoder, Mac ORT validator, evaluator, Drive mirror/resume, bundle import, notebook in sync; ADR-0004 | Colab run by the owner pending |
| B-16 security/release | CT-025/026 | E | in_progress | pytest backend/tests/security backend/tests/integration/test_api_security.py | API security suite passes; release hardening pending | – |

## M1 summary (2026-12-09)

`make test`: 194 passed, 0 failed, coverage 86% (line+branch). `make demo`: all four official cases match `expected-results.json`, all proposals pass the independent validator. Details: README.md, docs/known-limitations.md, docs/adr/.

## M2 summary (2026-12-10, branch `BRANCH_Admins7`, local only)

PostgreSQL persistence (Alembic `0001`, append-only triggers), FastAPI (17 paths, `docs/api.md`), bearer auth +
RBAC, ownership checks on every claim route, review queues with appended reviewer decisions, hash-chained audit
log, durable job worker (leases, fencing, bounded retries, dead letter), SVG vision extractor (B-11, ADR-0002
amendment 1). Results: see the M2 report at the end of this milestone; `make test`: 301 passed, 88% coverage. `backend/tests/integration/` has 74 tests: 73 need PostgreSQL and
1 (`test_m1_cli_still_works`) deliberately runs without it; `make test-offline` = 228 passed + 73 explicitly skipped.
(The 6fa7608 commit message says "74 PostgreSQL integration"; the correct figure is 73.) ADR-0003 records the design. Schema: `docs/database-schema.md`.

## M3.4 progress (2026-12-10, local only)

Colab training kit for RF-DETR on VehiDE: `training/` (6 tested modules + notebook generator),
`training/colab/vericlaim_rfdetr_vehide.ipynb`, guide `docs/training/colab-rfdetr.md`, ADR-0004. The Mac `[vision]`
extra (onnxruntime 1.23.2, numpy 2.3.5, Pillow 13.0.0) is in `make setup`: +169 MB, no torch. `make import-model`
validates a Colab bundle on this Mac. Not yet done: the actual Colab run (owner), then M3.1–M3.3 backend
integration with the trained model.
