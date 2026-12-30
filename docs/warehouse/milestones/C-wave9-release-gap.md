# Subagent C Wave 9 — Release-Training Input Gap Closure & Human Review Packet

**Branch:** `work/warehouse-c-wave9` (from `origin/dev` `56b857c7343c4d6434e6c198b04030a6fb41f647`)  
**Policy:** `human_reviewed_pallet_labels: false` (`0` human-reviewed frames; `ML.5` and `S2` remain `blocked`)  
**Registry Isolation:** `ml/registry/detector_release.yaml` untouched (`mobilenet-ssd` champion, `roboflow:rfdetr-nano` opt-in candidate; no exploratory weights registered)  
**Split Isolation:** `0` frames from `grp_smartspaces_027` (`Warehouse_027`) or `grp_smartspaces_025` in `train` or `valid`

---

## 1. Wave 8 Bundle Audit & Environment Findings

1. **Wave 8 `exploratory_ml5_bundle` (`%TEMP%\frameflux-cvat-pilot\exploratory_ml5_bundle`):**
   - `train/`: `1,400` images (`800` `grp_smartspaces_022`, `600` `grp_smartspaces_017`), `7,115` annotations (`person: 3,849`, `ignore: 1,294`, `forklift: 1,223`, `pallet_truck: 600`, `unknown: 125`, `pallet: 12`, `box: 12`).
   - **Critical `pallet`/`box` sparsity:** Only **5** of `1,400` `train` images contained `pallet` (`12` boxes) or `box` (`12` boxes) — all from Job #2 (`grp_smartspaces_022`). All `1,372` frames in `batch_001..007` had `0` `pallet` and `0` `box` annotations, and `1,273` `ignore` boxes in `Warehouse_022` masked out the rack bays.
   - `valid/`: `4` images from `grp_smartspaces_026_cam0` (`1218, 1278, 1338, 1398`), `12` annotations (`forklift: 4`, `pallet: 8`; `0` `person`, `0` `pallet_truck`, `0` `box`).
2. **Live CVAT & Local Media Availability:**
   - Live CVAT (`http://127.0.0.1:8080`) was offline during Wave 9 (`ConnectionRefusedError` / Docker Desktop daemon not running).
   - Local `.models/warehouse/` contains `real-camera-026-0000.mp4` (`grp_smartspaces_026_cam0`, `val`, `CC BY 4.0`, `1,800` frames @ `30 FPS`) and `Camera1.mp4` (`grp_taltech_cam1`, `dev`, `MIT`, `1,254` frames @ `24 FPS`), and `%TEMP%\frameflux-cvat-pilot\exploratory_ml5_bundle\train` contains all `1,400` extracted `.jpg` frames.
3. **Release Notebook `ignore` / `unknown` Gap:**
   - `ml/notebooks/ml5_rfdetr_nano_exploratory.ipynb` calls `prepare_rfdetr_coco_view(..., mask_ignored_regions=True)` to drop `ignore`/`unknown` (`iscrowd=0`) from COCO JSON and fill those regions in `train` images with ImageNet mean gray `(124, 116, 104)`.
   - `ml/notebooks/ml5_rfdetr_nano_train.ipynb` (Cell 8) still passes `DATASET_DIR` directly to `RFDETRNano.train()`, which would cause `rfdetr==1.1.0` (`ConvertCoco` only filters `iscrowd=1`) to train `ignore` and `unknown` as positive classes unless updated to run the same COCO view preparation before training.

---

## 2. Wave 9 Local Expansion & Validation (`exploratory_ml5_bundle_v2`)

Using locally extracted `Warehouse_022` frames and `real-camera-026-0000.mp4` (visually inspected with 0.1 normalized coordinate grids):

