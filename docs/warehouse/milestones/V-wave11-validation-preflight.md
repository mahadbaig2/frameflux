# Subagent V Wave 11 — Validation Inventory, `pallet_truck` Clearance Search & `release_candidate_ml5_bundle_v2` Release Preflight

- **Author:** Subagent V (`work/warehouse-v-wave11`)
- **Date (UTC):** `2026-12-30`
- **Base Commit:** `20c9f230d3046d2ea6f68b8a46a34f64580ddc20` (`origin/dev`)
- **Scope:** Independent verification of `valid` inventory and PRD/Revision 4 class-coverage requirements, local search for camera-disjoint `pallet_truck` validation footage, and release preflight + `prepare_rfdetr_coco_view` verification on Subagent C's corrected `release_candidate_ml5_bundle_v2` (PR `#60`).
- **Exploratory Run Credit:** Prior exploratory Colab run remains credited and is not repeated here.

---

## 1. Existing `valid` Inventory & PRD / Revision 4 Class Requirements

### 1.1 Verified `valid` Inventory (`release_candidate_ml5_bundle_v1` & `v2`)
- **Images (`12` total):**
  - `grp_smartspaces_026_cam0` (`Warehouse_026/Camera_0000.mp4`): `8` frames
  - `grp_taltech_cam1` (`Camera1.mp4`, full-frame `1920x1080`; `aisle-close.mp4` excluded): `4` frames
- **Annotations (`99` total, `83` trainable + `16` `ignore`):**
  - `pallet`: `40`
  - `box`: `16`
  - `person`: `15`
  - `forklift`: `12`
  - `ignore`: `16`
  - **`pallet_truck`: `0`** (and `container`, `stillage`, `truck`, `van`, `trolley`: `0`)

### 1.2 Preflight Pass vs. Adequate Validation Coverage
- **What `ml5_colab_helpers.py` (`_preflight_bundle`) checks:** Requires `> 0` `forklift` and `> 0` `pallet` annotations in `train`, and `>= 1` trainable canonical annotation in `valid` (`trainable_count > 0`). It does **not** enforce per-class `valid` coverage for `pallet_truck`, `box`, or `person`. Thus, preflight can return `ACCEPTED` even with `0` `pallet_truck` instances in `valid`.
- **What Revision 4 (`FRAMEFLUX_WAREHOUSE_IMPLEMENTATION_SPEC.md` §§19.3–19.4) & `PRD.md` require:**
  - `PRD.md` (Milestone 3 pilot) targets warehouse inventory movements (`pallet`/carton tracking, `forklift` fault review, and LOCO for logistics detection evaluation).
  - `ML.2` (`§19.3`) defines the 10-class canonical taxonomy (`ml/configs/taxonomy.yaml`) with **"start with supported classes only."**
  - `ML.4`/`ML.5` (`§19.4`) requires reporting **per-class precision/recall**, **small-object AP**, and comparing against `ML.4` on an unchanged validation protocol prior to release.
  - Because `train` trains **5** classes (`person: 3,848`, `box: 2,199`, `pallet: 1,797`, `forklift: 1,223`, `pallet_truck: 600` in `v2`) while `valid` only covers **4** (`pallet`, `box`, `person`, `forklift`; `pallet_truck: 0`), **`pallet_truck` has zero camera-disjoint validation measurement**. A passing preflight does **not** certify `pallet_truck` validation coverage; either camera-disjoint `pallet_truck` `valid` footage must be acquired before release, or `pallet_truck` must be explicitly excluded from release claims.

---

## 2. Search for Cleared `pallet_truck` Validation Footage Disjoint from Training

