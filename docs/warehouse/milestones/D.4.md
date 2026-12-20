# Milestone D.4 — Persist Traceable Observations for Archive Indexing (`D.4`)

Status: **PASSED (implementation & tests complete on `work/warehouse-d4`; `tracker.yaml` `D.4` `in_progress` pending `OP.4` / `S3` closure; `E.2` periodic indexing & `E.4` search ranking remain in their own milestones)**
Base `origin/dev` SHA: `1d0ab03ec6f8bd09e3749a7b222b322eacafa37` (PR #6 merge of D.3, Alembic head `d3e4f5a6b7c8`)
Work branch: `work/warehouse-d4`
New Alembic Head: `d4e5f6a7b8c9` (additive on `d3e4f5a6b7c8`)
Environment: Windows (`win32`), Python `3.12.16`, PostgreSQL 17 (`pgvector/pgvector:pg17`), SQLite, Alembic, FastAPI, OpenCV, Pillow, `pytest==9.2.0`, `ruff`.

---

## 1. `VisualObservation` Contract & `E.3` Foreign-Key Reconciliation

- **Additive Migration (`d4e5f6a7b8c9`):** Creates `visual_observations` (`34` columns, `unique(observation_key)`, `CHECK offset_us >= 0`, `CHECK frame_width > 0 AND frame_height > 0`, indexes on `(recording_id, offset_us)` and `(source_id, capture_at)`). Existing `event_evidence` paths are preserved unchanged.
- **Keys & Provenance Retained:**
  - `id` (UUID PK), `observation_key` (`"{recording_id}:{requested_offset_us}:{kind}:{track_id or 'none'}:{model_id}@{model_version}:{pipeline_version}"` — uses the requested sample offset so retries/replays skip before decoding and remain idempotent).
  - `recording_id` (FK `recordings.id`), `source_id` (FK `video_sources.id`), `epoch_id`, `session_id` (nullable FK `stream_sessions.id`), `event_id` (nullable FK `temporal_events.id`), `segment_id` (nullable logical UUID for `E.2`).
  - `offset_us` (`decoded.actual_offset_us` from actual decoded frame), `capture_at` (resolved via B.4 `recording_offset_to_capture_at(recording, decoded.actual_offset_us)` so `offset_us` and `capture_at` describe the exact same decoded frame), `clock_quality`, `kind` (`crop` / `event` / `scene`), `selection_reason`, `model_id`, `model_version`, `pipeline_version`.
  - Normalized `bbox_x1/y1/x2/y2`, `frame_width`, `frame_height`, relative `crop_key`, `crop_sha256`, `crop_x1_px/y1_px/x2_px/y2_px`, `crop_padding_ratio`.
- **`E.2` / `E.3` Ownership Reconciliation:**
  - `E.3` (`visual_vectors_v1`) stores `observation_id`, `segment_id`, and `recording_id` as logical UUID references because `test_pgvector_store.py` and `verify_e3_pgvector.py` insert standalone vectors and `visual_segments` (`E.2`) does not exist yet.
  - `D.4` owns `visual_observations` (`id`, `recording_id`, `source_id`, `capture_at`, `offset_us`, `crop_key`, `crop_sha256`) and leaves `visual_vectors_v1.observation_id` as a logical reference until `E.2` wires `visual_segments` + `visual_observations` -> `visual_vectors_v1` together.
  - **Keys `E.2` will consume:** `VisualObservation.id` (-> `VisualVectorV1.observation_id`), `recording_id`, `source_id`, `segment_id`, `offset_us`, `capture_at`, `crop_key`, `crop_sha256`, `pipeline_version`.

---

## 2. Selection Policy, Padded Crop Extraction & Failure Handling

- **Selection Policy (`select_track_observations` in `backend/app/media/observations.py`):**
  - Persists representative observations rather than every transient box: `first_confirmed`, `zone_transition`, `appearance_change` (class change or `>= 35%` area/center shift), and bounded `periodic_fallback` (default `5_000_000` µs = `5.0 s` per track).
- **Original-Resolution Padded Crops (`compute_padded_crop_bounds` + `_atomic_write_jpeg`):**
  - Validates normalized `[0, 1]` boxes (`0 <= x1 < x2 <= 1`, `0 <= y1 < y2 <= 1`, finite), applies `padding_ratio = 0.10` (`10%` per side), clamps to `[0, frame_width] x [0, frame_height]`, and rejects tiny crops (`< 16 px` in width or height).
  - Writes JPEG atomically via `.tmp` + `os.replace` under `settings.evidence_dir / observations/{source_id}/{recording_id}/{obs_id}.jpg`; if DB commit fails, rolls back and unlinks any newly written crop files so no orphaned evidence remains.
- **Private Serving (`backend/app/api/recordings.py`):**
  - `GET /api/v1/recordings/{recording_id}/observations` and `GET /api/v1/observations/{observation_id}/crop` (`Cache-Control: private, no-store`, `resolve_storage_path` containment; local dev boundary pending `J.1`).
- **Event-to-Observation Alignment & Live Uncorrelated Events (`build_candidate_from_event`):** Requires `(event, recording)` with verified `event.recording_id == recording.id`, `event.stream_id == recording.source_id`, `event.epoch_id == recording.epoch_id`, and `event.capture_at is not None`. Derives the recording-local offset via B.4's `capture_at_to_recording_offset(recording, event.capture_at)` while preserving `event.confirmation_us` untouched on `TemporalEvent`. Uncorrelated live events or mismatched recordings raise `UncorrelatedEventError`.

---

## 3. Fixture Evidence, Commands & Test Results

- **Fixtures Verified:**
  - `synthetic-timestamp-marker` (`.models/warehouse/timestamp_marker.mp4`, `sha256=a3bd9f5cecbbe8769b178e5f48b1d5d2ffdc55e151e38456e11b90d402f9382c`, `640x360`):
    - Single-segment observation at `offset_us=4_500_000` decoded blue (`4–6 s`) marker; crop SHA-256 verified over `/api/v1/observations/{id}/crop`.
    - Second-segment D.3 event (`test_d3_second_segment_event_between_frames_and_mismatched_recording`, `seg0` `[0..6 s)` and `seg1` `[6..10 s)`): D.3 event at epoch `confirmation_us=7_000_000` (`capture_at = t0 + 7 s`) derived local `cand.offset_us = 1_000_000`, persisted `recording_id = seg1_id`, `offset_us = 1_000_000`, `capture_at = t0 + 7 s`, and decoded yellow (`6–8 s`) marker (`r > 180, g > 180, b < 80`).
    - Between-frame request (`1_015_000` µs at `24 FPS`): stored `obs.offset_us == decoded.actual_offset_us` (`!= 1_015_000`) and `obs.capture_at == seg0_end + timedelta(microseconds=obs.offset_us)`; retry skipped as duplicate (`skipped_duplicates=2`).
  - `smartspaces-warehouse-026-cam0` (`.models/warehouse/real-camera-026-0000.mp4`, `sha256=83ed232a2f5fe3031807ed19020e1a44fe386e89b68f9bea621797f1552c9cda`, `1920x1080`): frame `1218` (`offset_us=40_600_000`), `real_forklift_1` GT box `(0.48, 0.10, 0.57, 0.45)` produced exact `10%`-padded pixel bounds `[904, 70, 1112, 524]` (`208x454` JPEG).

| Check | Command | Outcome |
|---|---|---|
| Alembic Single Head | `.\.venv\Scripts\alembic.exe heads` | `d4e5f6a7b8c9 (head)` |
| PostgreSQL 17 Live Upgrade | `alembic upgrade head` on disposable `d4_mig_test` (`127.0.0.1:55433`) | Passed (`visual_observations` created, `34` columns) |
| D.4, D.3 & SKU47 Regression Suite | `.\.venv\Scripts\python.exe -m pytest backend/tests/test_d4_observations.py backend/tests/test_d3_events.py backend/tests/test_warehouse.py -v` | **`12 passed`** (`5` D.4 tests, `5` D.3 tests, `2` SKU47 warehouse tests) |
| D.3, D.2, Warehouse & Vision Suite | `.\.venv\Scripts\python.exe -m pytest vision/tests/ backend/tests/test_d4_observations.py backend/tests/test_d3_events.py backend/tests/test_d2_zones.py backend/tests/test_warehouse.py -q` | **`64 passed, 1 skipped`** (includes `SKU47` replay; live Roboflow endpoint test skipped without `FRAMEFLUX_ROBOFLOW_TEST_ENDPOINT`) |
| Registry, Lint & Diff | `.\.venv\Scripts\python.exe scripts/validate_warehouse_registry.py` + `ruff check` + `git diff --check` | Passed (`0` cycles, clean lint & diff) |

### Limitations
- Local dev access boundary only (`J.1` RBAC pending).
- `visual_vectors_v1.observation_id` FK enforcement and `visual_segments` linkage remain deferred to `E.2`.
