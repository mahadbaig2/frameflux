# C Source Inventory — NVIDIA PhysicalAI-SmartSpaces Candidate Review

Status: **CANDIDATE INVENTORY COMPLETE (`ml/datasets/manifests/sources.yaml` updated; `0` held-out `test` cameras acquired/frozen; `ML.5` & `S2` remain `blocked`)**
Upstream Revision Inspected: `nvidia/PhysicalAI-SmartSpaces` @ `d38193be60906679124732a4be9a6516821e2bed` (`MTMC_Tracking_2026`)

## 1. License, Attribution & Rights Evidence

- **Dataset Card (`README.md` YAML frontmatter):** `license: cc-by-4.0` (`CC BY 4.0`).
- **Attribution:** `NVIDIA PhysicalAI-SmartSpaces` (Dataset Owner: NVIDIA).
- **Permitted Rights under `CC BY 4.0`:** Retrieval (`retrieve: true`), evaluation (`evaluate`), training (`train`), and redistribution with attribution are permitted upstream, subject to FrameFlux `ML.1.2` / lead approval and SHA-256 pinning before moving any candidate from `pending_ml1_2_review` to `approved`.
- **Generation & Labeling Caveat (`README.md`):** *"synthetically generated with Omniverse and Cosmos Transfer... Data Collection Method: Synthetic; Labeling Method: Automatic with IsaacSim... tracking humans, forklifts, pallet trucks and Autonomous Mobile Robots (AMRs) across multiple cameras."* Static/rack `pallet` boxes are **not** guaranteed in upstream `ground_truth.json` (which tracks moving agents).

## 2. Candidate Room Inventory & Independence vs `grp_smartspaces_026_cam0`

Currently frozen media in `ml/datasets/manifests/splits.json` (`v1.0.0`):
- `dev`: `grp_taltech_cam1` (`taltech-camera1`, `taltech-aisle-close-crop`)
- `val`: `grp_smartspaces_026_cam0` (`MTMC_Tracking_2026/test/Warehouse_026/videos/Camera_0000.mp4`)
- `test`: **0 recordings** (`held_out_test_shortfall: true`)

| Candidate Group (Upstream Path) | Cameras | Upstream `ground_truth.json` | Independence vs `Warehouse_026/Camera_0000` | Proposed FrameFlux Split (Not Yet Frozen) |
|---|---:|---|---|---|
| `MTMC_Tracking_2026/test/Warehouse_026/Camera_0001..0003` | 3 | Absent | **NOT independent** (same `Warehouse_026` room/facility) | `val` / `dev` only if ever acquired; **never `test`** |
| `MTMC_Tracking_2026/val/Warehouse_022` | 4 | Present (`2d_bounding_box_visible` + 3D + `object_id`) | **Disjoint facility** | Proposed `train` or `val` (or `K.1` `test` if held out from all tuning) |
| `MTMC_Tracking_2026/val/Warehouse_020`, `Warehouse_021` | 16 each | Present | **Disjoint facilities** | Proposed `train` (for future `ML.5` once cleared) |
| `MTMC_Tracking_2026/train/Warehouse_000..019` | ~19 each (20 rooms) | Present | **Disjoint facilities** | Proposed `train` (for future `ML.5` once cleared) |
| `MTMC_Tracking_2026/test/Warehouse_023`, `024`, `025`, `027` | 20, 20, 10, 7 | Absent (unlabeled) | **Disjoint facilities** | Proposed `K.1` `test` (requires human `ml6_sequence_v1` labeling) |

> **Acquired/Frozen vs Proposed:** None of the above candidate rooms have been downloaded, SHA-256 pinned, or added to `splits.json` (`test` remains `0` independent cameras).

## 3. Smallest Remaining Acquisition, Labeling, and GPU Request

1. **Smallest Acquisition (`K.1` `test` + `ML.5` minimal real/Omniverse seed):**
   - **Held-out `test` (`K.1`):** 2–3 single-camera clips from **disjoint** facilities (e.g., 1 camera each from `Warehouse_022`, `Warehouse_024`, and `Warehouse_025`), ~60 s each (~150–300 MB total).
   - **Detector transfer learning (`ML.5`):** Minimum `1,000–3,000` license-cleared warehouse frames from `Warehouse_000..019` / `Warehouse_020..021` (already carrying `ground_truth.json`) plus human-verified `pallet` annotations.
2. **Smallest Labeling Request:**
   - Dense `ml6_sequence_v1` trajectory (`forklift`, `pallet`, `pallet_truck`, `person`) and zone-crossing (`object_entered_zone`, `object_exited_zone`) human annotation on the 2–3 held-out `K.1` clips (~5–10 min at 1–2 Hz = ~300–600 frames) plus `pallet` box verification on `ML.5` training frames.
3. **Smallest GPU Request:**
   - **For `VL.1.2` (`Qwen3-VL-2B-Instruct`) smoke:** 1x Linux/WSL2 GPU host with >=8–16 GB VRAM (e.g., RTX 3060/4060/T4/L4) or >=32 GB Linux/WSL2 CPU runner for offline `2B` smoke.
   - **For `ML.5` detector fine-tuning:** 1x single-GPU node (16–24 GB VRAM, e.g., T4/L4/RTX 4090) for ~1–2 hours.
