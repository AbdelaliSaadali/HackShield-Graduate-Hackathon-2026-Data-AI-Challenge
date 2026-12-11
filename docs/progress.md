# Implementation status

Final status of VeriClaim on branch `BRANCH_Admins7` (commit `dba6a71`, 11 December 2026). This page replaces the
milestone tracker used during development; the original milestone plans are in [archive/](archive/README.md).

Status values:

- **Tested:** implemented and covered by automated backend tests that pass in the [verified run](test-results.md)
  (`make test`). Frontend tests are run separately.
- **Experimental:** implemented and tested, but disabled by default behind a feature flag.
- **Not implemented:** specified in the [design specification](architecture/design-specification-v6.1.md) but not built.

## 1. Implemented and tested

| Capability | Main code | Tests |
|---|---|---|
| Official fixtures pinned by SHA-256 | `contracts/official-fixtures.sha256`, `make verify-fixtures` | Run before every `make test` |
| Domain contracts and official EvidenceStore schema | `domain/`, `evidence/snapshot.py` | `tests/contracts/` |
| Intake validation (magic-byte typing, size limits, SVG/PDF active-content rejection) | `intake/validate.py` | `tests/security/` |
| Form, TXT/PDF and SVG extractors in isolated child processes | `extractors/`, `sandbox.py` | `tests/unit/`, `tests/security/` |
| Prompt-injection filter on document text | `extractors/text_safety.py` | `tests/security/`, `tests/generalization/` |
| Evidence Gateway and provenance sidecar | `evidence/gateway.py`, `evidence/provenance.py` | `tests/unit/test_gateway.py` |
| Pinned policy registry and clause selection | `policy/` | `tests/unit/test_policy.py` |
| Consistency rules, materiality (ADR-0002), heuristic fraud score | `risk/` | `tests/unit/test_risk.py`, `tests/generalization/` |
| Blind arbiter in a separate process | `decision/arbiter.py` | `tests/security/test_blind_arbiter.py` |
| Independent validator (L0–L3, route safety) | `decision/validator.py` | `tests/security/test_validator_rejections.py` |
| Fixed pipeline and CLI | `orchestration/pipeline.py`, `cli.py` | `tests/e2e/` (four official cases) |
| PostgreSQL persistence with append-only triggers | `storage/`, `migrations/` | `tests/integration/test_db_guarantees.py` |
| Durable job worker (leases, fencing, retries, dead letter) | `services/jobs.py`, `worker.py` | `tests/integration/test_jobs.py` |
| HTTP API (18 routes), authentication, five roles, idempotency, rate limits | `api/`, `auth/` | `tests/integration/test_api_*.py` |
| Human review (queues, overrides, segregation of duties) | `services/review.py` | `tests/integration/test_review.py` |
| Hash-chained audit log | `storage/audit.py` | `tests/integration/` |
| Evidence graph and audit kit | `reporting/` | `tests/unit/test_evidence_graph.py`, `tests/unit/test_audit_kit.py` |
| Reviewer workbench (React) | `frontend/src/` | `frontend/tests/`: unit tests and Playwright browser tests, run separately from `make test` (see [vericlaim-ui.md](vericlaim-ui.md#browser-integration-tests)) |
| Adversarial and generalisation suite | – | `tests/generalization/` |

## 2. Experimental (feature-flagged, off by default)

| Capability | Flag | Evidence of testing |
|---|---|---|
| OCR for image-only PDF pages (RapidOCR 3.x) | `VERICLAIM_OCR_ENGINE=rapidocr` | Real engine in the real sandbox; 60-run evaluation ([ocr.md](ocr.md)) |
| Raster damage detector (YOLO26s ONNX) | `VERICLAIM_RASTER_DETECTOR=relu_yolo26s_o2m` | Hash pinning, input/output validation, timeout and review-only behaviour tested; benchmark on 2,322 VehiDE images ([vision-raster-detector.md](vision-raster-detector.md)) |

## 3. Tooling delivered but not run to completion

| Item | Status |
|---|---|
| RF-DETR training kit for Google Colab (`training/`, notebook) | The Mac-side modules are unit-tested (`tests/training/`). **The Colab training run was not performed, so no RF-DETR model exists.** See [training/colab-rfdetr.md](training/colab-rfdetr.md) |
| `make eval` (held-out evaluation, backlog item B-15) | Placeholder target; no sealed held-out claim set was built |

## 4. Not implemented

Audio extraction; output letter generation; S3-compatible object storage; OIDC and MFA; malware scanning;
encryption at rest; OS-level sandboxing; separate database roles; tested backups. See the
[architecture comparison](architecture/README.md#7-specification-items-not-implemented).

## 5. Future production work

1. Licence-clean damage detector (for example the RF-DETR kit, Apache-2.0), with operating points chosen on a
   validation split and false alarms measured on undamaged vehicles.
2. Fraud-score calibration on labelled data.
3. A sealed held-out set of realistic claims to measure decision accuracy and review rate.
4. OCR evaluation on photographed, handwritten and tabular documents.
5. Production hardening: identity provider with MFA, object storage with encryption, malware scanning, container
   sandboxing, least-privilege database roles, off-site audit anchoring, tested backups, shared rate limiting.

Details of each limitation: [known-limitations.md](known-limitations.md).
