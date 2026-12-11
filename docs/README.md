# Documentation map

Start with the [project README](../README.md). This page lists every maintained document by topic.

## 1. Architecture

| Document | Content |
|---|---|
| [architecture/README.md](architecture/README.md) | Implemented architecture: diagrams, components, boundaries, failure behaviour |
| [architecture/design-specification-v6.1.md](architecture/design-specification-v6.1.md) | V6.1 design contract (requirements written before implementation; not a status) |
| [`ARCHITECTURE.md`](../ARCHITECTURE.md) | Organiser's starter reference architecture (French) |
| [progress.md](progress.md) | Implementation status: tested, experimental, not implemented, future work |

## 2. Installation and development

| Document | Content |
|---|---|
| [README: Installation](../README.md#installation) | Requirements and `make` targets |
| [vericlaim-ui.md](vericlaim-ui.md) | Workbench design, scope and browser tests |
| [COLLABORATION.md](../COLLABORATION.md) | Fork and branch workflow, pre-commit checks |

## 3. API and database

| Document | Content |
|---|---|
| [api.md](api.md) | Routes, roles, error codes |
| [api/openapi.json](api/openapi.json) | Machine-readable contract (`make openapi`) |
| [database-schema.md](database-schema.md) | Tables, append-only triggers |
| [ADR-0003](adr/0003-persistence-api-auth.md) | Persistence, API and authentication decisions |

## 4. Security and governance

| Document | Content |
|---|---|
| [architecture/README.md §4.2](architecture/README.md#42-dependencies-boundaries-and-failure-behaviour) | Security boundary of each component |
| [ADR-0002](adr/0002-materiality-of-contradictions.md) | When a contradiction is material |
| [known-limitations.md](known-limitations.md) | Isolation, database, backup and authentication limits |
| [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) | Third-party code, model, dataset and font terms |

## 5. OCR and computer vision

| Document | Content |
|---|---|
| [ocr.md](ocr.md) | Optional OCR for scanned PDFs: illustrated pipeline, safeguards, 60-run evaluation |
| [vision-raster-detector.md](vision-raster-detector.md) | Optional YOLO26s damage detector: integration, thresholds, licence |
| [training/vehide-detector-comparison.md](training/vehide-detector-comparison.md) | Benchmark of two detectors on VehiDE |
| [training/colab-rfdetr.md](training/colab-rfdetr.md) | RF-DETR training kit (training not completed) |
| [ADR-0004](adr/0004-damage-model-training-and-inference.md) | Damage-model training and inference decision |

## 6. Evaluation and testing

| Document | Content |
|---|---|
| [test-results.md](test-results.md) | Verified run on the submitted commit; historical runs |
| [`EVALUATION.md`](../EVALUATION.md), [`RESULTS_EXPECTATIONS.md`](../RESULTS_EXPECTATIONS.md) | Organiser's evaluation rules |

## 7. Demonstration

| Document | Content |
|---|---|
| [demo-runbook.md](demo-runbook.md) | 10-minute script for the four official claims |
| [walkthrough.md](walkthrough.md) | Annotated screenshots of every screen |

## 8. Architecture decision records

[0001 stack](adr/0001-implementation-stack.md) · [0002 materiality](adr/0002-materiality-of-contradictions.md) ·
[0003 persistence, API, auth](adr/0003-persistence-api-auth.md) · [0004 damage model](adr/0004-damage-model-training-and-inference.md)

## 9. Final report

[report/VeriClaim_Final_Report.pdf](report/VeriClaim_Final_Report.pdf) (source:
[VeriClaim_Final_Report.md](report/VeriClaim_Final_Report.md)). Rebuild with `python3 docs/report/build_report.py`
(needs the `markdown` package and Google Chrome). The report's image sources stay local and are not in Git.

## 10. Organiser starter documents

Unchanged files from the starter kit, kept at the repository root: [BRIEF.md](../BRIEF.md),
[SUBMISSION.md](../SUBMISSION.md), [EVALUATION.md](../EVALUATION.md), [EVALUATOR_GUIDE.md](../EVALUATOR_GUIDE.md),
[RESULTS_EXPECTATIONS.md](../RESULTS_EXPECTATIONS.md), [DATASETS.md](../DATASETS.md),
[ARCHITECTURE.md](../ARCHITECTURE.md). (`COLLABORATION.md` was replaced with the fork workflow.)

## 11. Historical references

[archive/](archive/README.md): development plans from 9–10 December 2026, superseded by the documents above.
