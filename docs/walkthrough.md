# Application walkthrough

Screenshots of the VeriClaim workbench running locally (10 December 2026, 1440 × 900 viewport). All claims,
policies and documents are synthetic. Each image shows the upper part of the screen; the
[final report](report/VeriClaim_Final_Report.pdf) has the full captures. To reproduce, follow the
[demo runbook](demo-runbook.md).

## Contents

1. [Claims overview and intake](#1-claims-overview-and-intake)
2. [The four official claims](#2-the-four-official-claims)
3. [Traceability](#3-traceability)
4. [Human review and audit](#4-human-review-and-audit)
5. [OCR extraction (experimental)](#5-ocr-extraction-experimental)
6. [Image damage detection (experimental)](#6-image-damage-detection-experimental)

## 1. Claims overview and intake

![Claims overview](assets/screenshots/claims-overview.png)

*Claims overview. Each row shows the decision, route and status stored by the worker; nothing is seeded. This is the
starting screen for staff roles.*

![New claim form](assets/screenshots/new-claim.png)

*New-claim form. The claimant enters the incident and uploads files. The form calls the same API as any client, so
it cannot bypass intake validation.*

## 2. The four official claims

| Claim | Decision | Route | Why |
|---|---|---|---|
| CLM-SYN-001 | covered, €1,550 | automatic | Policy in force, collision covered (C-01), repair total €1,850 minus deductible €300 (C-05) |
| CLM-SYN-002 | undetermined | human review | Required repair evidence missing (C-03); fraud risk not scored |
| CLM-SYN-003 | undetermined | fraud review | Material contradictions on the incident date and the amount (C-04) |
| CLM-SYN-004 | not covered | automatic | Mechanical failure excluded (C-02) |

![CLM-SYN-001 covered](assets/screenshots/claim-001-covered.png)

*CLM-SYN-001: covered, automatic. The explanation cites evidence and clauses for each step of the amount
calculation; the validator re-checked citations and arithmetic.*

![CLM-SYN-002 human review](assets/screenshots/claim-002-human-review.png)

*CLM-SYN-002: undetermined, human review. The decision trace shows the missing repair amount under the evidence
requirement. Missing evidence is never treated as a fraud signal.*

![CLM-SYN-003 fraud review](assets/screenshots/claim-003-fraud-review.png)

*CLM-SYN-003: undetermined, fraud review. The trace starts from the material contradiction on the incident date.*

![CLM-SYN-004 not covered](assets/screenshots/claim-004-not-covered.png)

*CLM-SYN-004: not covered, automatic. The explanation cites the excluded event type and clause C-02. Discrepancies
in the estimate are kept in the record as non-material.*

## 3. Traceability

![Evidence graph](assets/screenshots/evidence-graph.png)

*Decision trace for CLM-SYN-001. Each assertion (policy bound, date in period, event type, coverage, repair amount,
deductible, eligible amount) links to its evidence and to the source record with its SHA-256.*

![Fraud explanation](assets/screenshots/fraud-explanation.png)

*CLM-SYN-003 explanation. Each material contradiction is linked to its evidence. The screen states that the risk
indicators support an investigation and are not proof of fraud.*

## 4. Human review and audit

![Review workspace](assets/screenshots/review-workspace.png)

*Review workspace for CLM-SYN-002: the open task, the missing evidence and the reliability findings that caused the
referral.*

![Reviewer action](assets/screenshots/reviewer-action.png)

*A user with the reviewer role requests a repair estimate. The action is a new record; the automated decision is
not modified.*

![Audit history](assets/screenshots/audit-history.png)

*Audit view for the same claim. The hash chain verifies, and the information request appears with its actor, time
and payload. Audit events can only be appended.*

## 5. OCR extraction (experimental)

Enabled with `VERICLAIM_OCR_ENGINE=rapidocr`. The input is a synthetic, image-only PDF repair estimate.

![OCR claim summary](assets/screenshots/ocr-claim-summary.png)

*Claim CLM-AI-OCR-001. The document facts in the evidence register come from OCR. The claim was not decided
automatically: the rules found a material contradiction (C-04) and routed it to fraud review.*

![OCR extracted facts](assets/screenshots/ocr-extracted-facts.png)

*Source document and an OCR fact. The uploaded file's SHA-256 matches the intake record; the date fact carries its
confidence, the locator `page=1;line=4;ocr`, the extractor version and the `ocr_text` quality flag.*

Measured accuracy on 20 synthetic estimates at three scan qualities: [OCR documentation](ocr.md).

## 6. Image damage detection (experimental)

Enabled with `VERICLAIM_RASTER_DETECTOR=relu_yolo26s_o2m`. The photograph used in this test comes from the VehiDE
dataset; it is not reproduced here because its redistribution rights are not verified.

![Image detection claim](assets/screenshots/image-detection-claim.png)

*Claim CLM-AI-VEH-004. The detector result ("Image damage detection", 30 %) is recorded in the evidence register.
The claim is undetermined and routed to human review: required repair evidence is missing, and a photograph alone
cannot establish coverage.*

![Detector comparison](assets/screenshots/detector-comparison-chart.png)

*Detector comparison on 2,322 held-out VehiDE images. (a) Overall metrics; (b) AP50 per damage class. The selected
YOLO26s is strong on broken glass and missing parts and weak on scratches, tears and dents (AP50 about 0.30).
Source: [detector comparison](training/vehide-detector-comparison.md).*
