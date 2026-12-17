# Milestone C.3 — Warehouse Detector Benchmark & Selection (`ML.4` + `ML.5` + `OP.3`)

Status: **COMPLETED — Retain `mobilenet-ssd` (`MIT`) as distributable CPU baseline; keep `roboflow:rfdetr-nano` (`Apache-2.0`) opt-in; trigger conditional `ML.5` for warehouse classes**
Starting `origin/dev` SHA: `ab2f26c843e2633540094561582dea7509ef43eb` (PR #2 merge of `work/warehouse-integration-2`, Alembic head `a5f131caadad`)
Work branch: `work/warehouse-c3`
Host environment: Windows, 12th Gen Intel Core i7-1265U (10C/12T), 31.44 GB RAM, no NVIDIA GPU, Docker `29.10.1` / Compose `v5.8.1`, Python `3.12.16`.

> **Evidence Scope:** Per `ml/datasets/manifests/splits.json` (`v1.0.0`, `held_out_test_shortfall: true`), the current corpus has `0` independent held-out `test` recordings. All accuracy results below are **development (`dev`, `dev_crop`) and validation (`val`) evidence only**.

---

## 1. Candidate Comparison Matrix

| Candidate (`model_id`) | Adapter / Runtime | Weight Revision & SHA-256 | Input & Preprocessing | Warehouse Classes (`forklift`, `pallet`) | License & Distribution |
|---|---|---|---|---|---|
| `mobilenet-ssd` | `MobileNetSSDAdapter` (`opencv-python==4.12.0.88` DNN Caffe) | `caffe-52eed8be8052` (`52eed8be80522c152a17fb56740de705b79881bde1a167e0e747310523685fc7`) | `300x300` BGR resize | **Unsupported** (20 VOC classes only) | `MIT` (distributable baseline) |
| `warehouse-loco` | `WarehouseDetector` (`onnxruntime==1.32.0`) | `loco-3760e6c7dac8` (`3760e6c7dac8016e6bbf3038487281282380d72f22660fc58a5b42329d4370f8`) | `640x640` letterbox | **Supported** (`forklift`, `pallet`, `pallet_truck`, `stillage`, `small_load_carrier`) | `AGPL-3.0` (benchmark-only; quarantined) |
| `roboflow:rfdetr-nano` | `RoboflowInferenceAdapter` (`roboflow-inference-server-cpu:1.10.2@sha256:e39d2f1b...`) | `coco/38` (`5362b72bfb9f01d2e0b8cba2048d932c`), `weights.onnx` (`479d018567c73d71db16690379d68567b0a70428769020a05481ef96fb595f8d`) | `1920x1080` client -> `384x384` server resize | **Unsupported** (80 COCO classes only) | `Apache-2.0` (opt-in service) |

---

## 2. Accuracy & Class Coverage (`benchmarks/warehouse_reference.json`, IoU >= 0.25)

Full frames (`val`, `dev`) and the tuned development crop (`dev_crop`) are reported separately. Because `warehouse_reference.json` contains `9` sparsely annotated frames (`22` total GT instances) and `mobilenet-ssd` / `roboflow:rfdetr-nano` lack warehouse classes, full COCO `mAP@.5` / `mAP@.5:.95` is not computed; exact per-class precision/recall and spatial matches are reported instead.

| Candidate | Recording (`Split`, Res, Threshold) | Spatial Matches (Any Class) | Unmatched Preds | `forklift` (P / R) | `pallet` (P / R) |
|---|---|---|---|---|---|
| `mobilenet-ssd` | `real-camera-026-0000` (`val`, `1920x1080`, `0.25`) | `1 / 12` | `5` | Unsupported (`gt=4`) | Unsupported (`gt=8`) |
| `mobilenet-ssd` | `Camera1-full` (`dev`, `1920x1080`, `0.18`) | `0 / 2` | `1` | Unsupported (`gt=1`) | Unsupported (`gt=1`) |
| `mobilenet-ssd` | `aisle-close-crop` (`dev_crop`, `300x830`, `0.18`) | `4 / 8` | `1` | Unsupported (`gt=4`) | Unsupported (`gt=4`) |
| `warehouse-loco` | `real-camera-026-0000` (`val`, `1920x1080`, `0.25`) | `7 / 12` | `6` | `1.000 / 1.000` (`4/4`) | `0.375 / 0.375` (`3/8`, `5` FP, `5` FN) |
| `warehouse-loco` | `Camera1-full` (`dev`, `1920x1080`, `0.18`) | `0 / 2` | `3` | `0.000 / 0.000` (`0/1`) | `0.000 / 0.000` (`0/1`) |
| `warehouse-loco` | `aisle-close-crop` (`dev_crop`, `300x830`, `0.18`) | `3 / 8` | `3` | `0.000 / 0.000` (`0/4`) | `0.500 / 0.750` (`3/4`, `3` FP, `1` FN) |
| `roboflow:rfdetr-nano` | `real-camera-026-0000` (`val`, `1920x1080`, `0.25`) | `0 / 12` | `3` | Unsupported (`gt=4`) | Unsupported (`gt=8`) |
| `roboflow:rfdetr-nano` | `Camera1-full` (`dev`, `1920x1080`, `0.18`) | `1 / 2` | `3` | Unsupported (`gt=1`) | Unsupported (`gt=1`) |
| `roboflow:rfdetr-nano` | `aisle-close-crop` (`dev_crop`, `300x830`, `0.18`) | `5 / 8` | `18` | Unsupported (`gt=4`) | Unsupported (`gt=4`) |

- **Small-object & domain-gap failures (`warehouse-loco`):** Misses distant `real_pallet_2` (`0.085 x 0.070` rel) in all 4 `val` frames, misses `sim_pallet_1` (`0.055 x 0.095` rel) in `Camera1-full`, and misses `4/4` synthetic blue forklifts in `aisle-close-crop`.

---

## 3. Latency, Throughput & Resource Benchmark (`1920x1080`, `batch=1`, `warmup=20`, `count=100`)

Measured on `real-camera-026-0000.mp4` (`1920x1080`) using `benchmarks/warehouse_detector_compare.py` (saved to `reports/C.3/c3_detector_compare.json`, SHA-256 `2CBF3686404A5017E24C6F3E7F651F1F1F3AB5C18C7617E85D9F5FD67E74705D`):

| Candidate | Cold Load (ms) | Detector `p50` / `p95` (ms) | Server `p50` / `p95` (ms) | `VisionEngine` `p50` / `p95` (ms) | `VisionProcess` 10-Frame FPS | Memory |
|---|---|---|---|---|---|---|
| `mobilenet-ssd` | `81.39` | `86.71 / 125.22` (`10.91 FPS`) | — | `88.73 / 127.96` (`10.66 FPS`) | `8.471 FPS` (`p50=112.37 ms`) | Host RSS `876.67 MB` |
| `warehouse-loco` | `94.18` | `112.37 / 138.55` (`8.59 FPS`) | — | `113.96 / 140.27` (`8.47 FPS`) | `7.307 FPS` (`p50=132.51 ms`) | Host RSS `903.50 MB` |
| `roboflow:rfdetr-nano` | `15.93` | `268.30 / 356.56` (`3.58 FPS`) | `233.44 / 320.81` | `271.17 / 359.23` (`3.54 FPS`) | `3.269 FPS` (`p50=292.17 ms`) | Host RSS `912.71 MB` + Container `1.359 GiB / 4 GiB` |

---

## 4. Detector Decision (`ML.4` + `ML.5` Scope)

1. **Retain `mobilenet-ssd` (`MIT`) as the distributable default (`FRAMEFLUX_DEFAULT_MODEL=mobilenet-ssd`, `FRAMEFLUX_DETECTOR_BACKEND=legacy`):** Neither permissive candidate (`mobilenet-ssd`, `roboflow:rfdetr-nano`) detects `forklift` or `pallet`, while `warehouse-loco` is `AGPL-3.0` benchmark-only and misses `4/4` synthetic forklifts and `5/8` real-camera pallets.
2. **Keep `roboflow:rfdetr-nano` (`Apache-2.0`) as the validated opt-in CPU service (`3.27 FPS` worker throughput, clearing the `2 FPS` target):** Provides the deployment path for a fine-tuned permissive detector without `supervision` dependency conflicts.
3. **Evidence-driven `ML.5` plan (deferred until data acquisition):** Provision `>= 1k–3k` license-cleared, multi-camera warehouse images (`forklift`, `pallet`, `pallet_truck`, `person`, `box`) plus independent held-out `test` cameras (`K.1`), fine-tune `RFDETRNano` (`Apache-2.0`) on GPU, and re-benchmark with `benchmarks/warehouse_detector_compare.py` before any default switch.

---

## 5. `OP.3` Provenance, Rollback & Verification

- **Fail-closed SHA-256 verification:** Passing corrupted weights to `WarehouseDetector` raised `MissingArtifactError("Warehouse detector checksum mismatch")`.
- **Rollback verification:** Failed `roboflow:rfdetr-nano` load (`http://127.0.0.1:1`) raised `MissingArtifactError` explicitly and cleanly recovered to `mobilenet-ssd` (`caffe-52eed8be8052`).
- **Inputs for `D.1`:** `SessionTracker` + `TemporalEventEngine` verified against `mobilenet-ssd`, `warehouse-loco` (`class_smoothing=True`), and `roboflow:rfdetr-nano` (`35` vision tests, `test_warehouse_eval.py` tracking metrics).

| Check | Command | Exit | Outcome |
|---|---|---|---|
| C.3 3-Candidate Benchmark | `.venv\Scripts\python.exe -m benchmarks.warehouse_detector_compare --roboflow-endpoint http://127.0.0.1:9003 --warmup 20 --count 100 --out .models/warehouse/c3_detector_compare.json` | `0` | Passed; saved `reports/C.3/c3_detector_compare.json` |
| Vision & API Regression | `.venv\Scripts\python.exe -m pytest vision/tests/ backend/tests/test_api.py -q` | `0` | `38 passed, 1 skipped` (live Roboflow test skipped without `FRAMEFLUX_ROBOFLOW_TEST_ENDPOINT`; `1` Starlette httpx warning) |
| Lint & Diff Check | `.venv\Scripts\ruff.exe check benchmarks/warehouse_detector_compare.py` + `git diff --check` | `0` | All checks passed; clean diff |