Inspected `ml/datasets/manifests/sources.yaml`, `ml/datasets/manifests/splits.json` (`v1.0.0`), `benchmarks/warehouse_reference.json`, and `D:\Organized\Projects\FrameFlux\frameflux\.models\`:

| Source / Group | Split / Status | `pallet_truck` | Eligible for `valid`? | Finding |
|---|---|---|---|---|
| `smartspaces-warehouse-026-cam0` (`grp_smartspaces_026_cam0`) | `val` (`CC BY 4.0`, local) | `0` | Already in `valid` | `real-camera-026-0000-contact.jpg` confirms `0` `pallet_truck` |
| `taltech-camera1` (`grp_taltech_cam1`) | `dev` (`MIT`, local) | `0` | Already in `valid` | `Camera1-contact.jpg` confirms `0` `pallet_truck` |
| `taltech-aisle-close-crop` (`grp_taltech_cam1`) | `dev` fixture (`train: false`) | `0` | No (derived dev crop) | Same group as `Camera1.mp4` and tuned crop |
| `Warehouse_017` (`grp_smartspaces_017`) | `train` (`CC BY 4.0`) | `600` (in `train`) | **No** (in `train`) | Already used for training |
| `Warehouse_022` (`grp_smartspaces_022`) | `train` (`CC BY 4.0`) | `0` | **No** (in `train`) | Already used for training |
| `Warehouse_027` (`grp_smartspaces_027`) | `K.1` held-out `test` | — | **Forbidden** | Must remain completely out of fitting and tuning |
| `Warehouse_025` (`grp_smartspaces_025`) | Optional secondary `test` | — | **Forbidden** | Listed in `FORBIDDEN_GROUPS` |
| `Warehouse_026/Camera_0001..0003` | Excluded companion cameras | — | Not local / same facility | Companion cameras of `grp_smartspaces_026_cam0` |
| `tum-fml-loco`, `roboflow-universe-logistics` | `pending_ml1_2_review` | Unknown | **No** (`retrieve/evaluate/train: false`) | Not downloaded or license-cleared |
| `imageai-traffic-demo` (`public/demo.mp4`) | Quarantined | `0` | **No** | Non-warehouse traffic footage |

**Result:** No cleared local source with `pallet_truck` exists disjoint from `train` (`grp_smartspaces_017`, `grp_smartspaces_022`) and `test` (`grp_smartspaces_027`, `grp_smartspaces_025`).

**Smallest Acquisition / Clearance Action to Close `pallet_truck` in `valid`:**
- Acquire and clear **one** camera-disjoint `CC BY 4.0` SmartSpaces scene not in `train` (`017`/`022`), `test` (`027`/`025`), or CT2.5 twin pairs — e.g., `MTMC_Tracking_2026/train/Warehouse_018` (`grp_smartspaces_018`) or `Warehouse_019` (`grp_smartspaces_019`) from `nvidia/PhysicalAI-SmartSpaces` (`d38193be60906679124732a4be9a6516821e2bed`, `CC BY 4.0`).
- Verify `PalletTruck` instances in its upstream `ground_truth.json`, register the group in `ml/datasets/manifests/sources.yaml` and `ALLOWED_VAL_GROUPS` in `ml/training/detection/ml5_colab_helpers.py` (never `train`), and extract/review `valid` frames covering `pallet_truck`, `pallet`, and `box`.

---

## 3. Validation & Release Preflight on `release_candidate_ml5_bundle_v2`

- **Bundle Directory:** `C:\Users\DELL\AppData\Local\Temp\frameflux-cvat-pilot\release_candidate_ml5_bundle_v2`
- **Archive:** `C:\Users\DELL\AppData\Local\Temp\frameflux-cvat-pilot\release_candidate_ml5_bundle_v2.zip`
  - **Verified SHA-256:** `9e898e71c66150187df688b0343e463b4c1b30861284b7dc199fe44d895cc38b`
  - **Archive Layout:** `1,416` entries, top-level `['dataset_clearance.json', 'exploratory_clearance.json', 'train', 'valid']`; train/val-only packaging (`test/` absent; `0` `Warehouse_027` or `Warehouse_025` files; `cvat_credentials_included: false`).

### 3.1 Release Preflight Command & Exact Output
```powershell
python -m ml.training.detection.ml5_colab_helpers --mode release --bundle-dir "C:\Users\DELL\AppData\Local\Temp\frameflux-cvat-pilot\release_candidate_ml5_bundle_v2"
```
- **Exit Code:** `1` (**FAIL — expected governance gate**)
- **Exact Output:**
  ```text
  RELEASE PREFLIGHT FAILED (1 issue(s)):
   - dataset_clearance.json must record human_reviewed_pallet_labels == True (got False); use ml5_rfdetr_nano_exploratory.ipynb for unreviewed smoke runs
  ```
- **Failure Owner:** **Human reviewer / ML data owner (`ml`)** to complete human review of `ml/datasets/labels/ml5_human_review_packet.json`, set `human_reviewed_pallet_labels: true` in `dataset_clearance.json`, and record `reviewed: true` before release Colab training.

### 3.2 Exploratory Preflight & `prepare_rfdetr_coco_view` Verification
- **Exploratory preflight (`--mode exploratory_smoke`):** Exit code `0`:
  `PREFLIGHT ACCEPTED (exploratory_smoke): train=1400 imgs/9667 anns, valid=12 imgs/83 anns, human_reviewed_pallet_labels=False`
- **Release `prepare_rfdetr_coco_view` probe** (run in an isolated temporary copy with `human_reviewed_pallet_labels=True`, `mask_ignored_regions=True`, `create_loader_test_split=True`, `run_mode="release"`):
  - `excluded_annotations`: `{'train': {'ignore': 106, 'unknown': 125}, 'valid': {'ignore': 16}}`
  - `ignore_positive_overlaps`: `55` overlaps detected with `UserWarning`; original pixels inside overlapping positive boxes were preserved during neutral gray `(124, 116, 104)` masking.
  - Retained positive annotations: `train` `1,400` images / `9,667` annotations (`10` canonical categories); `valid` `12` images / `83` annotations.
  - RF-DETR loader placeholder: `test/` copied from `valid/` (`12` images / `83` annotations, `rfdetr_test_loader: {'source': 'valid', 'evaluation_enabled': False}`), `release_prep_manifest.json` written, `0` `Warehouse_027` files.
