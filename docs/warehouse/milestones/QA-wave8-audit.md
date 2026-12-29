# Wave 8 Warehouse QA Audit Report

- **QA Reviewer:** `subagent-dqa`
- **Audit Date (UTC):** `2026-12-29`
- **Baseline Branch / SHA:** `origin/dev` (`a9dc5fe3689d7533b565b0ca869cc7c529be8905`)
- **Machine-Readable Ledger:** [`reports/QA/wave8_review_ledger.json`](../../../reports/QA/wave8_review_ledger.json)
- **Human Sign-Off Status:** `human_reviewed: false`, `human_reviewed_pallet_labels: false`, `human_reviewed_frames: 0` (all datasets remain gated pending formal human attestation; `splits.json` remains `v1.0.0`).

---

## 1. Executive Summary

| Stream | Author | Wave 8 Audit Scope | `human_reviewed` | `Warehouse_027` Isolation |
|---|---|---|---|---|
| `ML.5` Train/Val (Job #2 v3 + 7 Batches + `valid`) | `subagent-c` | Frame 13 (`id=173`) deletion verified in CVAT Job #2, `job2_train_pilot_coco_v3.zip`, and regenerated `exploratory_ml5_bundle` (`1,400` train / `4` valid) | `false` (`0` frames) | **Verified (`0` in train/val)** |
| `K.1` Held-Out `Warehouse_027` (Job #3 + 12 Batches) | `subagent-dqa` | `300 / 300` programmatic + visual re-verification of flagged Job #3 frames (`3, 4, 12, 16, 17`) + `validate_k1_heldout_inputs.py` | `false` (`0` frames) | **Held-out only (`test` split)** |

---

## 2. `K.1` Held-Out `Warehouse_027` Validation & Flagged Item Resolution

- **Packet Audited:** `%TEMP%\frameflux-cvat-pilot\exploratory_k1_packet\k1_warehouse027_agent_reviewed_v1.json` (`schema_version=1`, `contract="ml6_sequence_v1"`, `annotation_revision="agent-review-ml3-v1@wave7"`, `reviewed=false`, `agent_reviewed=true`, `human_reviewed=false`, `review_status="pending_human_review"`).
- **Programmatic Verification (`300` frames, `2` sequences):**
  - `Camera_0000` (`22222222-2222-4222-8222-222222220270`): `150` frames (`149` `covered`, `1` `excluded` at `frame_index=1440` / `48,000,000 us` / `2026-12-24T00:00:48+00:00`, `0` `gap`), `10` tracks, `1,403` boxes (`person: 807, pallet: 298, box: 149, ignore: 149`; `visible: 1379, ambiguous: 24`), `1` zone (`z-camera_0000-aisle`, `revision=1`), `1` event (`ev-k1-1`, `geometry_revision=1`).
  - `Camera_0001` (`22222222-2222-4222-8222-222222220271`): `150` frames (`149` `covered`, `1` `excluded` at `frame_index=1440` / `48,000,000 us`, `0` `gap`), `5` tracks, `657` boxes (`person: 359, ignore: 298`; `visible: 596, occluded: 61`), `1` zone (`z-camera_0001-aisle`, `revision=1`), `0` events.
  - Monotonic `source_pts_us`, exact `recording_offset_us == source_pts_us - origin_pts_us` (`0`), and `excluded_intervals` (`47950000..48050000`, `reason="ambiguous_occlusion"`) verified across both sequences.
- **Visual Re-Verification of Flagged Items (CVAT Task #5 / Job #3, `24` frames, `15` tracks):**
  - `wh027-c0-person-whitehoodie` & `ev-k1-1`: confirmed outside `z-camera_0000-aisle` on frame `3` and inside on frame `4` (`19,200,000 us` / `2026-12-24T00:00:19.200000+00:00`).
  - `wh027-c0-person-greyhoodie`: confirmed bottom edge-cropped on frames `3..4` (feet/ground contact below frame boundary), so `visibility="ambiguous"` is preserved for formal human attestation.
  - `wh027-c1-person-yellow`: confirmed partially occluded behind cart `H.52` / pillar on frames `12..17`; `visibility="occluded"` preserved for human attestation.
  - `Camera_0001` background persons (frames `12, 16, 17`): confirmed from footage that a red-jacket person standing behind `wh027-c1-person-blackshirt` (frame `12`) and a red-striped person at back-left-center (frames `16..17`) are visible and unboxed; preserved as formal human-attestation requirement without mutating held-out labels.
- **`validate_k1_heldout_inputs.py` Output:**
  - `ready_for_heldout_run: false` (`reports/ML.6/k1_heldout_predictions.json` not provided).
  - `detector_readiness`: `ready: true`, `valid: true`, `release_id: "frameflux-detector-baseline-v1"`, `model_id: "roboflow:rfdetr-nano"`, `error_count: 0`.
  - `manifest_validation`: `sequence_count: 2`, `error_count: 3` (only the 3 expected `unreviewed_annotations` gates; `0` schema, timestamp, lineage, split-isolation, taxonomy, or geometry errors).
  - Official `K.1` and `ML.6` evaluation remains pending until human attestation sets `reviewed=true` and `splits.json` `v2.0.0` is frozen.

---

## 3. Independent Audit of Subagent C's Wave 8 Corrections (`ML.5`)

- **CVAT Job #2 & Export (`job2_train_pilot_coco_v3.zip`):**
  - Live CVAT Job #2 (`tasks/2/jobs/2`): `172` shapes (`173` in Wave 7 minus deleted Frame 13 `id=173`); Frame 13 (`grp_smartspaces_022_Camera_0000_f002300.jpg`) contains only `2` `ignore` rack-bay boxes (`id=249, 250`) and `1` `person` box (`id=172`).
  - `job2_train_pilot_coco_v3.zip` (`sha256=5ec934aff8e7a4ffcd88a1d6d7017cb3c5c63aad689bf16a7e35d9d8bd1d8267`): `28` images, `172` annotations (`box: 12, forklift: 19, ignore: 62, pallet: 12, pallet_truck: 12, person: 49, unknown: 6`), matching live CVAT Job #2.
- **Regenerated `exploratory_ml5_bundle` & Archive (`exploratory_ml5_bundle.zip`):**
  - `exploratory_ml5_bundle.zip` `sha256`: `3a71731b70aefd60085b8019869e27fe387c6c96a51efd9b9b9e513cb3b282a8`.
  - `train/_annotations.coco.json` `sha256`: `2e67c3215d3d2746da698db7da528a580e2b4378b7c9e3783d7cd6d080960262`.
  - `train`: `1,400` images (`800` `grp_smartspaces_022`, `600` `grp_smartspaces_017`, `0` missing on disk), `7,115` annotations (`box: 12, forklift: 1223, ignore: 1294, pallet: 12, pallet_truck: 600, person: 3849, unknown: 125`), `0` `<8 px` non-ignore/non-unknown boxes, and visual audit of Frame 13 confirms `id=173` is absent.
  - `valid`: `4` images (`grp_smartspaces_026_cam0_Camera_0000_f001218.jpg`, `f001278.jpg`, `f001338.jpg`, `f001398.jpg`, `0` missing on disk), `12` annotations (`forklift: 4, pallet: 8`), `0` `<8 px` boxes.
  - **Split Isolation:** `0` `Warehouse_027` (`grp_smartspaces_027`), `0` `grp_smartspaces_025`, and `0` `grp_smartspaces_026` images in `train`.
  - **Clearance & Provenance (`exploratory_clearance.json` / `dataset_clearance.json`):** `human_reviewed_pallet_labels: false`, `human_reviewed_frames: 0`, `cvat_credentials_included: false`, `qa_wave8_verified: false` (truthfully left pending QA verification prior to this audit), `unknown_label_policy: "preserve_as_unknown_never_treat_as_verified_negative"`, `ignore_region_policy: "exclude_from_positive_and_negative_loss_and_eval"`, and explicit `validation_run_mode: "pipeline_smoke"` gap note.
