# C Dataset Decision — Disjoint `train` & `K.1` `test` Plan (`ML.5` / `S2` Unblock Path)

Status: **PROPOSED / AWAITING LEAD APPROVAL (`ML.5` and `S2` remain `blocked`; `0` new clips downloaded or frozen)**
Upstream Source Verified: `nvidia/PhysicalAI-SmartSpaces` @ `d38193be60906679124732a4be9a6516821e2bed` (`MTMC_Tracking_2026`)
License & Attribution: `CC BY 4.0` — `NVIDIA PhysicalAI-SmartSpaces` (Dataset Owner: NVIDIA)
Registry & Contract References: `ml/datasets/manifests/sources.yaml`, `ml/configs/taxonomy.yaml`, `ml/datasets/manifests/splits.json` (`v1.0.0`), `docs/warehouse/milestones/ML.6-label-contract.md`

---

## 1. Source-Level Verification Summary

Inspection of `README.md`, HuggingFace tree metadata, and `Warehouse_022/ground_truth.json` (HTTP Range check) at revision `d38193be60906679124732a4be9a6516821e2bed` establishes:

1. **Modality Split:**
   - `Warehouse_000..025` are **synthetic** (Omniverse + Cosmos Transfer 2.5, 1080p @ 30 FPS). `Warehouse_000..022` include IsaacSim `ground_truth.json` (`2d bounding box visible` + 3D boxes + `object id`); `Warehouse_023..025` have `ground_truth.json` withheld.
   - `Warehouse_026` (4 cameras, `100.8 MiB`, 60 s @ 1080p/30 FPS) and `Warehouse_027` (7 cameras, `175.6 MiB`, 60 s @ 1080p/30 FPS) are **real-world** warehouse captures with `ground_truth.json` withheld.
2. **Cosmos Transfer 2.5 (CT2.5) Augmentation Pairs (Must Never Split Across Splits):**
   - `Warehouse_001` (`000`), `003` (`002`), `005` (`004`), `007` (`006`), `021` (`020`), and `024` (`023`) are CT2.5 RGB re-renderings of the same underlying facility, cameras, and `ground_truth.json` (verified by identical `ground_truth.json` byte sizes per pair). Any CT2.5 pair must share one `recording_group` and split.
3. **Companion Camera Exclusion (`Warehouse_026`):**
   - `MTMC_Tracking_2026/test/Warehouse_026/videos/Camera_0000.mp4` (`sha256: 83ed232a2f5fe3031807ed19020e1a44fe386e89b68f9bea621797f1552c9cda`) is already frozen in `val` as `grp_smartspaces_026_cam0`. Companion cameras `Camera_0001..0003.mp4` (`dd37e801...`, `abe39e20...`, `9051adb9...`) are **not independent** and are strictly excluded from `test`.
4. **Class Coverage vs `ml/configs/taxonomy.yaml`:**
   - Upstream `MTMC_Tracking_2026` `ground_truth.json` covers `Person` (901), `Forklift` (121), `PalletTruck` (115), and robots (`Transporter`, `FourierGR1T2`, `AgilityDigit`, `NovaCarter`).
   - **`pallet` (P0) and `box` are NOT covered in upstream `ground_truth.json`** (IsaacSim auto-labels moving agents only). Human-verified `pallet` (and `box` if in scope) annotations via `ML.3` are required for both `ML.5` training and `K.1` evaluation.

---

## 2. Lifecycle State Distinction (Current vs Target)

| Candidate Group | `permission_verified` | `acquisition_approved` | `downloaded` | `labeled` | `frozen` | Notes |
|---|---|---|---|---|---|---|
| `grp_taltech_cam1` (`dev`) | `true` | `true` | `true` | `sparse (5f)` | `true` (`v1.0.0`) | Existing frozen `dev` group |
| `grp_smartspaces_026_cam0` (`val`) | `true` | `true` | `true` | `sparse (4f)` | `true` (`v1.0.0`) | Existing frozen `val` group |
| `grp_smartspaces_017`..`019`, `022` (proposed `train`) | `true` | `false` | `false` | `false` (upstream GT lacks `pallet`) | `false` | Pending lead approval |
| `grp_smartspaces_027` (proposed `K.1` `test`) | `true` | `false` | `false` | `false` (`gt` absent) | `false` | Pending lead approval + `ML.3` |

---

## 3. Smallest Defensible Disjoint `train` and `K.1` `test` Set

### 3.1 Independent `K.1` `test` Group (`evaluate`)
- **`grp_smartspaces_027`** (`MTMC_Tracking_2026/test/Warehouse_027`, **real-world** warehouse, disjoint from `Warehouse_026` in `val`):
  - **First bounded batch (2 cameras, `~61.8 MiB`, 120 s total @ 1080p/30 FPS):**
    - `Camera_0000.mp4` (`36,433,143 B`, `lfs_oid: 7a56955a524e8454ba63df4878a1634fba6f8f59a6136fce9b7a35c2b54a8caa`)
    - `Camera_0001.mp4` (`28,351,858 B`, `lfs_oid: bf1bb1fd71a811cfdab83bdad01c0c4cf426124f3e7e6635a77bbdc23f68cb45`)
  - Preserves `forklift` and `pallet` evaluation scope (with human `ML.3` annotations).

