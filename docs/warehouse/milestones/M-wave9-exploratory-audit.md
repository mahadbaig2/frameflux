# Wave 9 ML.5 Exploratory Smoke Audit (`M-wave9`)

- **Author:** Subagent M (`work/warehouse-m-wave9`)
- **Date (UTC):** `2026-12-30`
- **Baseline Branch / SHA:** `origin/dev` (`56b857c7343c4d6434e6c198b04030a6fb41f647`)
- **Run Mode & Governance:** `exploratory_smoke`, `release_eligible: false`, `human_reviewed_pallet_labels: false`, `registry_target: null`
- **Scope Statement:** Pipeline-smoke verification only (Colab GPU training, checkpoint/resume, `ignore`/`unknown` exclusion, ONNX export, and CPU shape/execution smoke). Not a generalization benchmark and not eligible for `ML.5` / `S2` release promotion or `ml/registry/detector_release.yaml` registration.

---

## 1. Run Execution & Log Reconciliation

The completed Colab L4 (`22.03 GiB` VRAM, CUDA `12.4`) exploratory smoke run executed in two sessions on `2026-12-30`:

1. **Initial Session (`17:32–17:36 UTC`):**
   - Preflight accepted `1,400` train images (`7,115` raw annotations; `5,696` trainable after excluding `1,294` `ignore` and `125` `unknown` annotations, with `mask_ignored_regions=True`) and `4` valid images (`12` trainable annotations: `4` `forklift`, `8` `pallet`), with `valid/` copied to `test/` solely as an RF-DETR `1.2.1` dataloader placeholder (`run_test=False`, zero `Warehouse_027` inputs).
   - Completed Epoch `0` (`175` steps, `batch_size=4`, `grad_accum_steps=2`, `resolution=384`, `seed=42`) and saved `checkpoint.pth` and `checkpoint0000.pth`.
   - Crashed during Epoch `0` validation in `rfdetr.engine.coco_extended_metrics` with `TypeError: only 0-dimensional arrays can be converted to Python scalars` at `int(np.argwhere(np.isclose(iou_thrs, 0.50)))` under `numpy==2.4.6` (prior to appending an Epoch `0` line to `log.txt`).
2. **Resumed Session (`17:37–17:40 UTC`):**
   - Applied the `.item()` scalar-conversion fix to `rfdetr.engine.coco_extended_metrics` and resumed from `checkpoint.pth` with `run_test=False`.
   - Completed Epochs `1` and `2` cleanly, producing `checkpoint0001.pth`, `checkpoint0002.pth`, `checkpoint_best_ema.pth`, `checkpoint_best_regular.pth`, `checkpoint_best_total.pth`, `log.txt` (2 JSON lines: `epoch=1` and `epoch=2`), and `results.json`.
   - **Recorded Metrics (Smoke Only, `4` val images):**
     - `epoch=1`: `train_loss=3.0455`, `test_loss=7.3151`, `test_results_json.map=0.3409`, `ema_test_results_json.map=0.3075`
     - `epoch=2` / `results.json`: `train_loss=2.9316`, `test_loss=7.9429`, `map@50=0.3625` (`map@50:95=0.2026`, `precision=0.5`, `recall=0.5`; `forklift` `map@50=0.7250`, `pallet` `map@50=0.0`).
3. **ONNX Export & CPU Smoke:**
   - Exported `checkpoint_best_ema.pth` at `resolution=384`, opset `17` to `rfdetr_nano_warehouse_exploratory.onnx`.
   - Colab output reported `pt_count=7` PyTorch detections on `valid[0]` (`threshold=0.25`) and `ort_outputs=[(1, 300, 4), (1, 300, 10)]` from `onnxruntime` `CPUExecutionProvider`. Recorded as a shape/execution smoke check only, **not** a numerical parity check.

---

## 2. Artifact Integrity & SHA-256 Audit

| Artifact | Size (bytes) | SHA-256 |
|---|---:|---|
| `ml5_exploratory_evidence_bundle.zip` | `99,758,868` | `a23b73c969aac43525ba94c3d2e0328cd12f9e6c3f89be1020da171819550c0d` |
| `rfdetr_nano_warehouse_exploratory.onnx` | `116,356,446` | `300fbde9e19df6f028c6298a9b3fd2d4d151dda3958b58d0e53355f5c39a204a` |
| `checkpoint_best_ema.pth` | `362,779,397` | `73382a535effed7255fd624d89df67c145fa85c28dddb97b02c9479291897e8e` |
| `checksums_exploratory.json` (in bundle) | `316` | `8d87bc202197a5ed0d6f63cd1e494bcebcdd8a6e00ad490e082e4866e38e2e63` |
| `train_config_exploratory.json` (in bundle) | `1,043` | `cbcd5aa9c41339856ff2a5f6ebbb31c46566ffd5ec22ebe8b3c922f33b72167d` |
| `exploratory_run_metadata.json` (in bundle) | `350` | `6ec44cb3e1e9df6f028c6298a9b3fd2b4d11b8cf507d2f84291aa8f16d82ca7f3b` |
| `exploratory_prep_manifest.json` (in bundle) | `1,792` | `23816c660619ac91e9ccf9ad6f00651e28d2c98f856394581b8c1694976f528b` |
| `pip_freeze_exploratory.txt` (in bundle) | `14,533` | `5f2f50ee5ba6ffba43b824e9caff2c9606e30e4f1d5344ec14ff5b29b58ebefe` |
| `log.txt` (in bundle) | `9,433` | `ab550c2f7bea1bb098401089455d04912d2bf5bab4a0eb32c7c2d2a95c894948` |
| `results.json` (in bundle) | `407` | `e81cfe3688eb009bff276156a9f15a481be7e62af1b6ef295c1ba9c4fb9a2ce2` |

