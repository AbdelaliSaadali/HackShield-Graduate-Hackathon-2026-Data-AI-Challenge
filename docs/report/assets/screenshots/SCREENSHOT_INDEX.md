# VeriClaim report evidence index

Captured 10 December 2026 from the locally running application with a 1440 × 900 browser viewport at 2× scale. The four official synthetic claims were submitted to the local application; the overview also includes four previously existing synthetic claims. Figures 12, 14 and 16 are explanatory renderings of documented project results, not application screenshots or new benchmark runs. Full-page application captures are tall; use at readable scale or split across report pages.

| File | Content and provenance | Recommended placement |
|---|---|---|
| [01-claims-overview.png](01-claims-overview.png) | Live claims overview; includes four official synthetic claims and four earlier synthetic claims. | Main report |
| [02-new-claim.png](02-new-claim.png) | Live new-claim form and upload controls. | Appendix |
| [03-claim-001-covered.png](03-claim-001-covered.png) | CLM-SYN-001, covered, automatic, €1,550, evidence and policy clauses. | Main report |
| [04-claim-002-human-review.png](04-claim-002-human-review.png) | CLM-SYN-002, undetermined and human review; missing repair evidence. | Appendix |
| [05-claim-003-fraud-review.png](05-claim-003-fraud-review.png) | CLM-SYN-003, undetermined and fraud review, material contradictions and policy clauses. | Main report |
| [06-claim-004-not-covered.png](06-claim-004-not-covered.png) | CLM-SYN-004, automatic exclusion and evidence trace. | Appendix |
| [07-review-workspace.png](07-review-workspace.png) | Live review queue and task details. The submitting administrator cannot review their own submission; no reviewer action is shown. | Appendix |
| [07-review-action.png](07-review-action.png) | Isolated synthetic claim: authorized reviewer requested a repair estimate; actual recorded history. | Appendix |
| [08-review-audit.png](08-review-audit.png) | Verified audit chain and actual information-request event for the same synthetic review. | Appendix |
| [08-evidence-graph.png](08-evidence-graph.png) | Live decision trace for CLM-SYN-001, evidence, source references and integrity metadata. Audit history is not shown. | Main report |
| [09-security-tests.png](09-security-tests.png) | Browser rendering of actual verbose pytest output: 83 passed, covering validation, tampering, isolation and evidence graph. API authorization tests are not individually shown. | Appendix |
| [10-automated-tests.png](10-automated-tests.png) | Browser rendering of the final `make test` output: 542 passed, 7 skipped, no failures, 88% coverage, Python 3.13.16. | Appendix |
| [11-vehicle-damage-detection.png](11-vehicle-damage-detection.png) | Isolated app, actual YOLO26s output for VehiDE COCO image 2223, tear scores 0.3041 and 0.2563. 204 × 153 source is low resolution; both below 0.50 confident threshold. [Inference record](11-vehicle-detection-evidence.json). **Internal review only: photo redistribution rights not verified.** | Hold for rights clearance |
| [12-yolo-comparison.png](12-yolo-comparison.png) | Designed table transcribed from `docs/training/vehide-detector-comparison.md`; latency excludes JPEG decoding. Raw comparison JSON SHA-256: `2959cd71f524e5e82321477647894118a5415b1addc045fd1f1ade35a17deab6`. | Appendix |
| [13-ocr-extraction.png](13-ocr-extraction.png) | Isolated app: RapidOCR 3.10.1 on an image-only synthetic French PDF; source PDF hash verified, selected page-image preview is not independently verified by the UI. Actual OCR evidence displays amount, date, reference and repair zone. [OCR record](13-ocr-evidence.json); [synthetic source PDF](13-synthetic-repair-scan.pdf). | Appendix |
| [14-claim-processing-workflow.png](14-claim-processing-workflow.png) | Original operational explanation based on the implemented pipeline and architecture documentation; not an application screenshot. | Main report |
| [15-fraud-explanation.png](15-fraud-explanation.png) | Live CLM-SYN-003 explanation and heuristic signals; indicators are not proof of fraud. | Appendix |
| [16-evaluation-limitations.png](16-evaluation-limitations.png) | Designed summary from detector comparison, OCR evaluation and limitations documentation; not a new benchmark. | Main report or appendix |

## Missing or incomplete evidence

- **09 security tests:** the capture shows 83 focused security and evidence tests, but does not individually show API authorization tests. The full suite includes API security integration tests.
- **11 vehicle damage detection:** captured from actual model output with an intact 204 × 153 VehiDE image; model boxes have low confidence. The original image is not copied here. Do not embed or redistribute the capture externally until the rights holder and photo permissions are verified.
- **13 OCR extraction:** the screenshot shows the original page preview and actual structured OCR evidence. The backend does not preserve the full OCR transcript as claim evidence or promote a vehicle-name field; full separately recorded OCR lines (including the recognized vehicle line) are in `13-ocr-evidence.json`. The page image is explicitly labeled as not hash verified by the UI.
- **07/08 review:** the separate `07-review-action.png` and `08-review-audit.png` show the recorded request for information and its audit event. The earlier 07 and 08 files remain unchanged.

