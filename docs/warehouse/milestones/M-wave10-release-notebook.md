# Wave 10 ML.5 Release Colab Notebook (`M-wave10`)

- **Author:** Subagent M (`work/warehouse-m-wave10`)
- **Date (UTC):** `2026-12-30`
- **Scope:** Updated `ml/notebooks/ml5_rfdetr_nano_train.ipynb` and `ml/training/detection/ml5_colab_helpers.py` so the release-grade ML.5 training notebook is executable end-to-end while preserving all governance gates (`human_reviewed_pallet_labels is True`, `split_independence_verified is True`, `zero_warehouse_027_verified is True`, zero `Warehouse_027` inputs).

---

## 1. Key Updates in `ml/notebooks/ml5_rfdetr_nano_train.ipynb` & `ml5_colab_helpers.py`

1. **Verified Colab Package Pins & Fail-Fast Setup:**
   - Carried over verified pins: `rfdetr[onnxexport]==1.2.1`, `transformers==4.51.3`, `peft==0.15.2`, `torch==2.6.0`, `torchvision==0.21.0`, `onnx==1.18.0`, `onnxruntime==1.21.0`, `supervision==0.25.1`.
   - Uses `subprocess.run(..., check=True)` for `torchaudio` compatibility uninstall, pinned pip installation (`--only-binary=onnx,onnxruntime`), `pip freeze` capture (`/content/pip_freeze.txt`), and `RFDETRNano` import preflight before dataset preparation.
2. **Release Preflight & `ignore`/`unknown` Masking (`prepare_rfdetr_coco_view`):**
   - Added `preflight_release_bundle()` in `ml/training/detection/ml5_colab_helpers.py` requiring `dataset_clearance.json` with `human_reviewed_pallet_labels == True`, `split_independence_verified == True`, `zero_warehouse_027_verified == True`, `cvat_credentials_included == False`, and non-leaking `train`/`valid` splits.
   - Release path calls `prepare_rfdetr_coco_view(..., mask_ignored_regions=True, create_loader_test_split=True, run_mode="release")`:
     - Excludes `ignore` and `unknown` categories and annotations from `train`/`valid` `_annotations.coco.json`.
     - Masks `ignore`/`unknown` regions in `train` images with neutral ImageNet mean gray `(124, 116, 104)` **and restores original pixels inside any overlapping retained positive bounding boxes** (emitting a `UserWarning` and recording `ignore_positive_overlaps` in `release_prep_manifest.json`) so masking cannot erase retained positive instances.
     - Copies `valid/` to `test/` as RF-DETR `1.2.1`'s dataloader placeholder with `run_test=False` in both train and resume. `Warehouse_027` is never included.
3. **Training, Resume & Isolated Release Outputs:**
   - Applies `apply_rfdetr_numpy_scalar_patch()` before both initial training and Drive checkpoint resume (`checkpoint.pth`).
   - Keeps all release outputs isolated from exploratory runs:
     - Drive run directory: `/content/drive/MyDrive/frameflux-ml5/runs/rfdetr_nano_v1`
     - ONNX export: `rfdetr_nano_warehouse_v1.onnx`
     - Evidence bundle: `ml5_release_evidence_bundle.zip`

---

## 2. Checkpoint-to-ONNX Lineage (`checksums.json`) & Post-Training Verification

### 2.1 Tying `checkpoint_best_ema.pth` to `rfdetr_nano_warehouse_v1.onnx`
Section 5 of `ml/notebooks/ml5_rfdetr_nano_train.ipynb` selects `checkpoint_best_ema.pth` (with fallback to `checkpoint_best_total.pth` / `checkpoint.pth`), exports ONNX (`opset_version=17`, `resolution=384`) to `rfdetr_nano_warehouse_v1.onnx`, validates the graph with `onnx.checker.check_model`, and writes `export/checksums.json` containing:
- `checkpoint`: `{"filename": "checkpoint_best_ema.pth", "sha256": "<sha256>"}`
- `onnx`: `{"filename": "rfdetr_nano_warehouse_v1.onnx", "sha256": "<sha256>"}`
- `run_mode: "release"`, `release_eligible: true`, `human_reviewed_pallet_labels: true`, `resolution: 384`, `opset_version: 17`, `canonical_classes`, and `created_at` (UTC).