- **Bundle Path:** `%TEMP%\frameflux-cvat-pilot\exploratory_ml5_bundle_v2`
- **Archive:** `%TEMP%\frameflux-cvat-pilot\exploratory_ml5_bundle_v2.zip` (`sha256=9e03d2b40910073693fefce6a40352c57171230921469dda4bfdd1ce8524bf5e`)
- **`train/` (`1,400` images, `7,140` total / `5,736` trainable annotations):**
  - Expanded `pallet` and `box` on `8` visually verified `Warehouse_022` static-camera frames (`Camera_0000_f000000/46`, `Camera_0001_f000000/46`, `Camera_0002_f000046/92`, `Camera_0003_f000000/46`), removing `15` overlapping `ignore` boxes.
  - Updated `train` counts: `pallet: 30` (was `12`), `box: 34` (was `12`), `forklift: 1,223`, `pallet_truck: 600`, `person: 3,849`, `ignore: 1,279`, `unknown: 125`.
- **`valid/` (`8` images, `51` trainable annotations):**
  - Added `4` visually inspected `grp_smartspaces_026_cam0` frames (`0, 300, 600, 900`) and added `person` + `box` annotations across all `8` frames (`0, 300, 600, 900, 1218, 1278, 1338, 1398`).
  - Updated `valid` counts: `forklift: 8` (was `4`), `pallet: 16` (was `8`), `person: 11` (was `0`), `box: 16` (was `0`).
  - **Remaining `valid` Gap:** `pallet_truck: 0` (absent from `Warehouse_026/Camera_0000.mp4`).
- **Validator Run:** `python -m ml.training.detection.ml5_colab_helpers --bundle-dir ... --prepare-dir ... --archive-zip ...` returned `PREFLIGHT ACCEPTED (exploratory_smoke)` with `human_reviewed_pallet_labels=False`, `0` missing files, and `0` `Warehouse_027` leakage.

---

## 3. Smallest Concrete Batch to Close Remaining Gaps for Release

1. **Expand `train` `pallet` + `box` via CVAT Static-Rack Propagation (`batch_001..004`):**
   - Because `Warehouse_022` `Camera_0000..0003` are static aisle cameras, propagating the verified per-camera `pallet`/`box` templates across the `795` remaining `Warehouse_022` frames in CVAT Tasks `#6–#9` (`batch_001..004`), removing overlapping `ignore` boxes and auditing frames with moving persons/forklifts for occlusion, scales `pallet` and `box` from `30 + 34` to `~1,800+` each.
2. **Close `valid` `pallet_truck` Coverage:**
   - Add cleared `grp_taltech_cam1` (`Camera1.mp4`, already in `ALLOWED_VAL_GROUPS`) frames or an additional cleared camera containing `pallet_truck` so `valid` covers all `5` target warehouse classes (`person`, `forklift`, `pallet_truck`, `pallet`, `box`).

---

## 4. Exact Revision 4 Conditions for Human Attestation & Release-Grade Colab Run

Per `FRAMEFLUX_WAREHOUSE_IMPLEMENTATION_SPEC.md` §§19–20, `ml/notebooks/ml5_rfdetr_nano_train.ipynb`, and `ml/datasets/labels/ml5_human_review_packet.json`:

1. **Human Attestation (`ML.3` / `ML.5`):** A qualified human reviewer completes the checklist in `ml/datasets/labels/ml5_human_review_packet.json`, confirms `0` `Warehouse_027` leakage, sets `human_reviewed_pallet_labels: true` in `dataset_clearance.json`, and records `reviewed: true` in `ml/datasets/manifests/sources.yaml`.
2. **`ignore`/`unknown` Preprocessing:** Update `ml/notebooks/ml5_rfdetr_nano_train.ipynb` Cell 8 to run `prepare_rfdetr_coco_view(..., mask_ignored_regions=True)` (or equivalent) before `RFDETRNano.train()` so `ignore`/`unknown` (`iscrowd=0`) are never trained as positive classes and masked rack bays are not treated as hard negatives.
3. **Colab GPU Run & Gates (`S2`):** Run `ml5_rfdetr_nano_train.ipynb` (30 epochs, `384x384`, `Apache-2.0` `RFDETRNano`), export ONNX (`opset_version=17`), verify PyTorch vs ONNXRuntime CPU parity, verify `>= 2 FPS` on Windows `i7-1265U` (`benchmarks/warehouse_detector_compare.py` on `val`) and `forklift`/`pallet` recall before any `ml/registry/detector_release.yaml` promotion or single `K.1` `Warehouse_027` evaluation.
