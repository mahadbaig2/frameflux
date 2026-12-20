# Milestone D.3 — Temporal Event Semantics and Provenance (`D.3`)

Status: **PASSED (implementation & tests complete on `work/warehouse-d3`; `tracker.yaml` `D.3`/`ML.6`/`OP.4` `in_progress` and `S3` pending `D.4` `visual_observations` and dense `ML.6` labels)**
Base `origin/dev` SHA: `090f0077ec5b8293698f8d2ecc2fce420aac023a` (PR #5 merge of `work/warehouse-d2`, Alembic head `c2d3e4f5a6b7`)
Work branch: `work/warehouse-d3`
New Alembic Head: `d3e4f5a6b7c8` (additive on `c2d3e4f5a6b7`)
Environment: Windows (`win32`), Python `3.12.16`, PostgreSQL 17 (`pgvector/pgvector:pg17`), SQLite, Alembic, FastAPI, Pydantic v2, `pytest==9.2.0`, `ruff`.

---

## 1. Existing Contract Trace & Compatibility Decisions

1. **Emitted Event to DB Row Trace:**
   - `TemporalEventEngine.update(detections, source_us)` -> `TemporalEventContract` (`vision/contracts/schemas.py`) -> `SessionManager._persist_events` (3 retries on `OperationalError` with exponential `0.1s`/`0.2s` backoff) -> `SessionManager._write_events` (`backend/app/streams/worker.py`) -> `TemporalEvent` (`temporal_events` table, `uq_temporal_event_idempotency` on `idempotency_key`) -> `GET /api/v1/events` (`backend/app/api/events.py`) and `POST /api/v1/warehouse/movements` (`backend/app/api/warehouse.py`).
2. **Existing `EventType` Enum & Coverage Semantics:**
   - `object_appeared`, `object_visibility_lost`, `object_entered_zone`, `object_exited_zone`, `object_crossed_line`, `object_count_changed`, `object_stationary`, `object_movement_resumed`, `scene_activity_changed`, `stream_disconnected`, `stream_recovered`, `coverage_interrupted`.
   - `CoverageStatus`: `covered`, `interrupted`, `degraded`.
3. **Idempotency Keys:**
   - Format: `"{session_id}:r{rule_revision}:{track_id}:{geom_part}:{event_type}:{seq}"`, where `geom_part` is `"{geometry_id}@g{geometry_revision}"` for versioned zones (or `geometry_id` / `"none"`). Stable across retries; distinct across sessions/epochs and geometry revisions.
4. **Legacy Compatibility Preserved:**
   - `backend/app/api/warehouse.py` (`SKU47` replay) relies on `object_entered_zone`, `object_exited_zone`, `coverage_status == "covered"`, `gap_flag == False`, and `STOP = {"coverage_interrupted", "object_visibility_lost", "stream_recovered"}`.
   - `TemporalRuleConfig.require_prior_outside_for_entry` defaults to `True` (requiring confirmed outside -> inside movement before emitting `object_entered_zone`), while `require_prior_outside_for_entry=False` preserves the explicit legacy initial-occupancy compatibility path.

---

## 2. Temporal Transitions & Timing

- **Startup Inside Zone vs. Observed Entry:** Tracks first observed inside a zone record initial occupancy (`active_zones`, `zone_entered_us`, `initial_occupancy_zones`) without emitting a false `object_entered_zone`; subsequent confirmed exit emits `object_exited_zone` with `dwell_ms` in `reason`.
- **Confirmed Exit & Occlusion Near Exit:** Zone exit requires `confirm_samples` consecutive outside observations. Missed detections (`< loss_timeout_us=2.0 s`), confirmed visibility loss (`>= 2.0 s` -> `object_visibility_lost`), coverage gaps (`> gap_threshold_us=1.5 s` -> `coverage_interrupted`), and `close_session()` (`coverage_interrupted`) never fabricate `object_exited_zone`.
- **Effective Source Timestamps & Confirmation Latency:** Duplicate or out-of-order `source_us <= _last_analyzed_us` samples are ignored in `TemporalEventEngine.update` (and rejected at `SessionManager.submit_packet`). Zone entry latency equals `(confirm_samples - 1) * sample_interval_us` bounded below by `zone.min_dwell_ms * 1000` (e.g., `200 ms` for `confirm_samples=2, min_dwell_ms=200` at `5 Hz`).
- **Stationary & Movement Resumed:** Evaluated strictly as image-plane normalized `[0, 1]` anchor displacement (`stationary_window_us = 3_000_000`, `stationary_max_displacement = 0.02`) -> `object_stationary` / `object_movement_resumed`. Carrying, falling, and metric speed claims remain outside deterministic geometry.

---

## 3. Provenance, Retries & Handoff to `D.4`

- **Additive Migration (`d3e4f5a6b7c8`):** Adds `epoch_id` (`VARCHAR(36)`, indexed), `clock_quality` (`VARCHAR(32)`, server default `"unknown"`), `capture_at` (`TIMESTAMPTZ`, nullable), and `recording_id` (`VARCHAR(36)`, nullable) to `temporal_events`.
- **B.4 Capture Mapping (`SessionManager._resolve_capture_provenance`):** Resolves `capture_at` and `recording_id` via `recording_offset_to_capture_at` only when a `ready` `Recording` matches `(stream_id, epoch_id)` with known `clock_quality != "unknown"` and `0 <= confirmation_us <= duration_us`. Otherwise `capture_at = None`, `recording_id = None`, and `confirmation_us` + `clock_quality` are preserved (never substituting `committed_at`).
- **Handoff to `D.4`:** `D.4` (`visual_observations`) will link observations to `TemporalEvent.id`, `session_id`, `epoch_id`, `track_id`, `confirmation_us`, `capture_at`, `recording_id`, and `(geometry_id, geometry_revision)` without fabricating foreign keys before `visual_observations` exists.

---

## 4. Verification Commands, `ML.6` / `OP.4` Evidence & Limitations

| Check | Command | Outcome |
|---|---|---|
| Alembic Single Head | `.\.venv\Scripts\alembic.exe heads` | `d3e4f5a6b7c8 (head)` |
| PostgreSQL 17 Live Upgrade | `alembic upgrade head` on disposable `d3_mig_test` (`127.0.0.1:55433`) | Passed (`epoch_id`, `clock_quality`, `capture_at`, `recording_id`, `geometry_revision` verified) |
| D.3 Temporal, Provenance, Retry & SKU47 Suite | `.\.venv\Scripts\python.exe -m pytest vision/tests/test_d3_temporal_semantics.py backend/tests/test_d3_events.py backend/tests/test_warehouse.py backend/tests/test_d2_zones.py -v` | **`13 passed`** (startup-inside, legacy compat, occlusion near exit, stationary/resumed, `OperationalError` retry, duplicate replay, B.4 `capture_at`, `SKU47` match + `206` Range playback + `SKU48` no-match) |
| Vision Regression Suite | `.\.venv\Scripts\python.exe -m pytest vision/tests/ -q` | **`50 passed, 1 skipped`** (live Roboflow endpoint test skipped without `FRAMEFLUX_ROBOFLOW_TEST_ENDPOINT`) |
| Registry, Lint & Diff | `.\.venv\Scripts\python.exe scripts/validate_warehouse_registry.py` + `ruff check` + `git diff --check` | Passed (`0` cycles, clean lint & diff) |

### `ML.6` & `OP.4` Status
- **`ML.6` (`in_progress`):** Synthetic event timing, confirmation latency, and transition semantics verified (`5` new tests in `test_d3_temporal_semantics.py`). Real-footage event precision/recall (`+/- 1 s` tolerance) is not claimed because dense multi-frame zone-crossing labels are not yet provisioned in `benchmarks/warehouse_reference.json`.
- **`OP.4` (`in_progress`):** Event-level provenance (`geometry_revision`, `epoch_id`, `clock_quality`, `capture_at`, `recording_id`) is persisted on `temporal_events`; observation/crop provenance awaits `D.4`.