## Dataset inspection

The inspected samples were selected using the local COCO annotations in `var/external/vehide/test_coco/_annotations.coco.json`; original images come from the team's Kaggle VehiDE validation extraction. The following files are review candidates only and have **not** been copied into this folder or included in screenshots:

| Local evaluation image | Original validation filename | Annotated category |
|---|---|---|
| `0cc69aa6374ae3b3.jpg` | `22102020_083530image493065.jpg` | broken lamp |
| `93c79e85fd124199.jpg` | `31012020_155741image765618.jpg` | missing part |
| `82d81439efffdaf8.jpg` | `06012020_150118image105488.jpg` | dent |
| `e62fdc47b900a80d.jpg` | `03012020_164414image176239.jpg` | scratch |
| `f032d60f327da42a.jpg` | `05102020_140346image423390.jpg` | broken glass |

The project reports that Kaggle lists Apache-2.0 but the archive has no included license and the underlying third-party photo rights are unclear; independently confirm permission and remove or avoid identifying material before any external use. Do not infer coverage or fraud from an image alone.

PNG files are ignored by the repository's existing `*.png` rule; no files were committed or pushed. The original dataset and default feature flags were not changed.

## New detector image and rights

The detector demonstration uses local VehiDE test image `1f8a7eabea09f162.jpg` (COCO image ID 2223, annotated `tear`), original validation name `Thumbnailz1694878963926_af44ed80b2db18d994df638306edec09.jpg`. Its bytes are PNG despite the `.jpg` filename; the upload uses a `.png` filename without altering those bytes. Input SHA-256 is `1f8a7eabea09f16281d2ef230a2f6c89a6fe9c0e0f93a2dfbbb9853cab67cf53`. No visible registration or identifying overlay was found in this image. The source image is low resolution and includes a hand.

The [Kaggle listing](https://www.kaggle.com/datasets/hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection) is the source identified by the project. The [published VehiDE discussion](https://www.tandfonline.com/doi/pdf/10.1080/24751839.2024.2367387) describes Flickr and Shutterstock image licensing. Those statements do not establish redistribution rights for this particular photograph; the project report advises against redistribution. Treat screenshot 11 as internal-only until rights are cleared. No dataset or model binary is copied into this directory.

## Use in the final report (`docs/report/VeriClaim_Final_Report.pdf`, version 2.1)

Every screenshot in this folder is used except `12-yolo-comparison.png`. Tall captures are split into sequential crops (blank-row cuts, 120 px
overlap) in `docs/report/assets/figures/`; targeted crops and report-only figures are in `derived/`. Originals are
unchanged; nothing is stretched (print copies are scaled proportionally at build time only).

| Report figure | Source |
|---|---|
| 1, 2, 5 | Final diagrams (root `ChatGPT Image … PM-1/2/3.png`) → `figures/arch-functional.png`, `arch-secure-v6.png`, `workflow.png` |
| 3, 4 | Earlier iterations (`Architecture technique de VeriClaim concaténée.png`, `Architecture sécurisée de VeriClaim V6.png`), captioned with the controls they show that are not implemented |
| 6 | `14-claim-processing-workflow.png` → `derived/14-claim-processing-workflow-card.png` |
| 7, 8 | `01-claims-overview.png`, `02-new-claim.png` |
| 9(a)(b) | `07-review-workspace.png` |
| 10 | `derived/ocr-lines-overlay.png`: `13-synthetic-repair-scan.pdf` page with the recorded OCR lines of `13-ocr-evidence.json` (`make_figures.py`) |
| 11, 12(a)(b) | `13-ocr-extraction.png` → `derived/13-ocr-summary.png`, `13-ocr-document.png`, `13-ocr-amount-zone.png` |
| 13, 14 | `11-vehicle-damage-detection.png` → `derived/11-detection-summary.png`, `11-detection-analysis.png` |
| 15 | `derived/yolo-detection-panel.png`: hash-verified input, recorded detections (`11-vehicle-detection-evidence.json`) and VehiDE annotation (`make_figures.py`); no new inference |
| 16–21 | `derived/yolo-example-1…6.png`: pinned detector run through the production extractor path on six VehiDE held-out photos (`make_figures.py`; records in `derived/yolo-examples.json`) |
| 22 | `derived/yolo-comparison-chart.png` (`make_charts.py`, figures from `docs/training/vehide-detector-comparison.md`). `12-yolo-comparison.png` is no longer used: its labels name other teams |
| 23(a)(b) | `08-evidence-graph.png` |
| 24(a)(b) | `15-fraud-explanation.png` |
| 25, 26(a)(b) | `10-automated-tests.png`, `09-security-tests.png` |
| 27–30 | `03`, `04`, `05`, `06` official claims (2, 2, 3 and 2 parts) |
| 31, 32 | `07-review-action.png`, `08-review-audit.png` |
| 33 | `16-evaluation-limitations.png` → `derived/16-evaluation-limitations-card.png` |

Figures 13–21 show VehiDE photographs (inspector stamp areas blurred in 16–21). They are included at the team's request; redistribution rights for that photo
are still unverified, as noted in the report (Section 17).
