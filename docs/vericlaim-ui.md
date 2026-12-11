# VeriClaim workbench

VeriClaim uses the visual language of a claim file. The claim reference and
disposition anchor each screen. The overview is a ledger, with a short row of
live counts that doubles as filters. The investigation view pairs the
assertion list with a reading pane for evidence, policy text, and provenance.
On mobile, the claim outcome, assertions, and source records follow the same
reading order in one column.

### Layout

```text
Desktop                                 Mobile
Navigation │ Claim ledger               Navigation
           │ Outcome / amount           Claim and outcome
           │ Assertions │ Linked record Processing facts
           │ History and audit          Assertions and evidence
```

The design review used the [official Anthropic frontend-design skill](https://github.com/anthropics/skills/tree/main/skills/frontend-design)
and [Frontend Craft](https://github.com/nattergabriel/frontend-craft) for typography,
alignment, keyboard controls, contrast, loading and empty states, and visual
patterns to remove. The first captures led to a shorter outcome panel and
deduplicated sources in the trace, which bring the evidence into view sooner.
The reviewed text and status token pairs ranged from 5.93:1 to 14.45:1.
The application uses text alongside status colors and keeps reduced motion
under the browser preference.

## Design tokens

| Role | Value |
| --- | --- |
| Text | Graphite `#202b32` |
| Secondary text | Slate `#526167` |
| Surface | White `#ffffff` |
| Workspace | Cool grey `#f4f6f6` |
| Divider | Grey `#d7dfdf` |
| Primary action and selection | Petrol `#245c60` |
| Status text | Green `#235a43`, amber `#765214`, red `#923e37` |

The app serves Source Sans 3 locally under the Open Font License. Table
numbers are tabular. Labels use sentence case. The spacing scale is 4, 8,
12, 16, 20, 24, 32, 40, and 48 px. Controls use a 6 px radius and panels
use 12 px. Dividers and changes in surface establish hierarchy without
shadows. Motion is limited to browser interaction feedback and respects
reduced-motion settings.

## API scope

- Counts and lists reflect the claims returned to the signed-in role. At the
  endpoint's 200-record cap, the UI identifies the view as a recent slice.
- The intake form supports the existing fields, including reported-by role,
  policy reference, incident, and estimate. References from visible claims
  are offered as suggestions. The API has no policy-catalog route or separate
  claimant name and vehicle identity fields.
- Staff see what their claim access permits. Submitters receive a generic
  review route. Only auditors and administrators see audit-chain verification.
- The evidence viewer uses the stored graph, excerpts, locators and hashes.
  The backend has no original-file retrieval route. Staff can choose a local
  copy and verify it against the recorded SHA-256. Administrators and auditors
  can also verify artifacts listed in the intake audit. Matched images and text
  can be previewed, and matched originals can be saved locally. PDF bytes
  stay outside the page renderer. Local verification does not upload files.
  When the stored evidence contains experimental raster detections, the
  viewer can overlay the recorded original-coordinate boxes on a hash-matched
  local PNG or JPEG; it hides boxes if browser dimensions disagree. The model
  name, method, scores and low-confidence status come from stored evidence.
  For a hash-matched PDF, a separately selected page image can be shown for
  comparison, but the page image is explicitly not verified against the PDF.
  OCR-derived fields and provenance are displayed when present. The snapshot
  does not retain a full OCR transcript or a vehicle-name field.
- Human decisions appear separately from automated assessments. The review
  form sends the current task version and selected evidence IDs. The server
  authorizes actions and validates citations.

## Browser integration tests

Run these checks against a **disposable demo database**. They submit an
additional synthetic claim and mutate the official human-review task to
exercise the real reviewer actions.

1. Start the clean stack and load the fixtures using the README. Verify the
   isolated database is empty before seeding the four official claims.
2. From `frontend/`, run `npx playwright install chromium` or set
   `VERICLAIM_CHROME_CHANNEL=chrome` to use a local Chrome installation.
3. Provide the generated demo credentials through the environment as
   `VERICLAIM_ADMIN_PASSWORD`, `VERICLAIM_AUDITOR_PASSWORD`,
   `VERICLAIM_REVIEWER_PASSWORD`, `VERICLAIM_INVESTIGATOR_PASSWORD`, and
   `VERICLAIM_SUBMITTER_PASSWORD`. Keep them out of Git and terminal history.
4. Run `npm run test:e2e`. Set `VERICLAIM_UI_URL` if the UI uses a
   non-default loopback port. Set `VERICLAIM_SCREENSHOTS_DIR` to capture
   the desktop and mobile states.

`npm test` covers display counts and role-dependent presentation without
starting the stack. `npm run build` runs TypeScript checks and builds
the static assets.
