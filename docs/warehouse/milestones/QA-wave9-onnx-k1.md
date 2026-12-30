# Wave 9 Warehouse QA: Exploratory ONNX Verification, Parity, CPU Benchmark & `K.1` Readiness

- **QA Reviewer:** `subagent-dqa`
- **Audit Date (UTC):** `2026-12-30`
- **Baseline Branch / SHA:** `origin/dev` (`56b857c7343c4d6434e6c198b04030a6fb41f647`)
- **Machine-Readable Report:** [`reports/QA/wave9_onnx_parity_and_benchmark.json`](../../../reports/QA/wave9_onnx_parity_and_benchmark.json)
- **Scope Boundary:** **Exploratory smoke verification only (`run_mode="exploratory_smoke"`, `release_eligible=false`, `human_reviewed_pallet_labels=false`).** This is strictly separate from release acceptance (`S2`/`S3`) and official `K.1`/`ML.6` held-out scoring.

---

## 1. ONNX Inspection & CPU Inference (`rfdetr_nano_warehouse_exploratory.onnx`)

- **Artifact:** `rfdetr_nano_warehouse_exploratory.onnx`
  - **SHA-256:** `300fbde9e19df6f028c6298a9b3fd2d4d151dda3958b58d0e53355f5c39a204a` (matches `checksums_exploratory.json`)
  - **Graph Validity:** `onnx.checker.check_model` **PASSED**
  - **IR / Opset / Producer:** IR version `8`, Opset `17`, Producer `pytorch 2.6.0`, `1,857` graph nodes
  - **Input Tensor:** `input` — `float32[1, 3, 384, 384]`
  - **Output Tensors:**
    - `dets` — `float32[1, 300, 4]` (`cxcywh_normalized`)
    - `labels` — `float32[1, 300, 10]` (raw logits; sigmoid applied for class probabilities)
- **Canonical 10-Class Order (`exploratory_prep_manifest.json` & `train_config_exploratory.json`):**
  1. `forklift` (`0`)
  2. `pallet` (`1`)
  3. `pallet_truck` (`2`)
  4. `box` (`3`)
  5. `container` (`4`)
  6. `stillage` (`5`)
  7. `person` (`6`)
  8. `truck` (`7`)
  9. `van` (`8`)
  10. `trolley` (`9`)
- **Preprocessing Assumptions (verified against `RFDETRNano.means` / `RFDETRNano.stds`):**
  - Color space: `RGB`, scaled by `1/255.0`
  - Resize: bilinear (`align_corners=False`) to `384x384`
  - Normalization: `mean = [0.485, 0.456, 0.406]`, `std = [0.229, 0.224, 0.225]`
- **CPU Inference on Approved Validation Images (`exploratory_ml5_bundle/valid/`, `4` `grp_smartspaces_026_cam0` `1920x1080` frames):**
  - Verified finite outputs (`dets` `[1, 300, 4]`, `labels` `[1, 300, 10]`) on all 4 frames (`f001218.jpg`, `f001278.jpg`, `f001338.jpg`, `f001398.jpg`) using `onnxruntime==1.32.0` (`CPUExecutionProvider`).
  - Detections above `0.25` sigmoid score were produced on all 4 frames (e.g., `f001218.jpg`: `9` detections >= `0.25`, top classes `truck` `0.707`, `pallet` `0.6986`).

---

## 2. PyTorch vs ONNX Parity Check

- **Method:** Loaded both `checkpoint_best_ema.pth` (`sha256: 73382a535effed7255fd624d89df67c145fa85c28dddb97b02c9479291897e8e`, `epoch=1`) and `checkpoint_best_regular.pth` (`epoch=2`) locally on CPU (`torch==2.15.0+cpu`, `rfdetr` `RFDETRNano.from_checkpoint(..., trust_checkpoint=True, device="cpu")`) and compared `.eval()` outputs against `onnxruntime` on the exact same preprocessed `float32[1, 3, 384, 384]` tensors across all 4 validation frames.
- **Weight Origin Confirmed:** `rfdetr_nano_warehouse_exploratory.onnx` was exported from **`checkpoint_best_ema.pth`**.

