# Milestone OP.2 — Dataset Versioning & Annotation Roundtrip

Status: **IN_PROGRESS (local deterministic DVC-layout, nonzero-origin PTS/offset lineage & COCO/CVAT JSON roundtrip verified; external DVC remote, live FiftyOne/CVAT, and VL.1.2 GPU runtime pending)**
Base `origin/dev` SHA: `0aa54bcf83417ab68e48a26625926070f7ae4131`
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

## 2. Infrastructure Inventory & Blocked External Checks

| Dependency | Observed State on Host | Missing Endpoint / Access / Runtime | Blocked Command / Check |
|---|---|---|---|
| **DVC remote** | `dvc_cli=false`, `dvc_pkg=false`, no `.dvc/` directory or `DVC_*`/`S3_*`/`MINIO_*` env vars | `dvc` CLI/package and configured remote storage URL | `dvc push`, `dvc pull`, `dvc checkout` against external DVC remote |
| **FiftyOne / CVAT** | `fiftyone_pkg=false`, `cvat_sdk_pkg=false`, no `FIFTYONE_*`/`CVAT_*` env vars | `fiftyone` + `cvat_sdk` packages and live FiftyOne/CVAT server endpoints | Live FiftyOne dataset import/export and CVAT task upload/annotation export |
| **VL.1.2 Linux/WSL2 GPU runtime** | `wsl --list --verbose` lists only `docker-desktop` (WSL2); `nvidia-smi` not on PATH; `.models/` contains only MobileNet SSD + 4 A.3 MP4 fixtures | Linux/WSL2 GPU distro, CUDA/PyTorch runtime, and Qwen3-VL-2B/4B Instruct weights | Isolated `VL.1.2` Qwen3-VL runtime smoke |

## 3. Approved Footage Available for Downstream ML.6 Labeling

Per `tests/fixtures/warehouse/manifest.json` and `ml/datasets/manifests/splits.json`:
- `taltech-camera1` (`dev`, `grp_taltech_cam1`, `synthetic_3d_simulation`, `52.25s`, `1920x1080 @ 24fps`, 1 sparse frame): eligible for `dev` dense multi-frame trajectory and zone-crossing labeling (`forklift`, `pallet`, `EventType` transitions).
- `taltech-aisle-close-crop` (`dev`, `grp_taltech_cam1`, `synthetic_3d_simulation_crop`, `12.0s`, `300x830 @ 24fps`): tuned `dev` crop (shares `grp_taltech_cam1`, must remain in `dev`).
- `smartspaces-warehouse-026-cam0` (`val`, `grp_smartspaces_026_cam0`, `realistic_warehouse`, `60.0s`, `1920x1080 @ 30fps`, 4 sparse frames): eligible for `val` dense multi-frame trajectory and zone-crossing labeling for `ML.6` IDF1/HOTA and `+/-1s` event P/R.
- `synthetic-timestamp-marker` (`synthetic_mechanics`, `grp_synthetic_marker`, `10.0s`, `640x360 @ 24fps`): timestamp/seek mechanics only; excluded from vision/VLM quality labeling.
- **Held-out `test` split:** `0` independent real cameras (`held_out_test_shortfall=true`), so `test` dense labeling awaits K.1/ML.1.2 real camera acquisition.

## 4. Local Verification Results

- **Local Roundtrip (`ml/tests/test_op2_roundtrip.py`):**
  - `test_op2_deterministic_manifest_and_roundtrip`: deterministic `manifest_sha256` across 4 A.3 fixtures, `pushed_objects == restored_objects == 4`, `checksum_mismatches=0`, `annotation_samples_exported == annotation_samples_reimported == 20`, `revision_preserved=true`, `pts_lineage_preserved=true`.
  - `test_op2_nonzero_origin_pts_lineage_survives_reimport`: generated MP4 with nonzero `origin_pts_us > 0`, extracted 5 ML.3 samples with `ML.6` `EventType` labels, exported/re-imported `annotations_coco_cvat.json`, and verified `recording_id`, `revision_id`, `origin_pts_us > 0`, `recording_offset_us`, `source_pts_us != recording_offset_us`, and `source_pts_us == origin_pts_us + recording_offset_us`.
- **Automated Tests:** `.\.venv\Scripts\python.exe -m pytest ml/tests/test_op2_roundtrip.py -v` -> **2 passed**.
