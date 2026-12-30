# Subagent C Wave 10 — Static `pallet`/`box` Propagation & Release-Input Bundle

**Branch:** `work/warehouse-c-wave10` (from `origin/dev` `1872f3319f073b712921a2f3079e831f1d48987e`)  
**Policy:** `human_reviewed_pallet_labels: false` (`0` human-reviewed frames; `ML.5` and `S2` remain `blocked`)  
**Registry Isolation:** `ml/registry/detector_release.yaml` untouched  
**Split Isolation:** `0` frames from `grp_smartspaces_027` (`Warehouse_027`) or `grp_smartspaces_025` in `train` or `valid`; `aisle-close.mp4` excluded

---

## 1. Environment Note: Offline CVAT Fallback

During Wave 10, `com.docker.service` was `Stopped` and `http://127.0.0.1:8080` refused connections (`WinError 10061`). Per lead guidance, all propagation, visual overlay inspection, `valid` extraction, and packaging ran offline against `%TEMP%\frameflux-cvat-pilot\exploratory_ml5_bundle_v2`, `%TEMP%\frameflux-cvat-pilot\exploratory_ml5_batches\batch_001..004_coco.zip`, and `.models\warehouse\*`.

**CVAT Sync Step (once Docker Desktop + CVAT stack are started):**
1. Start Docker Desktop and the CVAT Compose stack so `http://127.0.0.1:8080` is reachable.
2. Back up Tasks `#6..#9` (`batch_001..004`) via `cvat-sdk` (`export_dataset("COCO 1.0", ...)`).
3. Import `%TEMP%\frameflux-cvat-pilot\exports\batch_001_v2_coco.zip` .. `batch_004_v2_coco.zip` into Tasks `#6..#9` (`import_annotations("COCO 1.0", ...)`).

---

## 2. `Warehouse_022` Static `pallet`/`box` Pilot & Scale (`batch_001..004`)

1. **Pilot & Alignment Audit (`800` frames across `Camera_0000..0003`):**
   - Verified `1920x1080` dimensions across all `800` frames (`200` per camera, frame indices `0..9154`/`9216`) and visually inspected `12` early/mid/late overlay frames (`f000000`, `f003588`/`f004600`, `f009154`/`f009216`): static rack geometry aligns pixel-for-pixel across the full clip duration.
   - Programmatic dynamic-occlusion audit (`cover_ratio = intersection / template_box_area`) against `person`/`forklift`/`pallet_truck`/`unknown` boxes identified `20` overlaps with `cov > 0.35`, including `3` heavy occlusions (`cov >= 0.50`) in `Camera_0002` (`f000138` `0.64`, `f000368` `0.57`, `f001242` `0.51`) where a walking `person` occluded a rack `pallet`.
2. **Propagation & `ignore` Preservation Policy:**
   - Kept the `13` Wave 9 visually verified `Warehouse_022` frames unchanged.
   - Propagated per-camera `f000000` `pallet`/`box` templates (`Camera_0000`: 5, `Camera_0001`: 4, `Camera_0002`: 5, `Camera_0003`: 6) across the remaining `787` `Warehouse_022` frames (`+3,932` boxes), dropping `3` boxes with `cov >= 0.50`.
   - Removed `1,173` `ignore` boxes that intersected retained `pallet`/`box` boxes, while preserving `106` non-overlapping `ignore` boxes (e.g., far-back rack bays) and all `125` `unknown` boxes.
3. **Strict Review Ledger (never counting uninspected boxes as visually checked):**
   - `Warehouse_022` frames: `25` `visually_checked` (`13` Wave 9 + `12` Wave 10 pilot/occlusion/post-propagation overlays), `775` `propagated_uninspected`, `0` `human_reviewed`.
   - `Warehouse_022` `pallet`/`box` instances: `121` `visually_checked`, `3,875` `propagated_uninspected`.
   - Versioned CVAT batch COCO exports written to `%TEMP%\frameflux-cvat-pilot\exports\batch_001..004_v2_coco.zip`.

---

## 3. Camera-Disjoint Validation Subset (`valid`) & `pallet_truck` Audit

