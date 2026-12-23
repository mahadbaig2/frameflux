# Milestone VL.2 — Reusable Ordered Clip Frame Sampler

Status: **PASSED (implementation & unit/fixture tests passed; `VL.1.2` Qwen3-VL isolated runtime smoke remains open)**
Base `origin/dev` SHA: `0aa54bcf83417ab68e48a26625926070f7ae4131`
Shared Media APIs Reused:
- `backend/app/database/models.py`: `Recording`
- `backend/app/media/timestamps.py`: `clock_basis_label`, `ensure_utc`
- `vision/processing/frame.py`: `rotate_frame`

## 1. Implementation (`vision/sampling/clip_sampler.py`)

- `ClipSampleRequest`: bounded `max_frames` (`1..64`, default `8`), `max_pixels` budget, `sampling_policy` (`uniform` | `keyframe_endpoints`), `event_offsets_us` preservation, and optional normalized `crop_transform`.
- `sample_clip_frames`:
  - Decodes frames within `[start_offset_us, end_offset_us)` using `Fraction(pts) * Fraction(time_base)` relative to `recording.origin_pts_us`.
  - Enforces `max_frames` selection and `max_pixels` downscaling (`truncated_by_budget=True` when applied).
  - Applies rotation once (`rotate_frame`) and crop once (`_apply_norm_crop`).
  - Preserves unresolved timestamps explicitly (`unresolved_timestamp=True`, `source_pts_us=None`, `capture_at_utc=None`) without fabricating PTS.
  - Records PTS discontinuities (`backward_pts`, `pts_jump`) in `DiscontinuityRecord` and missing frames in `missing_frame_count`.
  - Every `SampledFrame` carries `recording_id`, `playback_ref` (`/api/v1/recordings/{id}/frame?offset_us=...`), `clock_quality`, and `clock_basis`.

## 2. Verification & `VL.1` Dependency Status

- **VL.1 Dependency Check:** `docs/warehouse/milestones/A.1.md` and `docs/warehouse/tracker.yaml` record `VL.1` (`Qwen3-VL-2B/4B-Instruct` candidate registry) as `in_progress` with `VL.1.2` isolated Linux/WSL2 runtime smoke pending.
- **Automated Tests (`.\.venv\Scripts\python.exe -m pytest vision/tests/test_vl2_sampler.py -v`):** **2 passed**:
  - `test_vl2_real_marker_clip_ordering_and_pixel_budget`: verified strictly ordered PTS in `[1_000_000, 6_000_000)`, `total_pixels <= 500_000`, `clock_quality=synthetic_replay`, and playable `playback_ref` links on `.models/warehouse/timestamp_marker.mp4`.
  - `test_vl2_vfr_rotation_missing_frames_unresolved_pts_and_discontinuity`: verified `90°` rotation (`80x40 -> 40x80`), VFR timing, `missing_frame_count=1`, `backward_pts` discontinuity detection, and explicit `unresolved_timestamp=True` preservation.
