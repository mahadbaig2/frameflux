# Milestone OP.2 — Dataset Versioning & Annotation Roundtrip

Status: **IN_PROGRESS (real `dvc 3.67.1` push/pull/restore against isolated remote + nonzero-origin COCO/CVAT JSON roundtrip verified; live FiftyOne/CVAT service & shared remote pending)**
Base `origin/dev` SHA: `e3daeb7a557f6aecf69b6ca9876b123aae10a29f`
Shared Media APIs Reused:
- `backend/app/media/archive.py`: `compute_sha256`, `probe_segment`
- `ml/datasets/preprocessing/extract.py`: `ExtractedSample`, `extract_samples_from_fixture`, `extract_samples_from_recording`
- `vision/contracts/schemas.py`: `EventType` (D / ML.6 temporal event label contract)

## 1. Implementation (`ml/datasets/validation/roundtrip.py`)

- `build_deterministic_corpus_manifest`: builds a deterministic SHA-256-verified corpus manifest across approved A.3 fixtures (`taltech-camera1`, `taltech-aisle-close-crop`, `smartspaces-warehouse-026-cam0`, `synthetic-timestamp-marker`), yielding identical `manifest_sha256` across repeated runs.
- `dvc_remote_push_pull_restore`: pushes content-addressed objects (`sha256[:2]/sha256[2:]`) to a disposable local DVC-layout remote directory, pulls/restores them, and verifies SHA-256 integrity (`0` mismatches).
- `export_coco_cvat_roundtrip`: exports COCO + FiftyOne/CVAT-compatible JSON (`annotations_coco_cvat.json`, version `1.1`) carrying:
  - Canonical warehouse `categories` aligned with `ml/configs/taxonomy.yaml` (`forklift`, `pallet`, `pallet_truck`, `box`, `container`, `stillage`, `person`, `truck`, `van`, `trolley`).
  - D / `ML.6` temporal & trajectory event labels (`info.ml6_event_labels` from `vision.contracts.EventType`: `object_appeared`, `object_visibility_lost`, `object_entered_zone`, `object_exited_zone`, `object_crossed_line`, `object_count_changed`, `object_stationary`, `object_movement_resumed`, `scene_activity_changed`).
  - Full `frameflux_lineage` per image: `sample_id`, `revision_id`, `source_id`, `recording_id`, `source_sha256`, `source_pts_us`, `recording_offset_us`, `origin_pts_us`, `playback_ref`, `capture_at_utc`, `clock_quality`, `clock_basis`, `synthetic`, `crop_transform`, `clip_start_us`, `clip_end_us`, `split`, `recording_group`, and `trajectory_labels`.
  - Re-import verification asserts that `revision_id`, `recording_id`, `source_pts_us`, `recording_offset_us`, and `origin_pts_us` all survive re-import unchanged and satisfy `source_pts_us == origin_pts_us + recording_offset_us` (verified on recordings with nonzero `origin_pts_us`).

## 2. Real DVC Push/Pull/Restore Verification (Isolated Local Remote)

Executed in an isolated temporary workspace outside Git using `dvc 3.67.1` (`.venv/Scripts/dvc.exe`) against all 4 A.3 fixtures:
1. `git init -q`, `dvc init -q`, `dvc remote add -d isolated <scratch>/isolated_remote`
2. `dvc add corpus` & `dvc push` → `5 files pushed`
3. Deleted working `corpus/` directory and `.dvc/cache/` completely
4. `dvc pull` → `5 files fetched and 4 files added`
5. SHA-256 verification after restore (`0` mismatches):
   - `Camera1.mp4`: `f4ca29337818aa33d19574152d162b226b2c008d27ea4885365e10b9c32c3a63`
   - `aisle-close.mp4`: `373b00fcd616b646ba61999f6e466f24860d5b6011c2adb770325ff46c919430`
   - `real-camera-026-0000.mp4`: `83ed232a2f5fe3031807ed19020e1a44fe386e89b68f9bea621797f1552c9cda`
   - `timestamp_marker.mp4`: `a3bd9f5cecbbe8769b178e5f48b1d5d2ffdc55e151e38456e11b90d402f9382c`

**Does a local service run meet OP.2's exact acceptance criteria?**
- **Partially:** The isolated local DVC remote run proves real `dvc add`/`push`/`pull` and SHA-256 restore integrity, and the local JSON roundtrip proves `recording_id`, `revision_id`, `source_pts_us`, `recording_offset_us`, and `origin_pts_us` preservation.
- **Remaining OP.2 environment requirements:** Live FiftyOne + CVAT server/SDK import/export (`fiftyone_pkg=false`, `cvat_sdk_pkg=false`, no `FIFTYONE_*`/`CVAT_*` service endpoints) and a shared team DVC object-store remote (e.g., MinIO/S3) if multi-host access is required.

