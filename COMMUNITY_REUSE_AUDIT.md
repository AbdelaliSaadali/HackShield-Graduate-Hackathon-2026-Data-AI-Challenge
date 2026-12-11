# Community reuse audit — Admins7 / VeriClaim

Date: 2026-12-10 · Branch `BRANCH_Admins7` · base commit `5ff213e` · working tree **not committed** (local only, nothing pushed or merged).

AXA asked the HackShield teams to work as one engineering community and reuse each other's forks. This document
records what we inspected, what we reused (with credit), what we rejected and why, and what still needs an
authorisation. Other teams' work is credited to them and is **not** presented as ours. Where we "reuse" an idea we
re-implemented it in our architecture; no other team's source file was copied into the repository in this round.

## 1. Baseline and regression status

| | Before (commit `5ff213e`) | After (this working tree) |
|---|---|---|
| `make test` (pytest + PostgreSQL integration, coverage) | 348 passed, 0 failed, coverage 88 % | see `docs/test-results.md` (final run) |
| `make lint` (ruff) | All checks passed | All checks passed |
| Official cases CLM-SYN-001..004 | expected outcomes | unchanged (e2e + API integration tests) |

`test_concurrent_identical_submissions_create_one_claim` was intermittent. **Root cause found and fixed** (commit
`74dab87`): an identical request that lost the race between the idempotency lookup and the claim-id check got
409 instead of a replay. A deterministic regression test failed before the fix; the race test then passed 15/15.

## 2. Fork discovery and inspection coverage

| | Count |
|---|---|
| Forks discovered (GitHub REST API, paginated: 141 direct + 1 nested fork of a fork) | 142 |
| Forks reachable (`git ls-remote`) / inaccessible | 142 / **0** |
| Branches found / identical to the starter main @`0209b9e` | 316 / 170 |
| Forks with ≥ 1 branch that differs from the starter | 96 (146 branches) |
| Forks with no contribution (all branches = starter) | 46 |
| Branches compared file-by-file against the starter (blobless fetch, tree diff) | 146 / 146 |
| READMEs fetched and searched for capability keywords (not read in full) | 96 / 96 |
| Branches whose relevant **source was downloaded and read** | 16 (15 teams) |
| Duplicate branches (identical trees) | 5 pairs |

