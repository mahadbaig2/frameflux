# OP.4 — Perception Observation Provenance Implementation

- **Branch:** `work/warehouse-op4` (branched from PR #17 `work/warehouse-d-s3-prep` at `cdbecf12a0d71c0178bfc54ca9f5144dd31e95c2`; `origin/dev` baseline `0aa54bcf83417ab68e48a26625926070f7ae4131`)
- **Alembic Head Tested:** `e5f6a7b8c9d0` (single head; extends `e4a2b9d1c603`)
- **Coordinated Dependencies:**
  - PR #17 (`work/warehouse-d-s3-prep`): OP.4 provenance design + ML.6 label contract.
  - PR #15 (`work/warehouse-j1`, pending): shares `backend/app/database/models.py`. If J.1 (`j1a2b3c4d5e6`) merges to `dev` first, `e5f6a7b8c9d0` will be updated to extend `j1a2b3c4d5e6` and migration tests will be re-run before undrafting.
  - PR #18 (`work/warehouse-s2`, `OP.3` pending): defines immutable detector release `frameflux-detector-baseline-v1` in `ml/registry/detector_release.yaml`.

## 1. Implemented Provenance Path

| Layer | Component | Provenance Fields Added |
|---|---|---|
| Tracker & Rules | `vision/tracking/session_tracker.py`, `vision/events/temporal_engine.py` | `TrackerConfig.canonical_payload()` / `config_hash()` (SHA-256 of tracker params + `trackers_version="2.7.1"` + optional `display_threshold` / `target_fps`); `TemporalRuleConfig.canonical_payload()` / `config_hash()` |
| Contracts & Engine | `vision/contracts/schemas.py`, `vision/engine/pipeline.py` | Optional `tracker_config_hash` and `detector_release_id` on `PredictionMessage`, `TemporalEventContract`, `VisionEngine`, `TemporalEventEngine` |
| Backend Runtime | `backend/app/core/config.py`, `backend/app/streams/process.py`, `backend/app/streams/worker.py`, `backend/app/api/sessions.py` | `FRAMEFLUX_DETECTOR_RELEASE_ID` (`settings.detector_release_id`), `ManagedSession` metadata propagation into `StreamSession` and `TemporalEvent` |
| Observations & APIs | `backend/app/media/observations.py`, `backend/app/api/events.py`, `backend/app/api/recordings.py` | `ObservationCandidate` + `build_candidate_from_event()` propagate `tracker_config_hash`, `rule_revision`, `geometry_revision`, `detector_release_id`; `make_observation_key()` scopes keys by `tracker_config_hash[:12]`, `r{rule_revision}`, `g{geometry_revision}` when `tracker_config_hash` is set; `_serialize_event()` and `_serialize_observation()` expose the new fields |
| Schema & Migration | `backend/app/database/models.py`, `backend/migrations/versions/e5f6a7b8c9d0_op4_perception_provenance.py` | Nullable columns on `stream_sessions` (`tracker_config_hash`, `rule_config_hash`, `detector_release_id`), `temporal_events` (`tracker_config_hash`, `detector_release_id`), and `visual_observations` (`tracker_config_hash`, `rule_revision`, `geometry_revision`, `detector_release_id`) |

## 2. Legacy Rows, Replay, and Two-Config Verification

- **Legacy rows:** All new columns are nullable. Upgrading from `e4a2b9d1c603` to `e5f6a7b8c9d0` with pre-existing `stream_sessions`, `temporal_events`, and `visual_observations` rows preserves all rows with `NULL` provenance values.
- **Two-config replay & retry idempotency (`backend/tests/test_op4_provenance.py`):**
  - Revision A (`TrackerConfig(class_smoothing=False)`) and Revision B (`TrackerConfig(class_smoothing=True)`) produce distinct 64-char SHA-256 `tracker_config_hash` values on `StreamSession`, `TemporalEvent`, and `VisualObservation`, while carrying `detector_release_id="frameflux-detector-baseline-v1"`, `rule_revision=2`, and `geometry_revision=3`.
  - Retrying Revision A via `persist_recording_observations(..., apply_selection=False)` inserts `0` rows (`skipped_duplicates == len(ev_rows_a)`) and preserves Revision A's original rows and provenance.

## 3. ML.6 Handoff & Open Gates

- **Contract handed to B:** [`docs/warehouse/milestones/ML.6-label-contract.md`](ML.6-label-contract.md) (`ml6_sequence_v1`).
- **Existing evaluation entry point:** [`benchmarks/warehouse_eval.py`](../../../benchmarks/warehouse_eval.py) (`main()`, `evaluate_recording()`), documented in `ML.6-label-contract.md` §4.3 for `IDF1`/`HOTA` and `±1 s` event precision/recall once `ML.3` dense labels and `S1`/`S2` land.
- **Gates kept open:** `OP.4` remains `in_progress` (draft PR awaiting J.1/PR #17 merge order and `OP.3` merge), `ML.6` remains `in_progress` (awaiting `ML.3` dense labels), and `S3` remains `in_progress` (OPEN).
- **Local verification caveat:** Live PostgreSQL 17 migration execution was not run in this environment because `asyncpg` is not installed in `.venv` and the local Docker Postgres container is stopped; disposable SQLite upgrade/downgrade/upgrade with legacy rows passed.
