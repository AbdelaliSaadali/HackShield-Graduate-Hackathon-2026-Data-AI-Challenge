# Demo runbook: the four official claims

Duration: about 10 minutes. Everything runs locally; no network service is used.

## 0. Prepare (once, before the demo)
```bash
make setup && make frontend-setup      # Python venv and frontend dependencies
make dev                               # PostgreSQL + migrations + API + worker + UI (keep running)
# second terminal:
make seed-synthetic                    # demo users, one per role; passwords printed once, save them
make demo-claims                       # submits CLM-SYN-001..004 over HTTP (enter the demo-submitter password)
```
Open http://127.0.0.1:5173. Fallback without the UI: `make demo` runs the four claims offline and writes
`results/cases/<id>/{decision,evidence-store,provenance,trace}.json`.

## 1. Claims overview (log in as `demo-admin` or `demo-auditor`)
Show the four claims with their decision and route. Point out that each one was processed by the worker, not seeded.

## 2. CLM-SYN-001: covered, automatic, €1,550
Open the claim. Follow the eligible-amount assertion to the repair estimate (cited line) and the deductible clause.
Open the evidence graph: decision → rules → evidence → artifact SHA-256. Message: the amount is computed from cited
facts, and a separate validator re-checked the citations and the arithmetic.

## 3. CLM-SYN-002: undetermined, human review (log in as `demo-reviewer`)
Show the missing repair evidence and clause C-03. Fraud risk is "unknown" (not scored): missing evidence is never treated as fraud. Claim the review
task and record an information request; show the new audit event.

## 4. CLM-SYN-003: undetermined, fraud review (log in as `demo-investigator`)
Show the material date and amount contradictions, each linked to its evidence. Message: these are risk indicators for
an investigator, not an accusation, and nothing is refused automatically.

## 5. CLM-SYN-004: not covered, automatic
Show exclusion C-02 and its cited facts. The estimate discrepancies are kept in the record as non-material; an
exclusion is a coverage outcome, not a fraud signal.

## 6. Claimant view (log in as `demo-submitter`)
The claimant sees the outcome but not the fraud triage, citations or internal payloads.

## 7. Optional: experimental image and OCR capability
Restart with `VERICLAIM_RASTER_DETECTOR=relu_yolo26s_o2m` (pinned model file must exist under `var/external/models/`)
and submit a claim with a PNG/JPEG photo. Detections are recorded with model identity and scores; any uncertain or
missing detection sends the claim to review, never to an automatic decision. Same for `VERICLAIM_OCR_ENGINE=rapidocr`
with an image-only PDF estimate (`docs/report/assets/screenshots/13-synthetic-repair-scan.pdf`). Do not show VehiDE
photographs outside the team: their redistribution rights are not verified.

## 8. Tamper demo (terminal)
```bash
.venv/bin/python -m app.cli reject-demo --claims data/synthetic-dataset/claims.json
```
The independent validator rejects decisions with forged citations, wrong amounts or unsafe routes.