1. **Disjointness & Contract Proof for `grp_taltech_cam1` (`Camera1.mp4`):**
   - `grp_taltech_cam1` is absent from `train` (`grp_smartspaces_017`, `grp_smartspaces_022`).
   - `sources.yaml` (`taltech-camera1`, `MIT`, `evaluate: true`, `train: true`, `review_status: approved_eval_and_dev`) and `ml5_colab_helpers.py` (`ALLOWED_VAL_GROUPS`) permit full-frame `Camera1.mp4` for validation/dev tuning, while `taltech-aisle-close-crop` (`aisle-close.mp4`, `train: false`) remains excluded.
   - `splits.json` assigns `grp_taltech_cam1` to `dev` (not `test`); `Camera1.mp4` is used strictly in `valid` for model selection and is never claimed as held-out `test` (`K.1`) evidence.
2. **Extracted & Visually Verified `Camera1.mp4` Frames:**
   - Added `4` visually inspected full-frame `Camera1.mp4` frames (`f000480`, `f000840`, `f001018`, `f001080`) covering `forklift` (`4`), `person` (`4`), `pallet` (`24`), and `ignore` (`16` on dense unannotated lower/far rack bays), bringing `valid` to `12` frames (`8` `grp_smartspaces_026_cam0` + `4` `grp_taltech_cam1`).
3. **Remaining `pallet_truck` `valid` Gap:**
   - Visual inspection of `Camera1-contact.jpg` (`0..51s`) and `real-camera-026-0000-contact.jpg` (`0..51s`) confirms `0` `pallet_truck` instances in both cleared `val`/`dev` clips. Locally, `pallet_truck` (`600` boxes) only appears in `grp_smartspaces_017` (`train`), and `Warehouse_027`/`Warehouse_025` are forbidden `K.1` test groups. Closing `valid` `pallet_truck` coverage requires acquiring a cleared non-train, non-test clip containing `pallet_truck`.

---

## 4. Release-Input Bundle & Preflight Verification

- **Bundle:** `%TEMP%\frameflux-cvat-pilot\release_candidate_ml5_bundle_v1`
- **Archive:** `%TEMP%\frameflux-cvat-pilot\release_candidate_ml5_bundle_v1.zip` (`sha256=1b3bda4a7c34ac78b5a09568da24ae395506346e1ada50588c3cbfbe3a3e2e0`)
- **`train/` (`1,400` images, `9,899` total / `9,668` trainable):** `person: 3,849`, `box: 2,199`, `pallet: 1,797`, `forklift: 1,223`, `pallet_truck: 600`, `unknown: 125`, `ignore: 106`.
- **`valid/` (`12` images, `99` total / `83` trainable):** `pallet: 40`, `box: 16`, `person: 15`, `forklift: 12`, `ignore: 16` (`pallet_truck: 0`).
- **Preflight:** `python -m ml.training.detection.ml5_colab_helpers --bundle-dir ... --prepare-dir ... --archive-zip ...` returned `PREFLIGHT ACCEPTED (exploratory_smoke)` with `human_reviewed_pallet_labels=False`, `0` missing files, and `0` `Warehouse_027`/`Warehouse_025` leakage.

---

## 5. Independent D/QA & Release Preflight Verification

- **D/QA Independent Audit (PR `#57`, green CI):** Approved `release_candidate_ml5_bundle_v1.zip` (`sha256=1b3bda4a7c34ac78b5a09568da24ae395506346e1ada50588c3cbfbe3a3e2e0`) with `0` `pallet`/`box` propagation defects, `0` `<8 px` non-ignore boxes, `0` `ignore` overlaps (`IoU > 0.5`), `0` train/val overlap, and `0` `Warehouse_027`/`Warehouse_025` leakage.
  - **Non-blocking finding for human-review cleanup:** `1` upstream SmartSpaces `person` duplicate (`IoU = 0.863`, annotation `id=5186` vs `id=5189`) in `grp_smartspaces_022_Camera_0002_f007314.jpg`.
- **Subagent M Release Preflight (PR `#56`, green CI):** `preflight_release_bundle` cleanly rejected solely on `human_reviewed_pallet_labels == True (got False)`.