- `checksums_exploratory.json` matches both `checkpoint_best_ema.pth` and `rfdetr_nano_warehouse_exploratory.onnx`.
- Local `onnx.checker.check_model` passed on `rfdetr_nano_warehouse_exploratory.onnx` (opset `17`, input `input: [1, 3, 384, 384]`, outputs `dets: [1, 300, 4]` and `labels: [1, 300, 10]`), and local `onnxruntime` CPU dummy execution returned `[(1, 300, 4), (1, 300, 10)]`.

---

## 3. Verified Colab Package Versions (`pip_freeze_exploratory.txt`)

- `rfdetr==1.2.1`
- `transformers==4.51.3`
- `peft==0.15.2`
- `torch==2.6.0`
- `torchvision==0.21.0`
- `onnx==1.18.0`
- `onnxruntime==1.21.0`
- `supervision==0.25.1`
- `numpy==2.4.6`
- `pycocotools==2.0.11`
- `timm==1.0.32`
- `scipy==1.16.3`
- `albumentations==2.0.8`

---

## 4. Fixes Integrated Back Into the Repository

- **`ml/training/detection/ml5_colab_helpers.py`:**
  - Updated `PINNED_PACKAGES` to the verified Colab versions (`rfdetr[onnxexport]==1.2.1`, `transformers==4.51.3`, `peft==0.15.2`, `torch==2.6.0`, `torchvision==0.21.0`, `onnx==1.18.0`, `onnxruntime==1.21.0`, `supervision==0.25.1`).
  - Added `create_loader_test_split: bool = True` to `prepare_rfdetr_coco_view()` to copy `valid/` to `test/` for RF-DETR `1.2.1`'s dataloader while keeping `Warehouse_027` excluded.
  - Added `apply_rfdetr_numpy_scalar_patch()` to scope and apply the `.item()` fix in `rfdetr.engine.coco_extended_metrics` reproducibly and report when active.
- **`ml/notebooks/ml5_rfdetr_nano_exploratory.ipynb`:**
  - Integrated `torchaudio` uninstall + `subprocess.run(..., check=True)` pinned dependency installation + `RFDETRNano` import verification before dataset prep, actionable Drive ZIP missing-file diagnostics, `test/` loader placeholder, `run_test=False` in both train and resume, `apply_rfdetr_numpy_scalar_patch()` before train and resume, and `resolution=TRAIN_CONFIG["resolution"]` in train/resume/export.
  - Removed the stray root copy `ml5_rfdetr_nano_exploratory_fixed.ipynb` from `56b857c`.
  - Preserved `ml/notebooks/ml5_rfdetr_nano_train.ipynb`'s `human_reviewed_pallet_labels is True` guard untouched.
- **`ml/tests/test_ml5_exploratory.py`:**
  - Added unit tests for `rfdetr_test_loader` (`test/` placeholder), `apply_rfdetr_numpy_scalar_patch()`, and updated notebook/pin assertions.

---

## 5. Verification Matrix: Live Colab Evidence vs Local-Only Checks

| Check | Scope / Evidence Type | Result |
|---|---|---|
| Colab L4 GPU training (epochs 0–2), Drive checkpoint/resume, ONNX export, CPU shape smoke | **Live Colab Evidence** (recovered artifacts + `log.txt` + `results.json`) | Passed (after `.item()` patch on resume) |
| Evidence bundle SHA-256 & `checksums_exploratory.json` verification | **Local Check** (on recovered Drive artifacts) | Passed |
| `onnx.checker.check_model` + `onnxruntime` CPU dummy shape run | **Local Check** (on recovered ONNX) | Passed (`[(1, 300, 4), (1, 300, 10)]`) |
| `pytest ml/tests/test_ml5_exploratory.py ml/tests/test_cvat_train_tasks.py` | **Local-Only Check** (synthetic COCO + synthetic `coco_extended_metrics` module) | Passed |
| `ruff check` on `ml/training/detection/ml5_colab_helpers.py` and `ml/tests/test_ml5_exploratory.py` | **Local-Only Check** | Passed |
