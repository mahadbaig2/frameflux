# Milestone B.4 — Trustworthy Archive Playback, Coverage, and PTS/UTC Mapping (`B.4` + `OP.2` Lineage)

Status: **PASSED (`work/warehouse-b4`; `OP.2` dataset roundtrip & `B.5` durable indexing remain next)**
Base `origin/dev` SHA: `ab2f26c843e2633540094561582dea7509ef43eb` (Merge PR #2 from `work/warehouse-integration-2`, including `f3a9c1b2d4e5`, `e3f1a9c2b401`, and combined Alembic head `a5f131caadad`)
Environment:
- **Host:** Windows (`win32`), Docker `29.10.1` / Compose `v5.8.1`, Python `3.12.16` (`.venv`, `av==19.1.0`, `pytest==9.2.0`, `ruff`)
- **MediaMTX Service:** `bluenviron/mediamtx:v1.22.1@sha256:6f34ff2cb70de9822abf090b51e9a99cebf90f763b764e2364931df9cc27219a` (Compose project `frameflux-b4`, profile `rtsp`, `127.0.0.1:8554->8554/tcp`)
- **Timestamp Fixture:** `.models/warehouse/timestamp_marker.mp4` (`sha256=a3bd9f5cecbbe8769b178e5f48b1d5d2ffdc55e151e38456e11b90d402f9382c`, `h264`, `640x360`, `24.0` FPS, labeled `synthetic_replay`)

## 1. Rational PTS/UTC Mapping, Coverage Union, and Range Playback

- **Timestamp Mapping (`backend/app/media/timestamps.py`):**
  - `pts_to_offset_us` and `offset_us_to_pts` use exact `fractions.Fraction` arithmetic with nonzero `origin_pts_us` support and explicit `TimestampMappingError` on missing PTS or negative offsets.
  - `capture_at_to_recording_offset` and `recording_offset_to_capture_at` use integer `timedelta_to_us` math (verified beyond 32-bit `2,147,483,647` µs at `3,500,000,123` / `5,000,000,000` µs), enforce half-open `[capture_start, capture_end)` bounds, and propagate `clock_quality`, `clock_basis` (`synthetic_replay_utc`, `receiver_estimated_utc`, `synchronized_camera_utc`, `declared_file_origin_utc`), and `estimated` flags.
  - `decode_frame_at_offset` performs keyframe-preceding `PyAV` seek + forward decode to the closest frame (`<= 1` source frame error).
- **Distinct Coverage Union (`backend/app/media/coverage.py`):**
  - `GET /api/v1/sources/{source_id}/coverage?start=&end=` keeps `recorded` and `indexed` intervals distinct, computes `recorded_seconds` and `indexed_seconds` from the union of overlapping `available` intervals (`union_interval_seconds`), excludes `gap` and non-`ready` (`missing`/`failed`) recordings from searchable coverage, and reports `coverage_state` (`covered`/`partial`/`unavailable`) and `partial`.
- **Range-Capable Private Playback (`backend/app/media/playback.py`, `backend/app/api/recordings.py`):**
  - `GET /api/v1/sources/{source_id}/playback/resolve?capture_at=` resolves UTC timestamps to `{recording_id, epoch_id, interval_id, offset_us, clock_quality, clock_basis, estimated, playback_url, frame_url}` and returns `404` for gaps or uncovered timestamps.
  - `GET /api/v1/recordings/{recording_id}/playback` serves `200`/`206` byte-range MP4 responses with `416` on invalid/unsatisfiable ranges, `409` on non-`ready` segments, `410` on expired segments, `404` on missing/uncontained paths, and `X-FrameFlux-{Recording-Id,Epoch-Id,Clock-Quality,Clock-Basis}` headers (no absolute paths or credentials exposed).
  - `GET /api/v1/recordings/{recording_id}/frame?offset_us=&capture_at=` decodes and returns JPEG frames with `X-FrameFlux-Actual-Offset-Us` and `X-FrameFlux-Offset-Error-Us`.

## 2. Live MediaMTX Outage, Coverage, and Marker-Seek Verification

Executed against `frameflux-b4-mediamtx-1` (`127.0.0.1:8554/warehouse-test`) with `scripts/publish_rtsp_fixture.py --docker --loop` (`segment_seconds=4`), deliberately stopping and restarting the publisher:

- **Coverage API (`GET /sources/{id}/coverage`):** `recorded_seconds=16.75`, `indexed_seconds=0.0` (distinct), `partial=true`, `gap_count=2`.
- **Before Outage (Epoch 1 `1888b284-ddd0-4860-a299-7b8c119fe773`):**
  - Recording `5fbacd66-deac-4928-ac19-78d21cf50219` (`sha256=4299b17a9c6ed263080235595715b1eb2af1fa8c264ab8698aa26de290dfbe6b`)
  - Resolved `capture_at=2026-12-17T22:47:31.472073` -> `offset_us=1500000`, `clock_quality=synthetic_replay`, `clock_basis=synthetic_replay_utc`
  - `/playback` `Range: bytes=0-63` -> `206` (`64` bytes); invalid `Range: bytes=999999999-` -> `416`
  - `/frame?capture_at=...` -> `200`, measured `X-FrameFlux-Offset-Error-Us=0` (`0` µs error)
- **During Outage Gap (`2026-12-17T22:47:48.791621`):**
  - `/playback/resolve?capture_at=...` -> `404` (gap never treated as playable coverage)
- **After Outage (Epoch 2 `20b312ed-3576-46ca-be3d-1f7d2eefa8e5`):**
  - Recording `f11c6c5d-97b7-42b1-abc6-0ac1c5e400c7` (`sha256=af3470f9a4f6115fd31a273b7e17a6811aa70ef26ad0239b4b30ad9b05a96329`)
  - Resolved `capture_at=2026-12-17T22:48:14.175600` -> `offset_us=1000000`, `clock_quality=synthetic_replay`, `clock_basis=synthetic_replay_utc`
  - `/frame?capture_at=...` -> `200`, measured `X-FrameFlux-Offset-Error-Us=0` (`0` µs error)

## 3. Verification Commands & `OP.2` / `B.5` Handoff Contract

- `.\.venv\Scripts\python.exe -m pytest -q`: **80 passed, 4 skipped** (includes 3 new tests in `backend/tests/test_b4_playback.py` plus existing `test_native_media.py` and `test_api.py` recorded-file playback regressions).
- `.\.venv\Scripts\ruff.exe check backend vision/contracts/schemas.py`: **0 errors**.
- `.\.venv\Scripts\python.exe scripts/validate_warehouse_registry.py`: **0 errors** (`sources_count=6`, `fixtures_count=4`, `queries_count=10`, `tracker_records=84`).
- `git diff --check`: **0 errors**.
- **Contract for `B.5` / `E.2` / `OP.2`:**
  - `B.5` and `E.2` consume `Recording` (`id`, `source_id`, `epoch_id`, `capture_start`, `capture_end`, `origin_pts_us`, `duration_us`, `clock_quality`, `status="ready"`), `pts_to_offset_us` / `recording_offset_to_capture_at`, and `CoverageInterval(kind="indexed")` (keeping `indexed` distinct from `recorded`).
  - `OP.2` lineage recorded: archived segments carry `source_id`, `epoch_id`, `sha256`, `origin_pts_us`, and explicit `clock_quality` (`synthetic_replay` for looped MediaMTX fixture). Remaining `OP.2` DVC/FiftyOne/CVAT dataset roundtrip work and `B.5` durable `index_jobs` remain outside B.4.

## 4. Limitations

- **Authorization (pending J.1):** `/sources/{id}/coverage`, `/sources/{id}/playback/resolve`, and `/recordings/{id}/{playback,frame}` remain within the local development boundary until **J.1**.
- **Browser E2E & Standalone `warehouse_workflow`:** Browser Playwright playback against `/recordings/{id}/playback` was not executed in this run; recorded-file playback regressions were verified via `TestClient` in `test_native_media.py` and `test_b4_playback.py`.
