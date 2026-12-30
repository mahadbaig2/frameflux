# Subagent C Wave 11 — `Warehouse_022` Training-Label QA, `v3` Batch Exports & `v2` Release-Input Bundle

**Branch:** `work/warehouse-c-wave11` (from `origin/dev` `20c9f230d3046d2ea6f68b8a46a34f64580ddc20`)  
**Human Attestation Status:** `human_reviewed_pallet_labels: false`, `human_reviewed_frames: 0` (`ML.5` / `S2` remain `blocked` pending genuine human sign-off)  
**Registry Isolation:** `ml/registry/detector_release.yaml` untouched  
**Split Isolation:** `0` frames from `grp_smartspaces_027` (`Warehouse_027`), `grp_smartspaces_025`, or `aisle-close.mp4` in `train` or `valid`

---

## 1. Environment & Baseline Preservation

- Docker Desktop (`dockerDesktopLinuxEngine`) was offline during Wave 11, so all QA, overlay rendering, `v3` COCO exports, and `v2` bundle packaging ran offline against `%TEMP%\frameflux-cvat-pilot\exports\batch_001..004_v2_coco.zip` and `%TEMP%\frameflux-cvat-pilot\release_candidate_ml5_bundle_v1`.
- Baseline `%TEMP%\frameflux-cvat-pilot\release_candidate_ml5_bundle_v1` and `release_candidate_ml5_bundle_v1.zip` (`sha256=1b3bda4a7c34ac78b5a09568da24ae395506346e1ada50588c3cbfbe3a3e2e0`) were preserved completely untouched.

---

## 2. Programmatic & Visual QA Across `Warehouse_022` `batch_001..004` (`800` frames)

1. **Full-Dataset Programmatic & Pixel-Stability Audit (`800` frames):**
   - `Camera_0000` (`batch_001`, 196 frames): whole-frame MAE vs `f000000` `<= 5.65`, `0` box MAE spikes (`> 15`), `0` dynamic occlusions (`cov > 0.25`).
   - `Camera_0001` (`batch_001` tail + `batch_002`, 196 frames): whole-frame MAE up to `17.82` between `f000000` and `f001886+`; visual inspection confirmed overhead warehouse lights turning on, with pixel-for-pixel rack alignment and `0` moved inventory.
   - `Camera_0002` (`batch_002` tail + `batch_003`, 196 frames): whole-frame MAE `<= 4.31`, `17` box MAE spikes (`> 15`) all caused by walking persons partially occluding `[475, 445, 140, 50]` (`pallet`), with `cov < 0.50` (`max 0.493` at `f007268` and `f008234`).
   - `Camera_0003` (`batch_003` tail + `batch_004`, 196 frames): whole-frame MAE `<= 4.87`, `6` box MAE spikes (`> 15`) from partial pedestrian occlusion (`cov <= 0.411`).
   - `0` `<8 px` non-ignore/non-unknown boxes, `0` out-of-bounds boxes, and `0` `ignore`/`unknown` overlaps (`IoU > 0.5`) across all `4` batches.

2. **Resolution of `grp_smartspaces_022_Camera_0002_f007314.jpg` Duplicate `person`:**
   - Visually inspected `f007314_full.jpg` and `f007314_crop_5186_5189.jpg`: single person in white vest/cap (`IoU = 0.863`).
   - **Kept** `id=5186` (`batch_003` `id=1555`, `[1172.0, 173.0, 46.0, 139.0]`) covering the full person from cap to feet.
   - **Removed** `id=5189` (`batch_003` `id=1558`, `[1172.0, 170.0, 47.0, 128.0]`) which clipped the feet at the bottom.
   - Visually audited all `26` same-class `person` pairs with `IoU > 0.50` across `batch_001..004` via `wave11_overlays/all_26_dups_sheet.jpg`; confirmed remaining pairs are crossing/occluding tracks and preserved them.

