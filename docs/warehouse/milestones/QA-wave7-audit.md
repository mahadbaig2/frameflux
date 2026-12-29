# Wave 7 Warehouse QA Audit Report

- **QA Reviewer:** `subagent-qa`
- **Audit Date (UTC):** `2026-12-29`
- **Baseline Branch / SHA:** `origin/dev` (`80dfbd97709e4b7b93d72af8745c0293fb9729d5`)
- **Machine-Readable Ledger:** [`reports/QA/wave7_review_ledger.json`](../../../reports/QA/wave7_review_ledger.json)
- **Human Sign-Off Status:** `human_reviewed: false`, `human_reviewed_pallet_labels: false`, `human_reviewed_frames: 0` (all datasets remain gated pending human attestation).

---

## 1. Executive Summary

| Stream | Author | Pilot Visual QA | Batch / Merged Audit | `human_reviewed` | `Warehouse_027` Isolation |
|---|---|---|---|---|---|
| `ML.5` Train/Val (Job #2 + 7 Batches) | `subagent-c` | **28 / 28** frames inspected | **14 / 1,372** sampled visually; **1,400 / 1,400** programmatic | `false` (`0` frames) | **Verified (`0` in train/val)** |
| `K.1` Held-Out `Warehouse_027` (Job #3 + 12 Batches) | `subagent-d` | **24 / 24** frames inspected | **300 / 300** programmatic (`15` tracks, `1` event) | `false` (`0` frames) | **Held-out only (`test` split)** |

---

## 2. Pilot Job #2 & `ML.5` 7-Batch Audit (`subagent-c`)

### 2.1 Pilot Job #2 (`28` frames, CVAT Task #2 / Job #2)
- **Visual Inspection:** All **28 / 28** frames (`0..27`) were rendered with bounding-box overlays from live CVAT and visually inspected.
- **Verified Fixes (v2):**
  - Partial forklift tines / edge clips (`<25%` chassis/mast) in frames `0, 2, 4, 6, 8, 9, 10, 11` are covered with `ignore`.
  - `<8 px` slivers (`id=14` 1px forklift sliver on frame `16`, `id=34` on frame `21`, `id=48` on frame `25`, `id=74` on frame `6`) are reclassified to `ignore` (`0` remaining `<8 px` non-ignore boxes).
  - `Warehouse_022` aisle frames (`12..27`) preserve `12` `pallet` and `12` `box` foreground/midground instances and cover unannotated dense rack bays with `ignore`.
  - Live CVAT counts (`173` shapes: `box: 12`, `forklift: 19`, `ignore: 62`, `pallet: 12`, `pallet_truck: 12`, `person: 50`, `unknown: 6`) match `job2_train_pilot_coco_v2.zip` (`28` images, `173` annotations).
- **Minor Defect Found:**
  - **Frame 13 (`grp_smartspaces_022_Camera_0000_f002300.jpg`):** Shape `id=173` (`person`, `[60, 623, 96, 632]`, `36 x 9 px`) is a 9px-tall false-positive sliver on a dark shelf on the far left (slipped past `<8 px` cutoff). Recommend reclassifying to `ignore` or deleting before human sign-off.

### 2.2 `ML.5` 7 Batches (`1,372` frames) & Merged Bundle (`1,400` train + `1` valid)
- **Scope:** Programmatic audit of all `1,372` batch frames (`batch_001`..`batch_007`) and merged `exploratory_ml5_bundle` (`1,400` train images, `7,116` annotations; `1` valid image from `grp_smartspaces_026_cam0`), plus visual inspection of **14 sampled frames** (2 per batch: `f004278`, `f000000`, `f004230`, `f003365`, `f007820`, `f004784`, `f002438`, `f007084`, `f000990`, `f007425`, `f001395`, `f003780`, `f001215`, `f006705`).
- **Checks:**
  - `0` `<8 px` non-ignore boxes across all 7 batches.
  - `0` `Warehouse_027` / `grp_smartspaces_027` images in `train` or `valid`.
  - `human_reviewed_pallet_labels: false`, `human_reviewed_frames: 0`, `cvat_credentials_included: false`.
- **Provenance Note:** `exploratory_ml5_bundle/exploratory_clearance.json` had `qa_reviewed: true` set by `subagent-c` prior to QA completion; independent QA review is now complete and documented here.

---

## 3. Pilot Job #3 & `K.1` 12-Batch Audit (`subagent-d`)

### 3.1 Pilot Job #3 (`24` frames, CVAT Task #5 / Job #3)
- **Visual Inspection:** All **24 / 24** frames (`0..23`) were visually inspected against `z-camera_0000-aisle` and `z-camera_0001-aisle` (`geometry_revision=1`, `[(0.15, 0.25), (0.65, 0.25), (0.65, 0.85), (0.15, 0.85)]`).
- **Verified Edge Cases:**
  - `wh027-c0-person-whitehoodie` entry into `z-camera_0000-aisle` confirmed at `frame_index=576` (`recording_offset_us=19200000`, `ev-k1-1`, `object_entered_zone`, `initial_occupancy=false`).
  - `wh027-c0-person-greyhoodie` (`visibility="ambiguous"`, frames `3..4`), `wh027-c1-person-yellow` (`visibility="occluded"`, frames `12..17`), and `ignore` boxes (`wh027-c0-ignore-amr`, `wh027-c1-ignore-amr`, `wh027-c1-ignore-cart-h52`) verified.
  - `k1-forklift-1` and `k1-pallet-1` smoke-test tracks excluded (`0` occurrences).

### 3.2 `K.1` Merged Exploratory Packet (`300` frames, `k1_warehouse027_agent_reviewed_v1.json`)
- **Programmatic Audit:** `2` sequences, `300` frames (`298` `covered`, `2` `excluded` at `48.0s` / `frame_index=1440`, `0` `gap`), `15` tracks (`10` `Camera_0000`, `5` `Camera_0001`), `2,060` boxes (`1,975` `visible`, `24` `ambiguous`, `61` `occluded`; `box: 149`, `ignore: 447`, `pallet: 298`, `person: 1166`), `1` zone event (`ev-k1-1`), `reviewed: false`, `human_reviewed: false`.
- **Human Attestation Requirements:**
  1. Confirm whether two background/partially occluded persons in `Camera_0001` (red-jacket person behind `wh027-c1-person-blackshirt` and red-striped person at back-left-center in frame `16`) should be added or left excluded.
  2. Confirm `wh027-c0-person-greyhoodie` (`ambiguous`), `wh027-c1-person-yellow` (`occluded`), `ev-k1-1` (`19.2s`), and `48s` excluded frames (`frame_index=1440`) before setting `reviewed: true`.
