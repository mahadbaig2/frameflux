# Subagent C Wave 8 Label & Bundle Reconciliation Ledger

**Branch:** `work/warehouse-c-wave8` (from `origin/dev` `a9dc5fe3689d7533b565b0ca869cc7c529be8905`)  
**Policy:** `human_reviewed_pallet_labels: false` (`0` human-reviewed frames; exploratory `ML.5` pipeline smoke clearance only)  
**Split Isolation:** `grp_smartspaces_017` + `grp_smartspaces_022` (`train`, `1,400` images) vs. `grp_smartspaces_026_cam0` (`valid`, `4` images); `0` frames from `grp_smartspaces_027` or `grp_smartspaces_025`.

---

## 1. CVAT Job #2 Frame 13 Fix (`frameflux_smartspaces_train_pilot_v1`, Task #2 / Job #2)

- **Backup:** `%TEMP%\frameflux-cvat-pilot\backups\job2_annotations_backup_wave8.json` (`173` shapes).
- **Visual Inspection:** Inspected `grp_smartspaces_022_Camera_0000_f002300.jpg` (Frame 13) around shape `id=173` (`person`, `[61.0, 621.0, 93.0, 632.0]`, `32 x 11 px` in live CVAT; `[60, 623, 96, 632]` in v2 COCO export). Confirmed it is a false-positive reflection/sliver under a rack beam beneath a cardboard box, already enclosed by `ignore` shape `id=249` (`[0.0, 0.0, 780.0, 1079.0]`).
- **Fix Applied:** Deleted only shape `id=173` in live CVAT Job #2 via `AnnotationUpdateAction.DELETE`, preserving all `172` remaining shapes untouched.
- **Export (`v3`):** `job2_train_pilot_coco_v3.zip` (`13,476,720` bytes, `sha256=5ec934aff8e7a4ffcd88a1d6d7017cb3c5c63aad689bf16a7e35d9d8bd1d8267`), `28` images, `172` annotations (`box: 12`, `forklift: 19`, `ignore: 62`, `pallet: 12`, `pallet_truck: 12`, `person: 49`, `unknown: 6`).

---

## 2. Regenerated Exploratory `ML.5` Bundle & `valid` Audit

- **Bundle folder:** `%TEMP%\frameflux-cvat-pilot\exploratory_ml5_bundle`
- **Upload archive:** `%TEMP%\frameflux-cvat-pilot\exploratory_ml5_bundle.zip` (`701,796,643` bytes, `sha256=3a71731b70aefd60085b8019869e27fe387c6c96a51efd9b9b9e513cb3b282a8`)
- **`train/` (`1,400` images, `7,115` annotations):**
  - `train/_annotations.coco.json` (`sha256=2e67c3215d3d2746da698db7da528a580e2b4378b7c9e3783d7cd6d080960262`)
  - Class counts: `box: 12`, `forklift: 1,223`, `ignore: 1,294`, `pallet: 12`, `pallet_truck: 600`, `person: 3,849`, `unknown: 125`
  - `0` duplicate filenames/SHA-256 hashes, `0` `<8 px` non-ignore boxes, `0` `Warehouse_027` images.
- **`valid/` (`4` images, `12` annotations):**
  - Wave 7 had a 1-frame empty `valid/_annotations.coco.json` with `0` annotations and missing `.jpg` on disk.
  - Populated `valid/` from the `4` cleared, independently visually inspected `grp_smartspaces_026_cam0` frames in `benchmarks/warehouse_reference.json` (`real-camera-026-0000`, `CC BY 4.0`, `review_status: approved_eval_and_dev`, `splits.json` `val` split):
    - `grp_smartspaces_026_cam0_Camera_0000_f001218.jpg`
    - `grp_smartspaces_026_cam0_Camera_0000_f001278.jpg`
    - `grp_smartspaces_026_cam0_Camera_0000_f001338.jpg`
    - `grp_smartspaces_026_cam0_Camera_0000_f001398.jpg`
  - `valid/_annotations.coco.json` (`sha256=953ef994a4990a737960b6ad8c96c0ad557b5cd82663b7bab2c94964bbd48939`): `forklift: 4`, `pallet: 8`.
  - **Validation Scope & Gap:** Explicitly labeled `validation_run_mode: "pipeline_smoke"`. `4` frames from `1` camera covering `forklift` and `pallet` only (`0` `person`, `pallet_truck`, `box` in `valid`) is adequate for pipeline smoke verification only, not full-taxonomy validation.

---

## 3. `RFDETRNano` `ignore` / `unknown` Loader Audit

- Inspected `rfdetr==1.1.0` (`rfdetr/datasets/coco.py`, `rfdetr/detr.py`):
  - `filter_parent_categories` only drops unannotated `supercategory` grouping entries; it does **not** drop `ignore` or `unknown`.
  - `ConvertCoco` (`coco.py:906`) filters out `iscrowd=1`, whereas CVAT COCO exports emit `iscrowd=0` on `ignore` and `unknown`.
  - Consequently, passing raw `ignore`/`unknown` (`iscrowd=0`) into `RFDETRNano.train()` would cause `RFDETRNano` to treat `ignore` and `unknown` as positive predicted classes, while simply deleting them without pixel masking leaves unannotated rack bays as background negatives (`rfdetr` has no spatial ignore-region loss mask).
  - The bundle preserves all `1,294` `ignore` and `125` `unknown` annotations in COCO (and exports `yolo/*/ignore_unknown_labels/` alongside canonical `yolo/*/labels/`) so training preprocessing can mask `ignore`/`unknown` regions before feeding `RFDETRNano`.

---

## 4. Reconciled Clearance & QA Provenance

- `human_reviewed_pallet_labels: false` (`human_reviewed_frames: 0`)
- `agent_reviewed: true`
- `qa_reviewed: true` (reconciled to Wave 7 QA audit `docs/warehouse/milestones/QA-wave7-audit.md`)
- `qa_wave8_verified: false` (`qa_wave8_status: "pending_d_qa_reverification_after_f13_and_valid_fix"`)
- Review coverage separated cleanly:
  - `pilot_frames_count: 28` (`100%` agent visually reviewed)
  - `batch_frames_count: 1372` (`28` agent visually sampled)
  - `agent_visually_reviewed_frames: 56`
  - `qa_wave7_visually_inspected_frames: 42` (`28` pilot + `14` sampled batch)
  - `programmatic_structural_audit_frames: 1404` (`1,400` train + `4` valid)
  - `excluded_frames: 0`
