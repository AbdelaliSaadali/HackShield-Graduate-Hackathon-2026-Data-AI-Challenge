# ADR-0002: Materiality of contradictions

Status: **provisionally approved** by the team (2026-12-09). Does not change any MUST of the [design specification V6.1](../architecture/design-specification-v6.1.md).

## Context
CLM-SYN-004 (engine failure, policy without collision coverage) is expected `not_covered / automatic / low`,
yet its attached estimate predates the incident and disagrees with the declared amount. A rule
"any contradiction ⇒ review" would contradict the official expectation; a rule "ignore it" would hide
evidence. We need a general rule, not a case exception.

## Decision
A contradiction affects the decision when it is relevant to coverage, eligibility, fraud risk or evidence
reliability **for the rule that actually decides the claim**.

1. The deciding path is derived from the trusted clause rules and the declared incident type only:
   `exclusion` (an exclusion clause applies), `coverage` (a coverage clause applies) or `unmapped`.
2. Each path has declared inputs (`risk/materiality.py::PATH_INPUTS`). A contradiction is **material** if any
   contested fact is an input of the deciding path; reliability findings on inputs are **ambiguous**; otherwise
   **non_material**. On the `unmapped` path everything is material.
3. `submission_integrity` (prompt-injection / instruction text) is an input of **every** path, so
   manipulation attempts are never non-material.
4. Non-material issues are **never hidden**: they stay in `consistency.issues` (prefixed `[non-material]`),
   in `fraud.signals`, in `issue_details` with a written `materiality_reason`, in the decision
   (`NON_MATERIAL_ISSUES_RECORDED`) and in the audit trace. They do not add to the triage score.
5. The validator independently re-checks that an exclusion is not contradicted by the description
   (`exclusion_contradicted_by_description`) and that covered decisions have no date/amount contradiction.

## Evidence that it generalizes
`backend/tests/generalization/test_adr0002_generalization.py` (23 generated claims, no official IDs):
exclusion with no/consistent/contradicting estimate → `not_covered` with issues recorded; exclusion whose
description asserts a collision → `fraud_review`; injection on the exclusion path → not automatic; the same
contradictions on the coverage path → material, never paid; unmapped types → everything material; outcome
independent of claim ID.

## Risks
The path-input table is a policy decision owned by the business; changing it requires review. A wrongly
declared incident type is only caught when the description contradicts it.

## Amendment 1 (2026-12-10, M2): image evidence

Approved conditions for CLM-SYN-002: *treat the absence of visible damage as insufficient visual evidence, not
proof of fraud; CLM-SYN-002 must remain undetermined / human_review / fraud risk unknown, citing C-03; preserve all
observations and contradictions in the evidence and audit trail.*

Damage drawings are now analysed (B-11, `extractors/vision.py`, geometry only; `<title>`, `<desc>` and text are
removed and never read). Rules in `risk/rules.py::image_findings`:

| Finding | Category | Fraud weight | Materiality |
|---|---|---|---|
| `NO_VISIBLE_DAMAGE`: the image shows no damage marking | **reliability** (insufficient visual evidence) | 0.00 | `ambiguous` on the coverage path, `non_material` on the exclusion path; never a contradiction |
| `IMAGE_DAMAGE_LOCATION_CONFLICT`: damage clearly visible on a view that matches neither the declared nor the estimated zones | contradiction | 0.20 | `material` on the coverage path |
| `IMAGE_NOT_ANALYSED`: raster photo or unreadable SVG | reliability | 0.00 | – |

`image_damage_observation` is an input of the coverage path. A reliability finding on it can send a claim to
review but never to payment, and never counts as fraud. CLM-SYN-002 (one image, no estimate) stays
`undetermined / human_review / unknown / C-03`. The `NO_VISIBLE_DAMAGE` observation is stored in the snapshot, in
`issue_details` and in the audit trail. The other three official cases are unchanged. Tests:
`tests/e2e/test_official_cases.py::test_clm002_no_visible_damage_is_insufficient_evidence_not_fraud` and four
generated image cases in `tests/generalization/`.
