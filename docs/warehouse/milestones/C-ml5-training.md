# C ML.5 Training Prep — Disjoint Smart Spaces Subset & RF-DETR Nano Colab Notebook

Status: **PREP READY — `ML.5` and `S2` remain `blocked` pending human-reviewed `pallet` labels (`ML.3`)**
Starting `origin/dev` SHA: `b77db621a9284e24a8134b21ec6494f10fa55376`
Work branch: `work/warehouse-c-train`
Default Runtime Detector: **`mobilenet-ssd` (`MIT`) unchanged**

---

## 1. Scope & Governance Guardrails

1. **No premature training:** Upstream `nvidia/PhysicalAI-SmartSpaces` `ground_truth.json` covers `Person`, `Forklift`, `PalletTruck`, and robots, but **lacks `pallet` and `box`**, and `Warehouse_027` (`test` / `K.1`) has **no upstream `ground_truth.json`**. Training must **NOT** start until human-reviewed `pallet` labels are completed and `reviewed: true` is recorded.
2. **Strict split isolation:**
   - `train`: `grp_smartspaces_022` (`val/Warehouse_022`) and `grp_smartspaces_017` (`train/Warehouse_017`).
   - `val`: `grp_smartspaces_026_cam0` (`Warehouse_026/Camera_0000.mp4`) and `grp_taltech_cam1` (`splits.json` `v1.0.0`).
   - `test` (`K.1` held-out): `grp_smartspaces_027` (`test/Warehouse_027/Camera_0000.mp4`, `Camera_0001.mp4`) — **strictly excluded from `train` and `val`**.
3. **No raw media or weights in Git:** All downloaded MP4s and upstream JSONs live under gitignored `.models/warehouse/smartspaces/`.

---

## 2. Colab Training Notebook (`ml/notebooks/ml5_rfdetr_nano_train.ipynb`)

- **Base Commit Recorded:** `b77db621a9284e24a8134b21ec6494f10fa55376`
- **Model & License:** `RFDETRNano` (`Apache-2.0` starting weights; `rfdetr[plus]` variants excluded due to Roboflow Platform Model License 1.0).
- **Pinned Dependencies:** `rfdetr==1.1.0`, `torch==2.6.0`, `torchvision==0.21.0`, `onnx==1.17.0`, `onnxruntime==1.21.0`, `supervision==0.25.1`.
- **Notebook Sections:**
  1. **Cell 0–1:** Pinned dependencies + GPU check (`nvidia-smi`, CUDA, VRAM >= 12 GiB, disk space, framework versions).
  2. **Cell 2:** Deterministic seed (`SEED=42`) & training hyperparameters (`384x384`, `epochs=30`, `batch_size=8`, `grad_accum_steps=2`, `use_ema=True`).
  3. **Cell 3:** Cleared dataset input verification (`dataset_clearance.json` requiring `human_reviewed_pallet_labels=true`, zero CVAT credentials, zero `grp_smartspaces_027` leakage).
  4. **Cell 4 & 4.1:** Resumable checkpointing to Google Drive + dedicated resume-from-checkpoint cell.
  5. **Cell 5:** ONNX export (`opset_version=17`), PyTorch vs ONNXRuntime CPU parity check, SHA-256 checksums, and compact `ml5_evidence_bundle.zip` export.
  6. **Cell 6:** Target Windows `i7-1265U` CPU throughput benchmark instructions (`benchmarks/warehouse_detector_compare.py`, `>= 2 FPS` gate).

---

## 3. Acquired & Verified Smart Spaces Subset (`.models/warehouse/smartspaces/`)

All 11 files were downloaded from `nvidia/PhysicalAI-SmartSpaces` (`d38193be60906679124732a4be9a6516821e2bed`, `CC BY 4.0`) and verified against expected SHA-256 digests (`0` duplicates against `Warehouse_026` / `TalTech Camera1`, `0` CT2.5 twin overlaps):

