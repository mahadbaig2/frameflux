# Milestone D.2 — Persist Source-Scoped Zone Revisions (`D.2`)

Status: **PASSED (implementation & tests complete on `work/warehouse-d2`; `tracker.yaml` `in_progress` pending `OP.4` at S3; UI editor deferred to `I`, temporal event expansion deferred to `D.3`)**
Base `origin/dev` SHA: `0f1799fb67aa565f1374db6e1b105c73b2ba604e` (PR #4 merge of `work/warehouse-integration-4`, Alembic head `b5a1c2d3e4f6`)
Work branch: `work/warehouse-d2`
New Alembic Head: `c2d3e4f5a6b7` (additive on `b5a1c2d3e4f6`)
Environment: Windows (`win32`), Python `3.12.16`, PostgreSQL 17 (`pgvector/pgvector:pg17`), SQLite, Alembic, FastAPI, Pydantic v2, `pytest==9.2.0`, `ruff`.

---

## 1. Persistence & Migration Contract (`c2d3e4f5a6b7`)

- **Additive Migration (`backend/migrations/versions/c2d3e4f5a6b7_source_zone_revisions.py`):**
  - `down_revision = "b5a1c2d3e4f6"` (single Alembic head `c2d3e4f5a6b7`).
  - Creates `source_zones` and `source_zone_revisions` tables and adds nullable `temporal_events.geometry_revision` (`INTEGER`). Supports both online SQLite/PostgreSQL and offline `--sql` DDL generation.
- **`SourceZone` (`source_zones`):**
  - Stable source-scoped zone identity (`id` UUID PK, `source_id` FK -> `video_sources.id` `ON DELETE CASCADE`).
  - `UniqueConstraint("source_id", "name", name="uq_source_zones_source_name")` allows identical human-readable names across different cameras while preventing duplicates within the same source.
  - `kind` (`receiving`, `staging`, `aisle`, `loading_bay`, `dispatch`, `emergency_exit`, `general`), `current_revision` (`>= 1`), `enabled`, `created_at`, `updated_at`.
- **`SourceZoneRevision` (`source_zone_revisions`):**
  - Immutable revision snapshot keyed by `(zone_id, revision)` (`UniqueConstraint("zone_id", "revision")`), recording `parent_revision` (`None` for `revision=1`, `expected_revision` for edits), `source_id`, `name`, `kind`, `points_json`, `classes_json`, `min_dwell_ms`, `confirm_samples`, `anchor_policy`, `boundary_policy`, `enabled`, `geometry_sha256`, and `created_at`.

---

## 2. Geometry Validation, Boundary, Anchor & Hysteresis Rules

- **Polygon Validation (`vision.contracts.schemas.validate_polygon_points`, shared by `ZoneConfig`, `ZoneCreate`, `ZoneUpdate`):**
  - Coordinates must be finite and normalized to `[0.0, 1.0]`.
  - Requires `>= 3` vertices, `>= 3` distinct vertices, no consecutive duplicate vertices, positive Shoelace area (`> 1e-8`), and polygon simplicity (no self-intersecting or touching non-adjacent edges).
- **Deterministic Boundary Rule (`boundary_policy = "inclusive_edge"`):**
  - `vision.events.temporal_engine._point_in_polygon` checks `_on_segment` across all polygon edges/vertices (`eps = 1e-9`) first and returns `True` for any point on an edge or vertex before ray-casting the interior.
- **Ground-Contact Anchor (`anchor_policy = "bottom_center"`):**
  - `TemporalEventEngine._evaluate_geometry` evaluates zone membership using the bottom-center anchor `((x1 + x2) * 0.5, y2)` by default (configurable to `"center"` for legacy compatibility). Perspective/homography limitations remain: coordinates are 2D image-plane normalized `[0, 1]`, not metric floor-plane coordinates.
- **Boundary Jitter Hysteresis (`confirm_samples`, `min_dwell_ms`):**
  - Persisted zones default to `confirm_samples = 2` (`0.4 s` at `5.0 Hz` nominal sampling) for both enter and exit transitions, preventing single-frame boundary jitter from emitting false `object_entered_zone` / `object_exited_zone` events. Legacy `ZoneConfig` defaults `confirm_samples = 1` and `min_dwell_ms = 0` so existing unit tests and `config_json` zones remain backward-compatible.

---

## 3. Source-Scoped Zone API & Active Session Semantics

- **Endpoints (local dev boundary while `J.1` auth is pending):**
  - `GET /api/v1/sources/{source_id}/zones` (`?include_disabled=false`)
  - `POST /api/v1/sources/{source_id}/zones` (`201`, creates `revision=1`, `parent_revision=None`; `409` on duplicate name within `source_id`; `422` on invalid polygon)
  - `GET /api/v1/sources/{source_id}/zones/{zone_id}` (`?revision=<n>` returns any historical immutable revision; `404` if `zone_id` belongs to a different source)
  - `GET /api/v1/sources/{source_id}/zones/{zone_id}/revisions` (ascending revision history)
  - `PATCH /api/v1/sources/{source_id}/zones/{zone_id}` (atomic optimistic-concurrency update requiring `expected_revision`; returns `409` on stale or concurrent edit, preserves `zone_id`, increments `current_revision`, and appends immutable `SourceZoneRevision`)
- **Active Session Behavior:**
  - `POST /api/v1/sources/{source_id}/sessions` loads enabled persisted zone revisions via `load_effective_zones_for_source` (falling back to `VideoSource.config_json["zones"]` when no `source_zones` rows exist).
  - Running sessions remain pinned to the zone revision snapshot loaded at session start so mid-session edits never silently reinterpret in-flight track state; subsequent sessions pick up the new revision.

---

## 4. Geometry Provenance Metadata for `D.3`

- `ZoneConfig.revision` propagates into `TemporalEventContract.geometry_revision` and persists to `temporal_events.geometry_revision`.
- `TemporalEventEngine._next_idempotency_key` includes `@g{geometry_revision}` when `geometry_revision` is present, preventing key collisions across revisions.
- `SourceZoneRevision` provides `(zone_id, revision, parent_revision, geometry_sha256, anchor_policy, boundary_policy, confirm_samples, min_dwell_ms)` for `D.3` event provenance and replay verification.

---

## 5. Verification Commands & Results

| Check | Command | Outcome |
|---|---|---|
| Alembic Single Head | `.\.venv\Scripts\alembic.exe heads` | `c2d3e4f5a6b7 (head)` |
| PostgreSQL 17 Live Upgrade | `alembic upgrade head` on disposable `d2_mig_test` (`127.0.0.1:55433`) | Passed; created `source_zones`, `source_zone_revisions`, and `temporal_events.geometry_revision` |
| PostgreSQL Offline DDL | `alembic upgrade head --sql` | Passed (`0` errors) |
| D.2 Geometry, Persistence & Warehouse | `.\.venv\Scripts\python.exe -m pytest vision/tests/test_zone_geometry.py backend/tests/test_d2_zones.py backend/tests/test_warehouse.py -v` | **`9 passed`** (disposable SQLite migration, CRUD, source scoping, `409` concurrent edits, session isolation, boundary jitter, warehouse replay compatibility) |
| Vision Regression Suite | `.\.venv\Scripts\python.exe -m pytest vision/tests/ -q` | **`45 passed, 1 skipped`** (live Roboflow endpoint test skipped without `FRAMEFLUX_ROBOFLOW_TEST_ENDPOINT`) |
| Registry, Lint & Diff | `.\.venv\Scripts\python.exe scripts/validate_warehouse_registry.py` + `ruff check` + `git diff --check` | Passed (`0` cycles, clean lint & diff) |

### Limitations
- Local dev access boundary only (`J.1` RBAC pending).
- Zone editor UI is deferred to Milestone `I`; expanded temporal event types and full observation provenance are deferred to `D.3` / `OP.4`.