Both `rfdetr_nano_warehouse_v1.onnx` and `checksums.json` are packaged into `ml5_release_evidence_bundle.zip` alongside `train_config.json`, `release_run_metadata.json`, `release_prep_manifest.json`, `pip_freeze.txt`, `log.txt`, and `results.json`.

### 2.2 Numerical Parity Verification
- **In-Notebook (Colab CPU):** Runs `export_model.model.model.cpu().eval()` and `onnxruntime.InferenceSession(..., providers=["CPUExecutionProvider"])` on the exact preprocessed `float32[1, 3, 384, 384]` tensor (`RGB`, `/255.0`, ImageNet mean/std normalization) from `prepared_release_coco/valid`, asserting finite outputs and printing `dets_max_diff` and `logits_max_diff`.
- **Local Post-Training Verification:** After downloading `ml5_release_evidence_bundle.zip` and `checkpoint_best_ema.pth` (verified via `checksums.json`), run full-`valid` PyTorch vs ONNXRuntime CPU parity comparison confirming `dets` max abs diff `< 1e-4` and `labels` max abs diff `< 1e-3`.

### 2.3 Target CPU Throughput Verification (Windows `i7-1265U`)
1. Extract `rfdetr_nano_warehouse_v1.onnx` to gitignored `.models/warehouse/rfdetr_nano_warehouse_v1.onnx` and verify its SHA-256 against `checksums.json`.
2. Benchmark on `val` (`real-camera-026-0000.mp4`, `1920x1080`) on the target Windows `12th Gen Intel Core i7-1265U` (`31.44 GB RAM`, CPU-only) workstation:
   ```powershell
   .venv\Scripts\python.exe -m benchmarks.warehouse_detector_compare `
     --warmup 20 --count 100 `
     --out .models/warehouse/ml5_detector_compare.json
   ```
3. Confirm `>= 2 FPS` CPU throughput and `forklift`/`pallet` recall gates on `val` before registering the model in `ml/registry/detector_release.yaml` or running the single-shot `K.1` held-out evaluation on `Warehouse_027`.

---

## 3. Release Preflight on C's Wave 10 Bundle (`release_candidate_ml5_bundle_v1`)

- **Bundle Path:** `C:\Users\DELL\AppData\Local\Temp\frameflux-cvat-pilot\release_candidate_ml5_bundle_v1`
- **Archive:** `release_candidate_ml5_bundle_v1.zip` (`sha256: 1b3bda4a7c34ac78b5a09568da24ae395506346e1ada50588c3cbfbe3a3e2e0`)
- **Command:**
  ```powershell
  .venv\Scripts\python.exe -m ml.training.detection.ml5_colab_helpers --mode release --bundle-dir "C:\Users\DELL\AppData\Local\Temp\frameflux-cvat-pilot\release_candidate_ml5_bundle_v1"
  ```
- **Result:** **REJECTED** (exit code `1`)
- **Exact Output:**
  ```text
  RELEASE PREFLIGHT FAILED (1 issue(s)):
   - dataset_clearance.json must record human_reviewed_pallet_labels == True (got False); use ml5_rfdetr_nano_exploratory.ipynb for unreviewed smoke runs
  ```
- **Assessment & Owner:** All technical split, schema, file-integrity, `zero_warehouse_027_verified`, and `split_independence_verified` checks passed on `release_candidate_ml5_bundle_v1`; only the governance gate `human_reviewed_pallet_labels == True` failed as expected prior to human attestation.
- **Next Owner:** **Qualified human reviewer / ML data owner (`ml`)** to complete human review of `ml/datasets/labels/ml5_human_review_packet.json`, set `human_reviewed_pallet_labels: true` in `dataset_clearance.json`, and record `reviewed: true` in `ml/datasets/manifests/sources.yaml` before executing `ml/notebooks/ml5_rfdetr_nano_train.ipynb`.