3. **Strict Provenance Ledger (Programmatic vs Agent Visual vs Human Review):**
   - **Wave 11 full-frame visually checked (`20` `Warehouse_022` frames, `192` total shapes / `99` `pallet`/`box` shapes):**
     - `v2` `train` image IDs: `[29, 127, 224, 225, 228, 266, 358, 390, 420, 423, 543, 575, 576, 596, 614, 617, 667, 725, 794, 828]`
     - Filenames: `Camera_0000` (`f000046`, `f004646`, `f009154`), `Camera_0001` (`f000000`, `f000138`, `f001886`, `f004370`, `f008164`, `f009216`), `Camera_0002` (`f000184`, `f005796`, `f007268`, `f007314`, `f008234`, `f009062`), `Camera_0003` (`f000092`, `f001748`, `f004416`, `f007590`, `f009154`).
   - **Propagated-only (not full-frame visually inspected in Wave 11):** `780` `Warehouse_022` frames (`3,897` `pallet`/`box` shapes).
   - **Genuine human review:** `0` frames (`human_reviewed_pallet_labels: false`).

---

## 3. Versioned Exports (`v3`) & Rebuilt Bundle (`release_candidate_ml5_bundle_v2`)

| Artifact | Path | SHA-256 |
|---|---|---|
| `batch_001_v3_coco.zip` | `%TEMP%\frameflux-cvat-pilot\exports\batch_001_v3_coco.zip` | `973db14cef8b7f81df6bf2be318aafbaf2949aedbf6c7adc629c783c3c0bd8b6` |
| `batch_002_v3_coco.zip` | `%TEMP%\frameflux-cvat-pilot\exports\batch_002_v3_coco.zip` | `280b4d540c03a70227adf5523f46ab564b54648677348630d654e00a81cb7953` |
| `batch_003_v3_coco.zip` | `%TEMP%\frameflux-cvat-pilot\exports\batch_003_v3_coco.zip` | `9e211008aa1d1759a479da4c70ca001d3a44a153a7647585ab2c8afdee7f3603` |
| `batch_004_v3_coco.zip` | `%TEMP%\frameflux-cvat-pilot\exports\batch_004_v3_coco.zip` | `dd900e93cb9d57cd969cf187c921bd067bea8be9f77d646f79d9ecbda2cd217f` |
| `release_candidate_ml5_bundle_v2.zip` | `%TEMP%\frameflux-cvat-pilot\release_candidate_ml5_bundle_v2.zip` | `9e898e71c66150187df688b0343e463b4c1b30861284b7dc199fe44d895cc38b` |

- **Before (`v1`) vs After (`v2`) Counts:**
  - `train`: `1,400` images, `9,899 -> 9,898` total annotations (`9,668 -> 9,667` trainable; `person: 3,849 -> 3,848`; `box: 2,199`, `pallet: 1,797`, `forklift: 1,223`, `pallet_truck: 600`, `unknown: 125`, `ignore: 106`).
  - `valid`: `12` images, `99` total annotations (`83` trainable; `pallet: 40`, `box: 16`, `person: 15`, `forklift: 12`, `ignore: 16`).
- **Preflight Checks (`ml.training.detection.ml5_colab_helpers`):**
  - `--mode exploratory_smoke --prepare-dir ... --archive-zip ...`: `PREFLIGHT ACCEPTED (exploratory_smoke)` (`excluded={'train': {'ignore': 106, 'unknown': 125}, 'valid': {'ignore': 16}}`).
  - `--mode release`: `RELEASE PREFLIGHT FAILED (1 issue(s))` — rejected **solely** on `dataset_clearance.json must record human_reviewed_pallet_labels == True (got False)`.

---

## 4. Human Attestation Handoff

Per `FRAMEFLUX_WAREHOUSE_IMPLEMENTATION_SPEC.md` §§19.3–19.4 (`ML.2`, `ML.3`, `ML.5`, `S2`), §20.3 (`OP.2.3`), and `ml/training/detection/ml5_colab_helpers.py`:
1. Start Docker Desktop + CVAT (`http://127.0.0.1:8080`) and import `batch_001..004_v3_coco.zip` into CVAT Tasks `#6..#9`.
2. A qualified human reviewer must inspect the `780` propagated-only `Warehouse_022` frames (and `grp_smartspaces_017` / `valid` frames), then set `human_reviewed_pallet_labels: true` in `dataset_clearance.json` and `reviewed: true` in `ml/datasets/manifests/sources.yaml`.