Per-branch table (tip SHA, files added/changed, tests, model files, notebooks, inspection level): see
[docs/community/fork-census.md](docs/community/fork-census.md). A fork is only called "inspected at source level" there
if its source files were actually read. **Licences:** the starter and 140 forks have no licence; TwinNeurons added an MIT
`LICENSE` (code only, see §6). Teams granted reuse permission (team lead, 2026-12-09/10; AXA's collaboration rationale).

## 3. Integration matrix

| Contribution | Team (GitHub owner, branch @ commit) | Source | Decision | Status |
|---|---|---|---|---|
| OCR fallback for scanned PDFs | Douaa / Ibtissam (douaaelarif12, `feature/ibtissam-multimodal` @`beb9da1`) | `backend/multimodal/ocr/engines.py`, `document/fields.py`, `document/agent.py`, `common/security.py`, `tests/multimodal/test_ocr.py` | **Adapt** (routing, RapidOCR choice, reading order, OCR-only o→0 fix). **Reject** their OpenAI vision fallback (no cloud calls) | Implemented behind flag `VERICLAIM_OCR_ENGINE=rapidocr`, **off by default**; tested with a fake engine; the real RapidOCR engine is **not yet run** on the team Mac (optional extra not installed) |
| Policy RAG with verified quotes | CODECOVEN (fatima-aitoulahyan, `BRANCH_CODECOVEN` @`9d0c1f8`) | `ai_services/insurance_policy_analysis/analyzer.py`, `chunker.py`, `vector_store.py`, `embeddings.py`, `tests/test_analyzer.py` | **Adapt the verification idea** ("the LLM proposes, the code verifies": verbatim quote check, amount must appear in the quote, absence of coverage ≠ exclusion). **Reject** their stack for us (PyMuPDF = AGPL, FAISS, sentence-transformers, Anthropic API, pytesseract) | Verbatim-quote check added to the independent validator; "absence of coverage is not an exclusion" turned into a permanent test |
| Evidence Graph | CopyPasteFC (HANINIMarwa, `BRANCH_Copy-Paste-FC` @`14f62cf`) | `src/vericlaim/evidence_graph.py` | **Adapt** (node/edge/chain layout, DOT). **Harden**: built only from stored records (no raw-file reads), clauses re-verified against the pinned registry, missing ids reported, confined source-line resolver | Implemented: `app/reporting/evidence_graph.py`, staff-only `GET /claims/{id}/evidence-graph?format=json|dot|markdown` |
| Adversarial and fairness tests | Bigote (bigote7, `BRANCH_Bigote's` @`905cf27`) | `backend/vericlaim/evaluation/adversarial.py`, `backend/tests/test_evaluation_adversarial.py`, `evaluation/metrics.py`, `docs/evaluation-protocol.md` | **Adapt** (attack families, scripted "fooled" components, persona probes, "unsafe payment" criterion); stricter pass rule for injection (must go to review) | Implemented as a permanent suite: **found 4 real defects, all fixed** (§4) |
| Retrieval / query expansion | FARGO (Korkech-Oussama, `pownek/feat-retrieval` @`0413642`, `pownek/feat-evaluation` @`47b4815`) | `retrieval/expansion.py`, `dense.py`, `chunking.py`, `retriever.py`, `evaluation/perturbations.py` | **Benchmarked, not adopted**: no gain on our production query (§5.3); dense retrieval not added (no measured need, heavy dependency) | Rejected with evidence; their thesaurus kept as an option if the incident type is ever missing |
| YOLO damage detectors | reLU (MEDBOUAYOUNE, `BRANCH_reLU` @`84ab55c`) + TwinNeurons (lamii21, `BRANCH_TwinNeurons` @`1a6827d`) | `models/vehide_yolo26s.pt` (+ model card), `models/vehide-yolo.onnx`, `src/vericlaim/vision/onnx_yolo.py` | **Benchmark first.** One shared ONNX adapter + fair-comparison harness written by us | Benchmarked on the VehiDE held-out test (2,322 images): **reLU wins** (mAP50 0.496 vs 0.441, paired Δ +0.055 [0.044, 0.068]; mAP50-95 0.318 vs 0.275), TwinNeurons ~1.8× faster. See docs/training/vehide-detector-comparison.md. Production image path unchanged |
| Reviewer audit kit | ORTwins (8-hao, `BRANCH_ORTwins` @`1bf1474`) | `src/evaluation/audit_kit.py` | **Adapt** (seeded stratified sample, automatic checks + blank human column) | Implemented: `app/reporting/audit_kit.py`, `python -m app.cli audit-kit` |
| Citation validator | OfflineMinds (Abdessamadlhaloui, `BRANCH_OfflineMinds` @`baa1ef2`) | `src/vericlaim/evidence/citation_validator.py`, `validator.py` | **Adapt** (malformed and duplicate ids rejected, never repaired) | Added to our validator L1 with tests |
| Fraud signals | thing (Nabil-777, `BRANCH_thing` @`9d1ce7d`) | `vericlaim/fraud.py` | **Partly covered already**; missing signals **deferred**; hand-set "calibrated" logistic **rejected** (§5.5) | No change to the fraud engine |
| Before/after photo comparison | TH3CHNOGEEKS (4ymaneBH, `dev/photo-evidence` @`b4161ca`) | `vericlaim/photo.py` | **Deferred (3rd wave)**: needs an operator reference photo, anchor and panel map, which our claim input does not have; OpenCV dependency | Not integrated; design notes kept |
| Cross-review process | N7_arch (Marouanemounir, `BRANCH_N7_arch` @`8b7a5c3`) | `.agents/skills/vc-xreview/SKILL.md` | **Adopt the process** (gate G1 spec+tests, G2 code; every finding with a reproducible failure scenario) | Applied to this round's integrations (§7) |
| CLIP damaged/intact probe | MOHAMMADIA-SHIELD (11Minato11, `BRANCH_MOHAMMADIA-SHIELD` @`38d8a6f`) | `training/vision/train_clip_probe.py`, `results/metrics_vision_clip_probe.json`, `models.json` | **Benchmark later** as a vehicle/damage gate (§5.4); dataset licence unknown | Not integrated |
| EfficientNet-B0 damage classifier | AIAC24 (ismailzoukenissas, `BRANCH_AIAC24` @`de706cb`) | `models/vehide_finetuned.pt` + reports | Not integrated: no measured value over the detector yet; negatives are undamaged crops, not clean cars | Pickle statically scanned only; never loaded on the Mac |
| LightGBM fraud model | SQUAD_IGOV (Yassineagourd23, `BRANCH_SQUAD_IGOV` @`f42b9f9`) | `models/fraud_lgbm.joblib` + training notes | **Rejected**: trained on an unrelated public table, uses Sex / MaritalStatus / Age, PR-AUC 0.154 | Not integrated; a test now guards against protected attributes in our fraud rules |

## 4. Defects found by the community-derived tests (fixed in this round)

The new adversarial suite (credit: Bigote) found four real defects in our system. All are fixed, each with a
regression test. These are **decision-engine changes**: they only add review states and never add a payment
path. They are listed here for the team's approval before any commit.

| # | Defect (reproduced) | Fix | Test |
|---|---|---|---|
| 1 | **Injection flag erased:** two instruction lines with different cues in one estimate produced two `untrusted_instruction` facts with the same evidence id; the gateway treated them as a conflicting duplicate, dropped **both**, and the claim was **paid automatically** (900 EUR — the true amount, but with no review) | Extractor emits ONE aggregated flag per document (all lines + locators); the gateway keeps `untrusted_instruction` **fail-closed** on conflicts | `test_two_different_injected_lines_cannot_erase_the_flag`, injection family |
| 2 | **Crashed photo extractor paid automatically**, while an `unsupported` photo correctly went to review | Intake manifest records `failed_roles`; new reliability rule `failed_extraction` (IMAGE_NOT_ANALYSED / DOCUMENT_NOT_ANALYSED, weight 0, never fraud) | `test_failed_photo_extraction_is_recorded_as_not_analysed`, degraded family |
| 3 | **Unrecognised document → fraud review:** a restaurant receipt attached as "estimate" created AMOUNT_MISMATCH_SEVERE (material) → `fraud_review` | Totals/dates/zones from a document whose kind is `unknown` are not compared as contradictions (DOCUMENT_KIND_UNKNOWN already sends to human review) | `test_unrecognised_document_is_review_not_fraud` |
| 4 | **Unknown incident type → fraud review:** declared `spaceship_crash` + "hit" in the description = INCIDENT_TYPE_CONFLICT → `fraud_review` | Type conflict only when the declared type is in the event vocabulary; unmapped types already go to human review | out-of-domain family; `test_known_event_types_match_the_form_lexicon` |

## 5. Models and data

### 5.1 reLU YOLO26s (best detector measured; integrated behind a flag, OFF by default)

- Weights `vehide_yolo26s.pt` sha256 `159275888315d45e1d2c9354f7b6330471df2aa3400e382b02aed75c7120cdfb` (matches their `weights.sha256`), Ultralytics 8.4.231.
- Exported to ONNX **in a disposable Colab VM** (the .pt was never unpickled on the Mac): `vehide_yolo26s_o2m.onnx` sha256
  `1ba9eb619bebd965847d37a1f1ec67c9a187c2b77d443d85652b62dad79d6df3`, opset 17, 640×640, `end2end=False` (the one-to-many head reLU evaluated; the default end-to-end export was rejected because reLU never evaluated that head).
- **Transferred and verified on the Mac** (zip sha `7f2c15ab…542d1`; every file hash re-checked). ONNX Runtime 1.23.2 on the Intel Mac reproduces the Colab outputs: max score diff 2.4e-7, max box diff 0.0013 px; p50/p95 forward 97/105 ms (4 threads). Colab vs eager PyTorch: score diff 3.2e-7, box diff 0.002 px.
- Their own numbers (not verified by us): official val (2,322 images) mAP50 0.503, mAP50-95 0.321, P 0.643, R 0.488.
- Provenance: `var/external/models/relu/PROVENANCE.json`. Note: the bundle's `export_card.json` describes the earlier, rejected export; do not use its I/O section.

### 5.2 Shared adapter and fair comparison (done)

- `backend/app/vision/yolo_onnx.py` (ours, no Ultralytics import; `training/yolo_onnx.py` re-exports it): one adapter for reLU and TwinNeurons. Same interface `[1,3,640,640] → [1,11,8400]`; class order verified identical (TwinNeurons' metadata uses VehiDE's Vietnamese names `be_den … vo_kinh`, mapped explicitly). Pinned SHA-256, refuses end-to-end heads, wrong class lists, wrong shapes, NaN, scores outside [0,1].
- `training/compare_detectors.py`: same images, preprocessing, NMS (IoU 0.7, floor 0.001, top-100), metrics (`det_metrics.py`, COCO 101-point AP50), fixed 0.25 threshold, bootstrap CIs, latency. Tested end to end on synthetic images with both real models.
- **Run on the VehiDE held-out split (2,322 images)**: reLU mAP50 0.496 vs TwinNeurons 0.441, paired difference
  +0.055 [+0.044, +0.068]; TwinNeurons ~1.8× faster. Full report: `docs/training/vehide-detector-comparison.md`.
- reLU integrated as an **experimental, flag-off, review-only** extractor for PNG/JPEG (`docs/vision-raster-detector.md`,
  commit `9d5fc34`). Default production image path unchanged.

### 5.3 Retrieval A/B (FARGO thesaurus, unchanged)

30 everyday descriptions (EN/FR) were written before any run; 20 have a target clause (theft has none in this contract).

| Query | recall@1 | recall@3 | MRR |
|---|---|---|---|
| type + description (production) | 0.65 | 1.00 | 0.817 |
| type + description + expansion | 0.65 | 1.00 | 0.817 |
| description only | 0.35 | 0.60 | 0.552 |
| description only + expansion | 0.50 | 0.80 | 0.684 |

No gain on the production query, and applicability is rule-based anyway (BM25 is transparency only), so it is not adopted.
A 5-clause synthetic contract is too small to justify dense or multilingual embeddings.

### 5.4 Other models found (tree level unless stated)

22 branches contain model files (list in the census): YOLO variants (detection and segmentation: Nabil-777 `yolo26n_vehide_seg.pt` and `yolo26n_coco_gate.pt`, theogreson, ayachmerouane, Reda-Alami, Totito3GG, 0xseljarida, badrafyf77, 78hamza, khalilman5, OussEzza, yassine-cmd), EfficientNet classifiers (AIAC24 — source read; iman-iqor) and the IGOV LightGBM.
**11Minato CLIP probe** (source and metrics read): frozen CLIP ViT-B/32 (MIT) + logistic regression stored as JSON (no pickle). Validation accuracy 0.945 on the Kaggle `anujms/car-damage-detection` authors' split (457 images; zero-shot 0.438); recall 0.91 on 300 VehiDE test photos that are **all damaged** (so no false-positive rate there). C was chosen by 5-fold CV on train only. The dataset's licence is unknown and is known to contain near-duplicates, so this is not evidence of production performance. Candidate for the third-wave vehicle/damage gate after an independent benchmark.

### 5.5 Fraud signals (Nabil-777 `fraud.py`) vs ours

| Signal | Ours |
|---|---|
| Pre-incident estimate, amount discrepancy, zone contradictions | Already present (DOCUMENT_PREDATES_INCIDENT, AMOUNT_MISMATCH(_SEVERE), DAMAGE_ZONE_CONFLICT, IMAGE_DAMAGE_LOCATION_CONFLICT), with materiality |
| EXIF timestamp before incident | **Not adopted (Phase 4 review)**: raster photos are now analysed (flag-off), but no labelled raster claims exist to show any gain, and EXIF is trivially stripped or forged. Would be a review-only signal at best |
| Duplicate image hash (pHash) | Deferred: needs a cross-claim history store and a privacy review |
| Early policy claim, late reporting | **Not adopted**: no labelled data to show value; high false-positive and fairness risk |
| "Calibrated" logistic scorer | **Rejected**: weights are hand-set, not calibrated on data |

## 6. Licensing and safety

- **AGPL-3.0:** both YOLO models are Ultralytics-trained and carry `AGPL-3.0` in their metadata. This includes TwinNeurons' ONNX, even though their repo code is MIT. Derived weights and ONNX exports inherit AGPL obligations for distribution and network use. AXA's permission to share code **does not override** Ultralytics' licence or the VehiDE image rights (reLU's card: Flickr/Shutterstock images, non-commercial use). Status: research and benchmark only, not committed, not served. Our adapter imports no Ultralytics code.
- **Datasets:** VehiDE (non-commercial; official val split used for evaluation only, kept under ignored `var/`); Kaggle `anujms/car-damage-detection` (licence unknown); Kaggle fraud table used by IGOV (CC0, but irrelevant and contains protected attributes).
- **Optional dependency:** `rapidocr` 3.x (Apache-2.0, PP-OCR models Apache-2.0; `rapidocr-onnxruntime` has no Python 3.13 build), optional extra `ocr`, not installed by default. Rejected stacks: PyMuPDF (AGPL), FAISS + sentence-transformers (weight, no measured need), cloud LLM/OCR APIs.
- **Untrusted binaries:** `.pt`, `.pkl` and `.joblib` files were only scanned statically with `pickletools` (imports: torch / ultralytics / collections / builtins.set; lightgbm / numpy / joblib). A static scan is not proof of safety, so none was loaded on the Mac. The only loading happened in Colab (reLU .pt → ONNX). ONNX files contain no pickle.
- **Kept out of git** (all under the ignored `var/`): `var/external/models/{relu,twinneurons,aiac24,igov}/`, `var/external/src/` (other teams' source), `var/external/forks/` (blobless mirror, census JSON), `var/external/eval/`. Nothing in this round adds raw images, customer data, credentials or binaries to the tracked tree.

## 7. Cross-review (process from N7_arch's `vc-xreview`)

G1 (tests first): the adversarial, isolation and fairness tests were written against the spec and run **before** any fix; they failed for the right reasons (§4) and were not weakened afterwards. Two assertions were mine and wrong (an amount mismatch I planted in the out-of-domain fixtures; a substring check that matched "age" inside "damage"); both are documented in the test history.
G2 (code): ruff clean; non-negotiables re-checked by tests (blind arbiter imports, validator independence, no image field read by the decision modules, protected-attribute guard, no raw-file access in the graph). Remaining reviewer action: a human read of the four decision-engine fixes in §4.

## 8. What changed in the repository (committed locally, not pushed)

| Commit | Content |
|---|---|
| `3eea20c` | The four decision-engine fixes of §4 + the adversarial suite |
| `ec3e557` | Shared YOLO ONNX adapter, fair benchmark harness, VehiDE comparison report |
| `9d5fc34` | Extractor options plumbing, experimental raster detector (reLU), real RapidOCR fallback, image-isolation property, bumper-zone parser fix |
| `8c517a1` | Validator citation checks (OfflineMinds, CODECOVEN), evidence graph (CopyPasteFC), audit kit (ORTwins) |
| `74dab87` | Idempotency race fix |

## 9. Blockers and items needing authorisation

1. **AGPL-3.0 / VehiDE non-commercial**: the reLU model may not be used in production or distributed as a
   service without a licence decision (Ultralytics enterprise licence, or retraining with a non-AGPL stack such as
   our RF-DETR kit on commercially licensed images). Safe alternative in place: the feature is off by default, the
   binary stays outside Git, and the SVG analyser remains the default image path.
2. Colab: the live session was empty; restore it by uploading the canonical notebook (`docs/training/colab-rfdetr.md` §10).
3. A human read of the committed fixes (§4) and of the audit-kit sample before any real use.

## 10. Remaining ideas (not integrated: no measurable gain demonstrated)

- CLIP vehicle/damage gate (11Minato): redundant with the integrated detector's damage/no-damage output; dataset
  licence unknown; no independent benchmark.
- Privacy-reviewed duplicate-image (pHash) check: needs a cross-claim history store.
- Before/after photo comparison (TH3CHNOGEEKS): needs reference photos our claim inputs do not contain.
- Operating thresholds for the raster detector chosen on a validation split (never on the held-out test).
