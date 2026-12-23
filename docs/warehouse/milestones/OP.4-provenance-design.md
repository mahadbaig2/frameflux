# OP.4 Provenance Design — Perception Configuration & Release Lineage

Status: **DESIGN ONLY (`work/warehouse-d-s3-prep`; no ORM/migration edits in this PR)**
Baseline `origin/dev` SHA: `0aa54bcf83417ab68e48a26625926070f7ae4131` (PR #12 merge)
Current Alembic Head: `e4a2b9d1c603` (`e4a2b9d1c603_index_versions_and_coverage_version.py`)
Pending Schema Branch: `J.1` (`backend/migrations/versions/j1a2b3c4d5e6_auth_rbac_camera_permissions.py`, `in_progress`)

---

## 1. Current State vs. OP.4 Gap

Per the S3 audit in `docs/warehouse/tracker.yaml`:
- **Already persisted:**
  - `TemporalEvent` (`temporal_events`): `model_id`, `model_version`, `rule_revision`, `geometry_id`, `geometry_name`, `geometry_revision`, `epoch_id`, `clock_quality`, `capture_at`, `recording_id`, `idempotency_key`.
  - `VisualObservation` (`visual_observations`): `model_id`, `model_version`, `pipeline_version`, `recording_id`, `source_id`, `epoch_id`, `session_id`, `event_id`, `offset_us`, `capture_at`, `clock_quality`, `crop_sha256`, `observation_key`.
  - `StreamSession` (`stream_sessions`): `config_revision`, `model_id`, `model_version`, `time_base`.
- **Missing for OP.4 closure:**
  1. `tracker_config_hash` is not computed or persisted on `StreamSession`, `TemporalEvent`, or `VisualObservation`.
  2. `rule_revision` (and `rule_config_hash` / `geometry_revision`) is absent on `VisualObservation`.
  3. `detector_release_id` (immutable `OP.3` detector package / MLflow release reference) is not yet linked because `OP.3` remains `in_progress`.

---

## 2. Provenance Field Sources & Reuse

| Field | Source & Canonical Computation | Reused Existing Metadata |
|---|---|---|
| `tracker_config_hash` (`VARCHAR(64)`) | SHA-256 of canonical JSON (`sort_keys=True, separators=(",",":")`) of `TrackerConfig` (`track_activation_threshold`, `high_conf_det_threshold`, `minimum_consecutive_frames`, `lost_track_buffer`, `minimum_iou_threshold`, `class_smoothing`, `class_smoothing_window`, `class_switch_margin`), `trackers` pkg version (`"2.7.1"`), `display_threshold`, and `target_fps`. | `vision/tracking/session_tracker.py::TrackerConfig` |
| `rule_revision` (`INTEGER`) & `rule_config_hash` (`VARCHAR(64)`) | `TemporalRuleConfig.rule_revision` + SHA-256 of `TemporalRuleConfig` fields (`min_confirm_hits`, `confirm_window_us`, `loss_timeout_us`, `gap_threshold_us`, `zone_cooldown_us`, `line_cooldown_us`, `require_prior_outside_for_entry`, `stationary_window_us`, `stationary_max_displacement`). | `vision/events/temporal_engine.py::TemporalRuleConfig`, `SourceZoneRevision.geometry_sha256` |
| `detector_release_id` (`VARCHAR(128)`, nullable) & `model_id` / `model_version` | Reuses `DetectorAdapter.model_id` and `DetectorAdapter.model_version` (`caffe-52eed8be8052`, `loco-3760e6c7dac8`, `roboflow-38:coco/38`). When `OP.3` (`C.3` / `ML.5`) registers an immutable `frameflux-detector` release, runtime pins `detector_release_id` (e.g. `frameflux-detector@v1:<sha256_12>`) from the release manifest rather than mutable aliases. | `vision/detection/adapters.py`, `ml/datasets/manifests/sources.yaml` |

---

## 3. Record Placement, Retries, Replays & Legacy Rows

### 3.1 Where Fields Live
- **`stream_sessions` (`StreamSession`):** Add `tracker_config_hash` (`VARCHAR(64)`, nullable), `rule_config_hash` (`VARCHAR(64)`, nullable), `detector_release_id` (`VARCHAR(128)`, nullable). Set once when `VisionEngine` loads for the session.
- **`temporal_events` (`TemporalEvent`):** Add `tracker_config_hash` (`VARCHAR(64)`, nullable, indexed) and `detector_release_id` (`VARCHAR(128)`, nullable). (`rule_revision` and `geometry_revision` already exist.)
- **`visual_observations` (`VisualObservation`):** Add `tracker_config_hash` (`VARCHAR(64)`, nullable, indexed), `rule_revision` (`INTEGER`, nullable), `geometry_revision` (`INTEGER`, nullable), and `detector_release_id` (`VARCHAR(128)`, nullable).

### 3.2 Archive Retries & Replays
- **Retries (same run):** `TemporalEvent.idempotency_key` and `VisualObservation.observation_key` deduplicate transient DB retries (`OperationalError`), preserving the exact `tracker_config_hash`, `rule_revision`, `geometry_revision`, and `model_version` of the original attempt.
- **Replays under a new config:** Include `tracker_config_hash[:12]` in `ObservationCandidate.pipeline_version` (or `observation_key`) and start a new `session_id` for `TemporalEvent` replays. New-config runs coexist alongside historical rows without overwriting prior provenance.

### 3.3 Legacy-Row Behavior, Migration & Rollback
- **Legacy rows:** All new columns are `nullable=True` with no synthetic backfill; pre-OP.4 rows retain `NULL` (explicitly unknown config hash rather than fabricated defaults).
- **Migration & Rollback:** Single additive Alembic migration using `context.is_offline_mode()` + `sa.inspect(bind)` (matching `D.2`/`D.3` pattern) so both online SQLite/PostgreSQL and `--sql` offline DDL succeed. `downgrade()` drops the added index and columns cleanly.

---

## 4. Coordination, Overlapping Files & Migration Predecessor

- **Coordination with Track C (`OP.3`):** `OP.4` does not block on `ML.5` training; it consumes `DetectorAdapter.model_id` / `model_version` immediately and accepts optional `detector_release_id` once `OP.3` finalizes the `frameflux-detector` registry package.
- **Overlapping ORM / Code Files (Owned by OP.4 Implementation):**
  - `vision/tracking/session_tracker.py` (`TrackerConfig.config_hash()`)
  - `vision/contracts/schemas.py` (`PredictionMessage`, `TemporalEventContract` optional `tracker_config_hash`)
  - `vision/engine/pipeline.py` & `vision/events/temporal_engine.py`
  - `backend/app/database/models.py`, `backend/app/streams/worker.py`, `backend/app/media/observations.py`
  - `backend/app/api/events.py`, `backend/app/api/recordings.py`
- **Future Migration Predecessor:** Current head on `origin/dev` is `e4a2b9d1c603`. **J.1** owns the only pending schema branch (`j1a2b3c4d5e6_auth_rbac_camera_permissions.py`). When OP.4 implementation starts, verify `alembic heads` and set `down_revision` to `e4a2b9d1c603` (or `j1a2b3c4d5e6` if J.1 has merged first).

---

## 5. Planned OP.4 Acceptance Test

1. Seed a `ready` `Recording` (`timestamp_marker.mp4` or approved warehouse clip) and a `SourceZone` (`revision=1`).
2. Run replay **A** with `TrackerConfig(class_smoothing=False)` (`tracker_config_hash = H1`) and replay **B** with `TrackerConfig(class_smoothing=True)` (`tracker_config_hash = H2`, `H1 != H2`).
3. Assert persisted `StreamSession`, `TemporalEvent`, and `VisualObservation` rows carry exact `H1` vs `H2`, `rule_revision`, `geometry_revision`, `model_id`, and `model_version`.
4. Re-run replay **A** (retry/duplicate): assert `0` new rows inserted and `H1` rows remain untouched; verify `crop_sha256` reproduces identically from the decoded frame.
