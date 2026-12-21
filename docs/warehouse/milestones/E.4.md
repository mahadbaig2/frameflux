# Milestone E.4 — Resumable Backfill and Index Cutover (`E.4` + `OP.5`)

Status: **PASSED (Real PostgreSQL 17.12 + pgvector 1.0.0 + cached OpenCLIP verified; `S4` pending review)**
Starting `origin/dev` SHA: `7d92db6f6b5b946c66ef5f0dc94ff3a0ba7b6c74` (Merge PR #8 from `work/warehouse-e2`, including `fdf1074700ca44456ef59e95a515b68f43f75cda`)
Work branch: `work/warehouse-e4`
New Alembic Head: `e4a2b9d1c603` (additive on `e2f1a8c3d502`)
Evaluation Date: `2026-12-21`

---

## 1. Index Version Contract & Schema (`e4a2b9d1c603`)

- **New Tables & Columns (`backend/app/database/models.py`, `backend/migrations/versions/e4a2b9d1c603_index_versions_and_coverage_version.py`):**
  - `index_versions`: `index_version` (PK), `model_key` (FK `embedding_models.model_key`), `checkpoint_digest`, `dimension`, `preprocess_revision`, `tokenizer_revision`, `normalization`, `sampling_config_json`, `status` (`candidate` | `active` | `previous` | `retired`), `previous_version`, `activated_at`, `rolled_back_at`, plus PostgreSQL partial unique index `uq_index_versions_single_active` (`WHERE status = 'active'`).
  - `index_cutover_audit`: append-only `activate` / `rollback` audit log (`from_version`, `to_version`, `reason`, `checks_json`).
  - `coverage_intervals.index_version`: nullable indexed column so candidate `kind="indexed"` intervals never count toward active `query_source_coverage()`.
- **F.4 Search Job Pinning (`pin_active_index_version` in `backend/app/memory/cutover.py`):**
  - F.4 search jobs call `pin_active_index_version(db)` at job submission to freeze an immutable `PinnedIndexSnapshot` (`index_version`, `model_key`, `checkpoint_digest`, `dimension`, `preprocess_revision`, `tokenizer_revision`, `normalization`) and pass `index_version=snapshot.index_version` to `search_exact_cosine()`, ensuring consistent reads across concurrent cutovers or rollbacks.

---

## 2. Backfill CLI, Readiness Gate & Atomic Cutover/Rollback

- **CLI (`scripts/warehouse/reindex.py`):**
  - `backfill --index-version ... [--source-id ...] [--start-utc ...] [--end-utc ...] [--recordings-dir ...] [--dry-run]`: classifies recordings into `selected`, `already_indexed`, `completed_partial` (retaining `error_code`/`error_message`), `missing_media`, and `unavailable`; `--dry-run` leaves jobs, vectors, and active state untouched.
  - `check --index-version ... [--source-id ...] [--start-utc ...] [--end-utc ...]`: backfill diagnostic that verifies >=1 `completed` job, zero `completed_partial`/`pending`/`running`/`failed` jobs, zero coverage gaps, and `indexed_seconds >= recorded_seconds` within the requested diagnostic scope (or full corpus when unfiltered).
  - `activate --index-version ... [--expected-active ...]`: global cutover command. Because there is a single global active `IndexVersion`, `activate_index_version()` and `reindex.py activate` reject narrowing filters (`source_ids`/`--source-id`, `start_utc`/`--start-utc`, `end_utc`/`--end-utc`) and always validate the **full archive corpus** — every `VideoSource` with `Recording` rows where `status == "ready"`, `capture_end IS NOT NULL`, and `duration_us > 0` across `[min(capture_start), max(capture_end)]` per source. Any `completed_partial`, `pending`, `running`, or `failed` `IndexJob` for `target_version`, or any unindexed gap (including a `ready` recording with `missing_media` whose `recorded` coverage interval lacks `indexed` coverage for `target_version`), causes `indexed_seconds < recorded_seconds` and blocks activation with `CutoverError`. On success, locks `index_versions` (`FOR UPDATE` on PostgreSQL), checks `expected_active_version` (`StaleCutoverError` on mismatch), demotes current active to `previous` + flushes, promotes target to `active`, and records `IndexCutoverAudit`.
  - `rollback [--expected-active ...]`: atomically restores `previous_version` to `active` and demotes current active to `candidate`.

---

## 3. Real PostgreSQL + OpenCLIP Workflow Results (`reports/E.4/e4_evidence.json`)

- **Fixture & Model:** `aisle-close.mp4` (`sha256=373b00fcd616b646ba61999f6e466f24860d5b6011c2adb770325ff46c919430`, `12.0 s`), `openclip-vit-b-32-laion2b_s34b_b79k` (`512`-dim `float32`, digest `ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6`, `HF_HUB_OFFLINE=1`, `load_s = 16.318 s`).
- **Observed Sequence:**
  1. `e4-openclip-v1` (`[0, 2.5s]`): `5` vectors, `12.0 s` active coverage, exact retrieval top-1 similarity `0.23618`.
  2. `e4-openclip-v2` (`[0, 1.5s, 3.0s]`): dry-run selected `1` recording with `0` jobs created; duplicate enqueue deduplicated to `1` job.
  3. Worker interrupted after segment 0 (`cursor_us = 5_000_000`), resumed to `12_000_000` with `8` vectors (`3 + 3 + 2`) and zero duplicates.
  4. Incomplete candidate `e4-openclip-incomplete` rejected by `check_candidate_readiness` and `activate_index_version` (`CutoverError`); stale `expected_active_version` rejected (`StaleCutoverError`).
  5. `e4-openclip-v2` scoped retrieval top-1 similarity `0.23777`; activated atomically (`previous_version = "e4-openclip-v1"`).
  6. `pin_active_index_version` resolved `e4-openclip-v2`; `rollback_index_version` restored `e4-openclip-v1` (`audit_events = 2`).

---

## 4. Checks & `S4` Gate Readiness

| Check | Command | Exit | Outcome |
|---|---|---|---|
| Alembic roundtrip (`PG 17`) | `alembic upgrade head -> downgrade e2f1a8c3d502 -> upgrade head` | `0` | `e4a2b9d1c603 (head)` |
| Live PG + OpenCLIP E2E | `docker run ... frameflux-e2-encoder:py312-cpu python scripts/verify_e4_postgres.py` | `0` | `v1=5` vecs, `v2=8` vecs, cutover + rollback passed |
| CLI smoke (`status` / `check`) | `.\.venv\Scripts\python.exe scripts/warehouse/reindex.py status` | `0` | Returned version state and `2` audit events |
| `pytest` suite (incl. 2-cam & narrow-time PG regression) | `.\.venv\Scripts\python.exe -m pytest backend/tests/test_e4_cutover.py backend/tests/test_e2_archive_indexing.py backend/tests/test_index_jobs.py backend/tests/test_pgvector_store.py backend/tests/test_semantic_encoder.py -v` | `0` | `19 passed, 2 skipped` (Torch smokes skipped on Windows host `.venv`) |
| `ruff`, registry, `git diff --check` | `ruff check ...`, `validate_warehouse_registry.py`, `git diff --check` | `0` | Clean |

- **`S4` Gate Status:** Left pending review in `docs/warehouse/tracker.yaml`. Unmet / carried-forward criteria: `ML.8` remains `skipped_conditional` (awaiting independent multi-camera paired data) and `K.1` held-out test split has `0` independent real cameras.
