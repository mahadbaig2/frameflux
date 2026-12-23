# Milestone ML.3 — Timestamped Frame/Clip Extraction & 50-Sample Audit

Status: **PASSED (`work/warehouse-s1`; zero-independent-real-camera limitation preserved)**
Base `origin/dev` SHA: `0aa54bcf83417ab68e48a26625926070f7ae4131`
Shared Media APIs Reused:
- `backend/app/media/archive.py`: `compute_sha256`, `probe_segment`
- `backend/app/media/timestamps.py`: `clock_basis_label`, `decode_frame_at_offset`, `ensure_utc`, `recording_offset_to_capture_at`
- `vision/contracts/schemas.py`: `EventType` (`object_appeared`, `object_entered_zone`, `object_crossed_line`)

## 1. Implementation (`ml/datasets/preprocessing/extract.py`)

- `ExtractedSample`: immutable record carrying `sample_id`, `revision_id` (content-hashed immutable revision), `source_id`, `recording_id`, `source_sha256`, `source_pts_us`, `capture_at_utc`, `clock_quality`, `clock_basis`, `synthetic` (explicit `True` for simulated/synthetic fixtures), `width`, `height`, `crop_transform`, `clip_start_us`, `clip_end_us`, `split`, `recording_group`, `trajectory_labels` (`EventType` values), and `coco_annotations`.
- `extract_samples_from_recording` & `extract_samples_from_fixture`: extract evenly spaced diverse frames/clips across approved A.3 fixtures (`taltech-camera1`, `taltech-aisle-close-crop`, `smartspaces-warehouse-026-cam0`, `synthetic-timestamp-marker`) with SHA-256 verification and preserved crop transforms (`crop[y=250:1080,x=875:1175]`).
- `audit_extracted_samples`: audits 50 random samples (seed `42`) plus any flagged invalid records against source media (`decode_frame_at_offset`), verifying `<= 1` source frame tolerance (`42_000` µs), valid dimensions, clip bounds, immutable revision, and zero split overlaps.

## 2. Measured 50-Sample Audit & Test Results

- **50-Sample Audit (`seed=42` across `60` extracted samples from all `4` A.3 fixtures):**
  - `total_samples=60`, `audited_count=50`, `valid_count=50`, `invalid_count=0`, `max_timestamp_error_us=0`, `split_overlaps=0`, `passed=true`.
  - Invalid-record check (`test_ml3_audit_flags_invalid_records`): injected `width=0` sample was caught and reported (`invalid_count=1`, `passed=false`).
- **Automated Tests:** `.\.venv\Scripts\python.exe -m pytest ml/tests/test_ml3_extraction.py -v` -> **2 passed** (`0` failed).
- **Limitations:** `held_out_test_shortfall=true` (`test` split has `0` independent real cameras per `ml/datasets/manifests/splits.json`; `synthetic=true` samples are explicitly segregated from held-out real camera evaluation).
