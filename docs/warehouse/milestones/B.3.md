# Milestone B.3 — Independent Archive Segment Recorder (`B.3` + `OP.2` Archive Provenance)

Status: **PASSED (`work/warehouse-b3`; `OP.2` remains open for `B.4` playback/time-mapping and dataset pipeline)**
Base `origin/dev` SHA: `26d36d922a731a91c58458e6629031b8131058c1` (Merge PR #1 from `work/warehouse-integration-1`, including `9068aed46dd0f925000eeba214dda5af270af7c0`)
Environment:
- **Host:** Windows (`win32`), Docker `29.10.1` / Compose `v5.8.1`, Python `3.12.16` (`.venv`, `av==19.1.0`, `psycopg` 3, `alembic`, `pytest==9.2.0`, `ruff`)
- **MediaMTX Service:** `bluenviron/mediamtx:v1.22.1@sha256:6f34ff2cb70de9822abf090b51e9a99cebf90f763b764e2364931df9cc27219a` (Compose project `frameflux-b3`, profile `rtsp`, `127.0.0.1:8554->8554/tcp`)
- **Disposable PostgreSQL:** `pgvector/pgvector:pg17` on `127.0.0.1:15433`
- **Publisher Fixture:** `.models/warehouse/timestamp_marker.mp4` (`sha256=a3bd9f5cecbbe8769b178e5f48b1d5d2ffdc55e151e38456e11b90d402f9382c`, `h264`, `640x360`, `24.0` FPS, labeled `synthetic_replay`)

## 1. Archive Data Model, Ownership, and Migrations

- **Inputs & Ownership:** `ArchiveRecorderRunner` / `ArchiveRecorderManager` (`backend/app/media/recorder.py`) owns RTSP archive recording independently of `SessionManager` and `VisionProcess`. Reuses `validate_rtsp_target`, `resolve_secret_ref`, `apply_credentials`, `sanitize_error`, and `compute_backoff_delay` from `backend/app/streams/rtsp.py`.
- **Persisted Tables (`backend/app/database/models.py`, Alembic revision `f3a9c1b2d4e5` down-revising `d182a20f91c4`):**
  - `recordings`: UUID PK, `source_id` FK (`CASCADE`), `epoch_id`, unique private `storage_key`, `capture_start`/`capture_end`, `origin_pts_us` (`BigInteger`), `duration_us` (`BigInteger`), `clock_quality`, `codec`, `width`, `height`, `fps`, `byte_size` (`BigInteger`), `sha256`, `status` (`writing`/`ready`/`failed`/`deleting`/`missing`), `error_reason`, `expires_at`, `created_at`, plus `CHECK ((status != 'ready') OR (capture_end > capture_start AND duration_us > 0))` and `ix_recordings_source_start`.
  - `coverage_intervals`: UUID PK, `source_id` FK (`CASCADE`), `epoch_id`, `kind` (`recorded`/`indexed`), `start_at`/`end_at`, `status` (`available`/`gap`/`partial`), `reason`, `recording_id` FK (`SET NULL`), unique `canonical_key`.
  - `temporal_events`: `first_observed_us`, `last_observed_us`, and `confirmation_us` upgraded from 32-bit `Integer` to 64-bit `BigInteger` via `op.batch_alter_table("temporal_events")`.
- **Storage & Staging (`backend/app/core/config.py`, `backend/app/media/archive.py`):**
  - Private staging directory `.data/recordings/.staging/<source_id>/<epoch_id>/`; quarantine directory `.data/recordings/.quarantine/`; finalized segments published atomically via `os.replace` to `.data/recordings/<source_id>/<epoch_id>/<seq>_<id>.mp4` only after `probe_segment` confirms stream + decodable frames and `compute_sha256` hashes the file.
  - Partial/corrupt files are quarantined and never exposed as `ready`; `reconcile_archive` runs on API startup (`backend/app/main.py`) to mark missing ready files as `missing` + `gap`, mark crashed `writing` rows as `failed` + `gap`, and quarantine orphan staging files.

## 2. Live MediaMTX Recording, Inference-Stall Independence, and Outage Recovery

Executed against `frameflux-b3-mediamtx-1` (`127.0.0.1:8554/warehouse-test`) with `scripts/publish_rtsp_fixture.py --docker --loop`, `segment_seconds=4` (actual segment boundaries depend on H.264 GOP/keyframes):

- **Independence from Inference:**
  - Started `SessionManager` (`mobilenet-ssd`) and `ArchiveRecorderRunner` concurrently.
  - After 1 finalized segment arrived, killed the `VisionProcess` child and stopped the inference session (`simulated_detector_stall_stop`) while the publisher continued.
  - Finalized archive segments continued arriving (`count_before_inference_stop=1` -> `count_after_inference_stop=2`, plus segment `000002` finalized on publisher stop).
- **Outage & Recovery:**
  - Stopped publisher at `2026-12-17T22:05:51.360Z`: recorder persisted `CoverageInterval(status="gap", reason="recorder_exited_rc_0")` and `CoverageInterval(status="gap", reason="Error opening input files: Server returned 404 Not Found")` with credentials redacted in logs (`rtsp://***:***@host.docker.internal:8554/warehouse-test`).
  - Restarted publisher (`2026-12-17T22:06:19.606Z`): recorder reconnected automatically in a **new epoch** (`54f8186e-6afd-4cce-b600-cba5a526fb2d`) and finalized segment `000000` with zero duplicate keys and zero false continuity.
  - Stopped recorder cleanly: `state=stopped`, `0` leftover `ff-rec-*` containers.
- **Finalized Segments (all 4 decoded by `PyAV` and SHA-256 verified):**
  1. `000000` (epoch `c6e6e3ef-...`): `640x360` `h264`, `duration_us=6000000` (`6.0s`), `144` frames, `sha256=f2dfcaeadf3ec1a486f28eba24227690b2ad66b7bf5edd1433972ae80d887a0f`
  2. `000001` (epoch `c6e6e3ef-...`): `640x360` `h264`, `duration_us=4000000` (`4.0s`), `96` frames, `sha256=8ea81278c954c7fc06f28f05c6998c539db80fe9387ba922b0b7315fe7ec211e`
  3. `000002` (epoch `c6e6e3ef-...`): `640x360` `h264`, `duration_us=875000` (`0.875s`), `19` frames, `sha256=cfcf41706f36fb02e276742453d51b8e8e973a13ef6ef11c03919fb7a21f5058`
  4. `000000` (epoch `54f8186e-...`): `640x360` `h264`, `duration_us=4000000` (`4.0s`), `96` frames, `sha256=c38fba913f94286f0a33d12d88f6373adaa77481633d47f14d7c1a0cb366430d`

## 3. Validation Commands & Results

- `.\.venv\Scripts\python.exe -m pytest -q`: **66 passed, 2 skipped** (exit `0`; includes 5 new tests in `backend/tests/test_archive_recorder.py` covering command construction, probe/corrupt/unsupported-codec rejection, atomic publish idempotency, crash reconciliation, SQLite Alembic `upgrade -> BigInteger (5,000,000,000 us) -> downgrade -> upgrade`, and `/sources/{id}/recording/*` API validation).
- **Disposable PostgreSQL (`pgvector/pgvector:pg17`):** `alembic stamp d182a20f91c4` -> `upgrade head` -> inserted `5_000_000_000` µs into `temporal_events` and `recordings` -> verified exact 64-bit readback (`pg_event_us=5000001000`, `pg_rec_us=5000000000`) -> `downgrade d182a20f91c4` -> `upgrade head` (`exit 0`). Note: downgrading with >32-bit values present raises `NumericValueOutOfRange` in Postgres as expected; remove or archive >35.8-min rows before downgrading.
- `.\.venv\Scripts\ruff.exe check backend vision/contracts/schemas.py`: **0 errors** (exit `0`).
- `.\.venv\Scripts\python.exe scripts/validate_warehouse_registry.py`: **0 errors** (`sources_count=6`, `fixtures_count=4`, `queries_count=10`, `tracker_records=84`).
- `docker compose --profile rtsp config --quiet`: exit `0`.

## 4. Limitations & Open Scope

- **Unsupported Codecs & Browser Transcode:** Archive stream-copy currently accepts `h264`, `hevc`, and `h265` (`SUPPORTED_ARCHIVE_CODECS`), rejecting other codecs with `UnsupportedCodecError`; browser-compatible H.265 transcode/remux and HTTP range playback belong to **B.4**.
- **Scope Boundary:** **B.4** (PTS-to-UTC playback/seeking and coverage union API) and **B.5** (durable `index_jobs` with `FOR UPDATE SKIP LOCKED`) remain outside B.3.
- **Authorization (pending J.1):** `/sources/{id}/recording/*` and `/sources/{id}/recordings` remain in the local development boundary until **J.1**.