| Comparison (4 `valid` frames) | `dets` Max Abs Diff | `dets` Mean Abs Diff | `labels` Max Abs Diff | `labels` Mean Abs Diff |
|---|---|---|---|---|
| **ONNX vs `checkpoint_best_ema.pth`** | **`3.213e-5`** | **`3.489e-7`** | **`6.516e-4`** | **`3.348e-6`** |
| ONNX vs `checkpoint_best_regular.pth` | `0.9515` | `0.1879` | `5.4470` | `0.4347` |

- **Result:** **PASS** — ONNX matches `checkpoint_best_ema.pth` within expected FP32 CPU export tolerances (`< 1e-4` boxes, `< 1e-3` logits).

---

## 3. CPU Throughput Benchmark (Exploratory Smoke Only)

> **Scope Note:** Exploratory CPU measurement on developer workstation hardware; strictly separate from `C.3`/`OP.3` release acceptance.

- **Hardware:** `12th Gen Intel(R) Core(TM) i7-1265U` (`10` physical cores / `12` logical processors, `Windows-11-10.0.26300-SP0`)
- **Runtime:** `onnxruntime==1.32.0` (`CPUExecutionProvider`)
- **Protocol:** `30` warm-up frames, `60` measured frames; `1920x1080` RGB validation frame resized/normalized to `1x3x384x384`

| Thread Setting | Mode | Load (s) | First (ms) | Mean (ms) | p50 (ms) | p95 (ms) | Throughput (FPS) |
|---|---|---|---|---|---|---|---|
| `intra_op_num_threads=3` | Pure ORT (`session.run`) | `0.7068` | `476.359` | `439.069` | `414.638` | `602.429` | **`2.278`** |
| `intra_op_num_threads=3` | End-to-End (preprocess + ORT) | `0.7068` | `407.454` | `433.345` | `421.224` | `527.485` | **`2.308`** |
| `intra_op_num_threads=0` (ORT default) | Pure ORT (`session.run`) | `0.7534` | `283.743` | `357.198` | `336.123` | `468.056` | **`2.800`** |
| `intra_op_num_threads=0` (ORT default) | End-to-End (preprocess + ORT) | `0.7534` | `365.645` | `367.355` | `367.509` | `387.212` | **`2.722`** |

---

## 4. `Warehouse_027` (`K.1` / `ML.6`) Readiness Re-Validation

Re-ran `scripts/warehouse/validate_k1_heldout_inputs.py` against `k1_warehouse027_agent_reviewed_v1.json`:

- **`ready_for_heldout_run`:** `false`
- **`missing_inputs`:** `["reports/ML.6/k1_heldout_predictions.json (not provided)"]`
- **`manifest_validation`:** `valid: false`, `sequence_count: 2`, `error_count: 3`
  - Only the 3 expected `unreviewed_annotations` gates (`manifest`, `22222222-2222-4222-8222-222222220270`, `22222222-2222-4222-8222-222222220271` all have `reviewed=false`).
  - `0` schema, timestamp, lineage, split-isolation, taxonomy, or zone-geometry errors.
- **`detector_readiness`:**
  - Default `champion` (`mobilenet-ssd`): `valid: true`, `ready: false` in this isolated worktree because `.models/deploy.prototxt` and `.models/mobilenet_iter_73000.caffemodel` are untracked local model files absent from the fresh worktree.
  - `--candidate-section opt_in_candidate` (`roboflow:rfdetr-nano`): `valid: true`, `ready: true`, `error_count: 0`, `weights_cache_blob` checksum verified (`479d018567c73d71db16690379d68567b0a70428769020a05481ef96fb595f8d`).
- **Exact Review & Freeze Inputs Still Needed for `K.1` and `ML.6`:**
  1. Formal human review & attestation of `Warehouse_027` (`Camera_0000` + `Camera_0001`, `300` frames) setting `reviewed=true` on packet and both sequences.
  2. Immutable bump of `ml/datasets/manifests/splits.json` to `v2.0.0` freezing `grp_smartspaces_027` in `test` (`0` overlap with `train`/`val`/`dev`).
  3. Frozen human-reviewed `ML.5` training dataset (`human_reviewed_pallet_labels=true`) and frozen release candidate registered in `ml/registry/detector_release.yaml`.
  4. Candidate predictions generated at `reports/ML.6/k1_heldout_predictions.json` for single-shot `ML.6` held-out scoring.
- **Isolation Status:** `Warehouse_027` remains completely excluded from debugging/training, and official `K.1`/`ML.6` held-out scoring remains **pending**.