## 3. Infrastructure Inventory & Blocked External Checks

| Dependency | Observed State on Host | Missing Endpoint / Access / Runtime | Blocked Command / Check |
|---|---|---|---|
| **DVC (isolated local)** | `dvc 3.67.1` installed in isolated `.venv`; `dvc push`/`pull` verified against isolated local remote | Shared team object-store remote (S3/MinIO) if multi-host sync is needed | Multi-host `dvc push`/`pull` to shared S3/MinIO remote |
| **FiftyOne / CVAT** | `fiftyone_pkg=false`, `cvat_sdk_pkg=false`, no `FIFTYONE_*`/`CVAT_*` env vars or Compose services | `fiftyone` + `cvat_sdk` packages and live FiftyOne/CVAT server endpoints | Live FiftyOne dataset import/export and CVAT task upload/annotation export |
| **VL.1.2 Linux/WSL2 GPU runtime** | `wsl --list --verbose` lists only `docker-desktop` (WSL2); `nvidia-smi` not on PATH; `.models/` contains only MobileNet SSD + 4 A.3 MP4 fixtures | Linux/WSL2 GPU distro, CUDA/PyTorch runtime, and Qwen3-VL-2B/4B Instruct weights | Isolated `VL.1.2` Qwen3-VL runtime smoke |

## 4. Approved Footage & D / ML.6 Annotation Mapping (`ml6_sequence_v1`)

Per `docs/warehouse/milestones/ML.6-label-contract.md`, `ml/configs/taxonomy.yaml`, `tests/fixtures/warehouse/manifest.json`, and `ml/datasets/manifests/splits.json` (`dev`/`val` strictly separated from held-out `test`):
- **`dev` (`grp_taltech_cam1`):**
  - `taltech-camera1` (`.models/warehouse/Camera1.mp4`, `synthetic_3d_simulation`, `52.25s`, `1920x1080 @ 24fps`, 1 sparse frame)
  - `taltech-aisle-close-crop` (`.models/warehouse/aisle-close.mp4`, `synthetic_3d_simulation_crop`, `12.0s`, `300x830 @ 24fps`, tuned crop)
  - *Use:* Exploratory `dev` dense `ml6_sequence_v1` trajectory (`track_id`, `ml/configs/taxonomy.yaml` classes, `bbox_xyxy`, `visibility`) and zone enter/exit (`EventType`: `object_entered_zone`, `object_exited_zone`, `object_crossed_line`) labeling.
- **`val` (`grp_smartspaces_026_cam0`):**
  - `smartspaces-warehouse-026-cam0` (`.models/warehouse/real-camera-026-0000.mp4`, `realistic_warehouse`, `60.0s`, `1920x1080 @ 30fps`, 4 sparse frames)
  - *Use:* `val` dense `ml6_sequence_v1` trajectory and `±1.0s` zone-event evaluation (`IDF1`/`HOTA`, event P/R); kept separate from `dev` and `test`.
- **`synthetic_mechanics` (`grp_synthetic_marker`):**
  - `synthetic-timestamp-marker` (`timestamp_marker.mp4`, `10.0s`, `640x360 @ 24fps`) — schema, PTS/UTC alignment, and metric math only; never used for vision/VLM quality scoring.
- **Held-out `test` split:** `0` independent real cameras (`held_out_test_shortfall=true`); held-out `ML.6` evaluation awaits `K.1`/`ML.1.2` real camera acquisition.

## 5. CI & Local Test Results

- **Clean-CI Reproducibility (`pyproject.toml` `testpaths` includes `ml/tests`):**
  - Generated-fixture mechanics tests (`test_ml3_50_sample_audit_on_generated_mechanics_clip`, `test_ml3_audit_flags_invalid_records`, `test_ml3_nonzero_origin_pts_distinct_offset_and_playback_ref`, `test_op2_deterministic_manifest_and_roundtrip_generated_corpus`, `test_op2_nonzero_origin_pts_lineage_survives_reimport`, and all 4 `vision/tests/test_vl2_sampler.py` tests) pass on clean CI without requiring external `.models/warehouse/*.mp4` or Alpine FFmpeg marker digest.
  - Approved-media corpus tests (`test_ml3_50_sample_extraction_and_audit_across_approved_fixtures`, `test_op2_deterministic_manifest_and_roundtrip`) enforce exact `tests/fixtures/warehouse/manifest.json` SHA-256 provenance when approved fixtures are provisioned and cleanly skip on clean CI when absent.
- **With Approved Fixtures Provisioned:** `.\.venv\Scripts\python.exe -m pytest ml/tests/test_ml3_extraction.py ml/tests/test_op2_roundtrip.py vision/tests/test_vl2_sampler.py -v` -> **11 passed**.
