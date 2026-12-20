# Milestone E.2 — Periodic Archive Scene Indexing (`E.2`)

Status: **PASSED (Real PostgreSQL 17.12 + pgvector 1.0.0 + cached OpenCLIP verified; `E.4` backfill/cutover remains in its own milestone)**
Starting `origin/dev` SHA: `b54ebe29d93ed1ee9f97a97171825b510bc164ff` (Merge PR #7 from `work/warehouse-d4`, including `858a3d9d14e11221087c9634b37c2ecd6b7714f4`)
Work branch: `work/warehouse-e2`
New Alembic Head: `e2f1a8c3d502` (additive on `d4e5f6a7b8c9`)
Evaluation Date: `2026-12-21`

---

## 1. Schema, Migration Graph & Deferred E.3 FK Reconciliation

- **Migration Graph:** `d4e5f6a7b8c9` (`visual_observations`) -> **`e2f1a8c3d502`** (`backend/migrations/versions/e2f1a8c3d502_visual_segments_and_fk_reconcile.py`).
- **New Table (`visual_segments`):**
  - Half-open `[start_offset_us, end_offset_us)` windows clipped to `recording.duration_us`, with `segment_key` (`{recording_id}:{start_offset_us}:{end_offset_us}:{index_version}`), `UniqueConstraint(recording_id, start_offset_us, end_offset_us, index_version)`, `CHECK (start_offset_us >= 0 AND end_offset_us > start_offset_us)`, `CHECK (capture_end > capture_start)`, and `state` (`pending` | `ready` | `partial` | `failed`).
- **Reconciled Foreign Keys (`e2f1a8c3d502`):**
  - `fk_visual_observations_segment_id` (`visual_observations.segment_id -> visual_segments.id`, `ON DELETE SET NULL`)
  - `fk_visual_vectors_v1_observation_id` (`visual_vectors_v1.observation_id -> visual_observations.id`, `ON DELETE CASCADE`)
  - `fk_visual_vectors_v1_segment_id` (`visual_vectors_v1.segment_id -> visual_segments.id`, `ON DELETE CASCADE`)
  - `fk_visual_vectors_v1_recording_id` (`visual_vectors_v1.recording_id -> recordings.id`, `ON DELETE CASCADE`)
- **Populated Migration Safety:** On `upgrade()`, any pre-E.2 standalone `visual_vectors_v1` rows lacking parent `visual_observations`/`visual_segments`/`recordings` rows are archived into `visual_vectors_v1_orphan_archive` before enforcing the FKs; verified with `1` seeded orphan row (`archived_orphans = 1`, `active_vectors_after_mig = 0`) and clean `downgrade -> upgrade` roundtrip.
- **Note on `e3f1a9c2b401`:** Updated `e3f1a9c2b401` to create the pre-E.2 `visual_vectors_v1` columns explicitly (without E.2 FKs) so fresh `base -> head` Alembic upgrades succeed cleanly.

---

## 2. Segmenter, D.4 Transaction Compatibility & B.5 Lease Boundary

- **Segmenter (`backend/app/memory/segmenter.py`):**
  - `build_segment_windows()` partitions each `ready` recording into 5-second windows (`5_000_000` µs), clipping the final window to `duration_us` and sampling `[0, 2_500_000]` µs offsets (at least `start_offset_us` for short final windows).
  - `sample_segment_frames()` decodes frames sequentially via PyAV (`pts_to_offset_us`), preserving actual decoded PTS-derived `offset_us`, `capture_at`, and `clock_quality`, and handling partial EOF explicitly.
- **D.4 Transaction-Compatible Path (`backend/app/media/observations.py`):**
  - Added `commit: bool = True` to `persist_recording_observations()`, preserving existing callers while allowing `commit=False` (`db.flush()`) under an outer transaction.
- **Archive Index Processor (`backend/app/memory/indexer.py`) & Worker (`backend/app/jobs/worker.py`, `backend/app/jobs/repository.py`):**
  - `E2ArchiveIndexProcessor` validates `openclip-vit-b-32-laion2b_s34b_b79k` (`512`-dim, `l2`, digest `ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6`), processes one segment window per chunk in bounded batches (`batch_size=4`), and offloads blocking PyAV decode (`sample_segment_frames`, `decode_frame_at_offset`), crop JPEG reads (`_load_crop_rgb`), and OpenCLIP inference (`encode_images`) via `asyncio.to_thread(...)` while keeping all `AsyncSession` reads/writes strictly on the owning event loop.
  - When a chunk loses its lease or is cancelled, `chunk_task.cancel()` aborts before any late decode/inference result touches `db`, rolling back uncommitted writes and preserving the last committed `cursor_us` and coverage.
  - Unusable/partial segments (`zero_frames_decoded`, `partial_eof_samples`) record `VisualSegment.state = "failed" | "partial"` and an explicit `CoverageInterval(kind="indexed", status="gap", reason=...)` (`ON CONFLICT DO NOTHING` so retries never duplicate). When `IndexJobWorker` reaches the end of a recording with any non-`ready` segment, `complete_job()` marks `IndexJob.status = "completed_partial"` with `error_code = "incomplete_segments"` instead of `"completed"`.
  - Added `--e2-openclip` to `python -m backend.app.jobs.worker` while preserving `--fixture-smoke`.

---

## 3. Real PostgreSQL + OpenCLIP Workflow & Fault Recovery

- **Fixtures & Model:**
  - `taltech-aisle-close-crop` (`.models/warehouse/aisle-close.mp4`, `sha256=373b00fcd616b646ba61999f6e466f24860d5b6011c2adb770325ff46c919430`, `12.0 s`, `300x830`, `24 FPS`)
  - `synthetic-timestamp-marker` (`.models/warehouse/timestamp_marker.mp4`, `sha256=a3bd9f5cecbbe8769b178e5f48b1d5d2ffdc55e151e38456e11b90d402f9382c`, `10.0 s`, `640x360`, `24 FPS`)
  - `openclip-vit-b-32-laion2b_s34b_b79k` (`512`-dim `float32`, `HF_HUB_OFFLINE=1` from local cache, `load_s = 11.539 s`)
- **Measured End-to-End Results (`reports/E.2/e2_evidence.json`, PostgreSQL 17.12 + `vector 1.0.0`):**
  - **Mid-recovery (after 1st 5s chunk + worker stop):** `cursor_us = 5_000_000`, `recorded_seconds = 12.0`, `indexed_seconds = 5.0`.
  - **Lease expiry fault:** After `1.2 s` expiry of a `1 s` lease, `advance_cursor()` raised `StaleLeaseError` and rolled back the uncommitted chunk (`indexed_seconds` remained `5.0`).
  - **After resume (`e2-worker-2`):** Completed remaining 2 segments (`[5s, 10s)` + final short `[10s, 12s)`) in `0.592 s` (`5.07 imgs/s` end-to-end); `cursor_us = 12_000_000`, `segments_committed = 3`, `observations_committed = 5`, `vectors_committed = 5`, `indexed_seconds = 12.0`.
  - **Slow-chunk heartbeat renewal & reclaim prevention:** With `lease_seconds = 2`, `heartbeat_interval_s = 0.4`, and a `2.6 s` offloaded `encode_images` delay, a contending `claim_next_job` at `1.3 s` returned `None` (`slow_chunk_contender_reclaim: null`) and `e2-hb-worker` completed cleanly.
  - **Mid-chunk cancellation:** Cancelling `e2-openclip-cancel` during chunk 2 (`1.8 s` offloaded inference) discarded late inference and preserved `cursor_us = 5_000_000` with `status = "cancelled"`.
  - **Early failed window followed by good windows:** Window `[0, 5s)` returning `[]` (`zero_frames_decoded`) followed by good `[5s, 12s)` produced `IndexJob.status = "completed_partial"`, `error_code = "incomplete_segments"`, and coverage `[("available", ""), ("available", ""), ("gap", "zero_frames_decoded")]`.
  - **Playback offset & retrieval smoke:** Final short-segment observation (`offset_us >= 10_000_000`) matched `decode_frame_at_offset` + `recording_offset_to_capture_at`; exact cosine search (`search_exact_cosine`) for `"narrow warehouse aisle with a pallet on the floor"` returned `5` hits with top-1 similarity `0.23618`.
  - **Missing media & encoder failure:** Both left `indexed_seconds = 0.0` and transitioned the job to retryable `pending` without false coverage or duplicate rows.

---

## 4. Checks & Exact Outcomes

| Check | Command | Exit | Outcome |
|---|---|---|---|
| Alembic head | `.\.venv\Scripts\alembic.exe heads` | `0` | `e2f1a8c3d502 (head)` |
| `ruff check` | `.\.venv\Scripts\ruff.exe check ...` | `0` | All checks passed |
| Registry validation | `.\.venv\Scripts\python.exe scripts/validate_warehouse_registry.py` | `0` | `sources=6, fixtures=4, queries=10, tracker=84` (`0` cycles) |
| Live PG + OpenCLIP E2E | `docker run ... frameflux-e2-encoder:py312-cpu python scripts/verify_e2_postgres.py` | `0` | Orphan migration, 3 segments / 5 obs / 5 vectors, slow-chunk heartbeat, mid-chunk cancel, `completed_partial` + gap, missing-media, and exact retrieval passed |
| `pytest` suite | `.\.venv\Scripts\python.exe -m pytest backend/tests/test_e2_archive_indexing.py backend/tests/test_index_jobs.py backend/tests/test_d4_observations.py backend/tests/test_pgvector_store.py backend/tests/test_semantic_encoder.py -v` | `0` | **`22 passed, 2 skipped`** (Torch smokes skipped in Windows host `.venv`, covered in `frameflux-e2-encoder:py312-cpu`) |

---

## 5. Remaining Limitations

- **Backfill & Version Cutover:** Historical corpus backfill, retention reconciliation, and atomic active-version cutover/HNSW evaluation belong to **E.4**.
- **Search & RBAC:** Hybrid RRF ranking (`F.2–F.3`) and `J.1` RBAC remain in their respective milestones.