| Group / Split | File | Bytes | SHA-256 | Status |
|---|---|---|---|---|
| `grp_smartspaces_027` (`test` / `K.1`) | `test/Warehouse_027/videos/Camera_0000.mp4` | `36,433,143` | `7a56955a524e8454ba63df4878a1634fba6f8f59a6136fce9b7a35c2b54a8caa` | `acquired=true, labeled=false, reviewed=false, frozen=false` |
| `grp_smartspaces_027` (`test` / `K.1`) | `test/Warehouse_027/videos/Camera_0001.mp4` | `28,351,858` | `bf1bb1fd71a811cfdab83bdad01c0c4cf426124f3e7e6635a77bbdc23f68cb45` | `acquired=true, labeled=false, reviewed=false, frozen=false` |
| `grp_smartspaces_022` (`train`) | `val/Warehouse_022/ground_truth.json` | `35,334,014` | `9d179e36c180b2dbbb475ae4187602b4cf22db7fc611d08c51105888aa8fa906` | `9,270` frames (`Forklift: 1,638`, `pallet: 0`) |
| `grp_smartspaces_022` (`train`) | `val/Warehouse_022/videos/Camera_0000.mp4` | `98,724,142` | `a13449db511f27080c1e450c7a6a10aaadc6f075cd4044aac64d84f6406732ad` | `acquired=true, labeled=false, reviewed=false, frozen=false` |
| `grp_smartspaces_022` (`train`) | `val/Warehouse_022/videos/Camera_0001.mp4` | `87,866,300` | `a000effd596b191a1a7e066b1cce376d2360a9dd7f6da7ea5262111674b1b25d` | `acquired=true, labeled=false, reviewed=false, frozen=false` |
| `grp_smartspaces_022` (`train`) | `val/Warehouse_022/videos/Camera_0002.mp4` | `100,359,743` | `a660d8e0f5177b42911732554ce12330edb1380fcc2c294b4eeb055b7da3a71d` | `acquired=true, labeled=false, reviewed=false, frozen=false` |
| `grp_smartspaces_022` (`train`) | `val/Warehouse_022/videos/Camera_0003.mp4` | `96,916,305` | `724e4331d64379bcab61a02e515f65c08a17a068d07be151e40c36bf097fb564` | `acquired=true, labeled=false, reviewed=false, frozen=false` |
| `grp_smartspaces_017` (`train`) | `train/Warehouse_017/ground_truth.json` | `17,144,990` | `5d8851a1c9fb3e9a67391c05daf49fd5d538b9f1c60fd11e32e4677ccbcc0902` | `9,000` frames (`Forklift: 17,660`, `pallet: 0`) |
| `grp_smartspaces_017` (`train`) | `train/Warehouse_017/videos/Camera_0000.mp4` | `145,590,032` | `32a027a0e2212607d9437641e966e00c077ff42e62ace57adbaf8d18961102ca` | `acquired=true, labeled=false, reviewed=false, frozen=false` |
| `grp_smartspaces_017` (`train`) | `train/Warehouse_017/videos/Camera_0001.mp4` | `123,557,599` | `372fa9f866bfbe8de07246a1fb9b8335725a383491b31cff4e10bc9c5041ecfc` | `acquired=true, labeled=false, reviewed=false, frozen=false` |
| `grp_smartspaces_017` (`train`) | `train/Warehouse_017/videos/Camera_0002.mp4` | `131,433,275` | `516c5b9b9b5099ffe3a66b73dd547b053d85d600ee38a62f0a8999ed3c481635` | `acquired=true, labeled=false, reviewed=false, frozen=false` |

---

## 4. Sampling & Review Packets

- **`ml/datasets/labels/k1_warehouse027_review_packet.json`:** `ml6_sequence_v1` review packet for `Warehouse_027` (`Camera_0000.mp4` + `Camera_0001.mp4`, `300` sampled frames @ `2.5 Hz`, `review_status: pending_human_review`).
- **`ml/datasets/labels/train_smartspaces_pallet_sampling_manifest.json`:** `1,400` sampled frames (`712` with upstream `forklift` boxes) across `Warehouse_022` (4 cameras) and `Warehouse_017` (3 cameras), mapped via `ml/configs/taxonomy.yaml` (`human_reviewed: false`, `ready_for_ml5_training: false`).
