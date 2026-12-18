# Milestone B.5 — Durable Index Job Foundation (`B.5` + `Gate B` Foundation)

Status: **PASSED (`work/warehouse-b5`; `E.2` and `F.4` durable job consumers unblocked)**
Base `origin/dev` SHA: `dc182e8210eaa082eab623aef2a281aebca5012b` (Merge PR #3 from `work/warehouse-integration-3`, including B.4 and C.3)
Environment:
- **Host:** Windows (`win32`), Docker `29.10.1` / Compose `v5.8.1`, Python `3.12.16` (`.venv`, `psycopg` 3, `alembic`, `pytest==9.2.0`, `ruff`)
- **Disposable PostgreSQL:** `pgvector/pgvector:pg17` on `127.0.0.1:15435`

## 1. Durable Job Schema & Alembic Migration Graph

- **Migration Graph:** `a5f131caadad` (merge of `f3a9c1b2d4e5` B.3 + `e3f1a9c2b401` E.3) -> **`b5a1c2d3e4f6`** (`backend/migrations/versions/b5a1c2d3e4f6_durable_index_jobs.py`).
- **ORM Model (`IndexJob` in `backend/app/database/models.py`):**
  - Identity & references: `id` (UUID PK), `source_id` FK (`video_sources.id`, `CASCADE`), `recording_id` FK (`recordings.id`, `CASCADE`), `pipeline_version`, unique `idempotency_key` (`<recording_id>:<pipeline_version>`).
  - State & scheduling: `status` (`pending` | `running` | `completed` | `failed` | `cancelled`), `attempt_count`, `max_attempts`, `cursor_us` (`BigInteger >= 0`), `available_at`, `completed_at`.
  - Lease fencing: `lease_owner`, `lease_token`, `lease_expires_at`, `error_code`, `error_message`, plus `ix_index_jobs_claim_due (status, available_at, lease_expires_at)`.

## 2. Repository, Worker CLI, and API Contract (`E.2` / `F.4` Reusable)

- **Repository (`backend/app/jobs/repository.py`):**
  - `enqueue_index_job`: `INSERT ... ON CONFLICT (idempotency_key) DO NOTHING` (PostgreSQL & SQLite) so concurrent duplicate requests resolve to the same `IndexJob`; rejects non-`ready` recordings (`InvalidJobStateError`).
  - `claim_next_job`: transactional claim of due `pending` or lease-expired `running` jobs using `FOR UPDATE SKIP LOCKED` on PostgreSQL (SQLite path explicitly single-worker for tests).
  - `renew_lease`, `advance_cursor`, `complete_job`, `fail_job`: fenced on `status = 'running' AND lease_token = :token`; stale/reclaimed/cancelled tokens raise `StaleLeaseError` and roll back uncommitted work.
  - `fail_job`: exponential retry backoff (`base_backoff_s * 2^(attempt_count - 1)`) up to `max_attempts`, then terminal `failed`.
  - `cancel_job`: idempotent cancellation clearing lease fields and fencing any active worker.
- **Worker & CLI (`backend/app/jobs/worker.py`):**
  - `IndexProcessor` protocol (`process_chunk(db, job, recording) -> int | None`) + `FixtureIndexProcessor` for deterministic tests.
  - Start worker: `python -m backend.app.jobs.worker --worker-id <id> --lease-seconds 30 --poll-interval 0.5` (or `--once` for single-job execution); handles `SIGINT`/`SIGTERM` cleanly via `request_stop()` (and sets `WindowsSelectorEventLoopPolicy` on `win32` for `psycopg` async compatibility).
- **API Routes (`backend/app/api/recordings.py`):**
  - `POST /api/v1/recordings/{recording_id}/index` (`202`, idempotent by `pipeline_version`, `404` missing, `409` non-`ready`)
  - `GET /api/v1/index-jobs/{job_id}` (`200`, `404`)
  - `POST /api/v1/index-jobs/{job_id}/cancel` (`200`, idempotent, `404`)

## 3. Verification Results (SQLite + 2-Worker PostgreSQL)

- **Disposable PostgreSQL (`pgvector/pgvector:pg17`, `127.0.0.1:15435`):**
  - `alembic upgrade head` (`e405ea7bfb14 -> ... -> a5f131caadad -> b5a1c2d3e4f6`), `downgrade a5f131caadad`, and re-`upgrade head`: exit `0`.
  - **5 concurrent duplicate enqueues:** all 5 resolved to `f35ec86f-f6f8-4c84-bfcc-67e117e68d07`.
  - **2 concurrent workers (`FOR UPDATE SKIP LOCKED`):** `pg-worker-1` claimed `f35ec86f-...` and `pg-worker-2` claimed `ca98ff1e-...` independently.
  - **Separate-process crash & resume:** Subprocess 1 (`proc-crash`, `lease_seconds=2`) committed `cursor_us=1_000_000` then exited (`os._exit(1)`). B.4 `query_source_coverage` confirmed `recorded_seconds=9.0`, `indexed_seconds=0.0` while incomplete. After `2.3s` lease expiry, `python -m backend.app.jobs.worker --worker-id proc-resumed --lease-seconds 10 --once` reclaimed (`attempt_count=2`) and completed to `cursor_us=3_000_000`. Former owner's `old_token` raised `StaleLeaseError`.
  - **Retry exhaustion & cancellation:** `max_attempts=2` exhausted -> `status="failed"`; `cancel_job` -> `status="cancelled"`.
- **Test & Lint Suite:**
  - `.\.venv\Scripts\python.exe -m pytest -q`: **83 passed, 4 skipped** (includes 3 new tests in `backend/tests/test_index_jobs.py`).
  - `.\.venv\Scripts\ruff.exe check backend vision/contracts/schemas.py`: **0 errors**.
  - `.\.venv\Scripts\python.exe scripts/validate_warehouse_registry.py`: **0 errors** (`84` tracker records).
  - `git diff --check`: **0 errors**.

## 4. Limitations

- **SQLite Concurrency:** SQLite is strictly single-worker for unit/API tests (`SKIP LOCKED` is PostgreSQL-only).
- **Deferred Indexing/Search Work:** Production embedding generation (`E.2`) and durable search jobs (`F.4`) remain in their respective milestones; `J.1` RBAC is still pending for `/recordings/{id}/index` and `/index-jobs/*`.