### 3.2 Disjoint `train` Groups (`train`)
- Compact synthetic facilities with `ground_truth.json` present and zero CT2.5 twin overlap:
  - **`grp_smartspaces_017`** (`Warehouse_017`, 3 cameras, `382.0 MiB` video, `16.3 MiB` `ground_truth.json`)
  - **`grp_smartspaces_022`** (`Warehouse_022`, 4 cameras, `366.1 MiB` video, `33.7 MiB` `ground_truth.json`)
  - *(Optional expansion)* `grp_smartspaces_018` (3 cameras, `338.9 MiB`) and `grp_smartspaces_019` (3 cameras, `288.3 MiB`).
- **Planning target (not a hard gate unless Revision 4 requires it):** Sample `~1,000–3,000` diverse frames across `Warehouse_017` + `Warehouse_022` (7 cameras) and add human-verified `pallet` bounding boxes alongside mapped `forklift`, `pallet_truck`, and `person` boxes.

### 3.3 Duplicate & Group-Overlap Checks
- **SHA-256 / LFS OID uniqueness:** Every candidate MP4 has a distinct LFS SHA-256 digest; `splits.json` (`v2.0.0` once frozen) must pass `scripts/validate_warehouse_registry.py` with `exact_sha256_duplicates: 0` and `group_overlaps_across_splits: 0`.
- **Facility & twin isolation:** `Warehouse_027` (`test`) is a distinct real facility from `Warehouse_026` (`val`) and from synthetic `Warehouse_017`/`018`/`019`/`022` (`train`). No CT2.5 pair is split across `train`/`val`/`test`.

---

## 4. First Bounded Acquisition, Labeling & GPU Run for Measured `S2` Evidence

1. **Bounded Acquisition (requires lead approval):**
   - Download `Warehouse_027/videos/Camera_0000.mp4` + `Camera_0001.mp4` (`~61.8 MiB`) for `K.1` `test`, and `Warehouse_017` + `Warehouse_022` (`~748 MiB` videos + `~50 MiB` `ground_truth.json`) for `ML.5` `train`. Verify SHA-256 digests and freeze `splits.json` `v2.0.0`.
2. **Bounded Labeling (`ML.3`):**
   - **`K.1` `test` (`Warehouse_027` 2 clips):** Dense `ml6_sequence_v1` trajectories (`forklift`, `pallet`, `pallet_truck`, `person`, `box` where visible) + zone-crossing events (`object_entered_zone`, `object_exited_zone`) at 1–5 Hz (planning target `~300–600` frames).
   - **`ML.5` `train` (`Warehouse_017` + `Warehouse_022`):** Human-verified `pallet` (and `box`) boxes on sampled training frames (planning target `~1,000–3,000` frames) merged with upstream `Forklift`/`PalletTruck`/`Person` labels.
3. **Bounded GPU Run (`ML.5` -> `S2`):**
   - Fine-tune `RFDETRNano` (`Apache-2.0`) on 1x GPU (`16–24 GB` VRAM, ~1–2 hours) on the `ML.5` `train` split, export ONNX/weights, run `benchmarks/warehouse_detector_compare.py` on `val` (`grp_smartspaces_026_cam0`) and once on frozen `K.1` `test` (`grp_smartspaces_027`), and verify `>= 2 FPS` CPU worker budget + `forklift`/`pallet` recall before unblocking `S2`.

---

## 5. `ml6_sequence_v1` Alignment Notes for Track D (`S3` Held-Out Run Spec)

To ensure Track D's held-out `S3` / `ML.6` evaluation spec aligns with `grp_smartspaces_027`:
- **Group & split:** `split: "test"`, `recording_group: "grp_smartspaces_027"`, `clock_quality: "declared_file_origin"` (1080p @ 30 FPS, `duration_us: 60_000_000`).
- **Required fields per `ML.6-label-contract.md`:** `source_id`, `recording_id`, `epoch_id`, `capture_start_utc`, `zones[]` (`{zone_id, revision, geometry_sha256}` matching `D.2` `SourceZoneRevision`), `frames[]` (`frame_index`, `pts_us`, `offset_us`, `capture_at_utc`, `coverage_state`, `annotations[]` with canonical `ml/configs/taxonomy.yaml` labels), `excluded_intervals[]`, and `events[]` (`object_entered_zone` / `object_exited_zone` with `tolerance_us: 1_000_000` and `initial_occupancy`).
- **Reporting separation:** Keep `grp_smartspaces_027` (`test`) strictly separate from `dev` (`grp_taltech_cam1`) and `val` (`grp_smartspaces_026_cam0`), and score `test` once after candidate freeze.
