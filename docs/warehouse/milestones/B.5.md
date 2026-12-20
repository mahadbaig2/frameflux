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

## 2. Repository, Expiry-Before-Reclaim Fencing, Worker & `E.2` Contract

- **Repository (`backend/app/jobs/repository.py`):**
  - `enqueue_index_job`: `INSERT ... ON CONFLICT (idempotency_key) DO NOTHING` (PostgreSQL & SQLite) so concurrent duplicate requests resolve to the same `IndexJob`; rejects non-`ready` recordings (`InvalidJobStateError`).
  - `_active_lease_predicate(job_id, lease_token, ref_now)`: shared atomic write predicate (`status = 'running' AND lease_token = :token AND lease_expires_at IS NOT NULL AND lease_expires_at > :ref_now`) applied directly to `UPDATE` statements in `renew_lease`, `advance_cursor`, `complete_job`, and `fail_job`. A lease is active iff `lease_expires_at > ref_now` and expired at `lease_expires_at <= ref_now`, eliminating the race window between lease expiry and a second worker's reclaim.
  - `advance_cursor(..., work_fn=...)`: executes `work_fn(db)` inside the same transaction prior to the fenced `UPDATE`; if the lease is expired, revoked, or cancelled (`rowcount != 1`), rolls back both the uncommitted chunk writes and the cursor update and raises `StaleLeaseError`.
  - `claim_next_job`: exhausts expired `running` jobs with `attempt_count >= max_attempts` (`status='failed'`, `error_code='lease_attempts_exhausted'`), then claims one due `pending` or expired `running` job (`attempt_count < max_attempts`) via `FOR UPDATE SKIP LOCKED` on PostgreSQL (SQLite path explicitly single-worker for tests).
  - `fail_job`: exponential retry backoff (`base_backoff_s * 2^(attempt_count - 1)`) up to `max_attempts`, then terminal `failed`.
  - `cancel_job`: idempotent cancellation clearing lease fields and fencing any active worker.
- **Worker, Heartbeat & `E.2` Contract (`backend/app/jobs/worker.py`):**
  - `IndexJobWorker` requires an explicit `IndexProcessor` (`ValueError` if omitted) and CLI `python -m backend.app.jobs.worker` requires `--fixture-smoke` to opt into `FixtureIndexProcessor` (refusing to silently complete real archive jobs while `E.2` is pending).
  - During `process_chunk(db, job, recording)`, `_run_chunk_with_heartbeat` renews the lease every `max(0.25, lease_seconds / 3.0)` seconds in a separate `AsyncSession` and cancels `chunk_task` immediately on `StaleLeaseError`. `E.2` processors must keep chunk side effects inside the provided `db` transaction (never committing early) and honor `asyncio.CancelledError` so aborted chunks roll back cleanly.
- **API Routes (`backend/app/api/recordings.py`):**
  - `POST /api/v1/recordings/{recording_id}/index` (`202`, idempotent by `pipeline_version`, `404` missing, `409` non-`ready`)
  - `GET /api/v1/index-jobs/{job_id}` (`200`, `404`)
  - `POST /api/v1/index-jobs/{job_id}/cancel` (`200`, idempotent, `404`)

## 3. Verification Commands, Observed Fixes & Results

- **Committed PostgreSQL Verifier (`scripts/verify_b5_postgres.py`):**
  - Command: `.\.venv\Scripts\python.exe scripts/verify_b5_postgres.py` against `pgvector/pgvector:pg17` (`127.0.0.1:15435`), exit `0`.
  - **Alembic roundtrip:** `upgrade head` (`e405ea7bfb14 -> ... -> a5f131caadad -> b5a1c2d3e4f6`), `downgrade a5f131caadad`, and re-`upgrade head` exited `0`.
  - **Concurrent duplicate enqueue (5 tasks):** resolved to single `IndexJob` (`30331d4d-23ce-49bd-87f2-aebe5aeacd37`).
  - **2-worker `FOR UPDATE SKIP LOCKED`:** `pg-worker-1` claimed `08ebefef-...` and `pg-worker-2` claimed `30331d4d-...`.
  - **Expiry-before-reclaim & rollback:** Subprocess `proc-crash` (`lease_seconds=2`) committed `cursor_us=1_000_000` then exited (`os._exit(1)`). After `2.3s` expiry and **before** any second claim, `renew_lease` (at exact `now=lease_expires_at` boundary), `advance_cursor` (with `work_fn` DB insert), `complete_job`, and `fail_job` all raised `StaleLeaseError`; the uncommitted `work_fn` row was rolled back, `cursor_us` remained `1_000_000`, and B.4 `query_source_coverage` reported `recorded_seconds=12.0`, `indexed_seconds=0.0`.
  - **Crash reclaim & completion:** `python -m backend.app.jobs.worker --fixture-smoke --worker-id proc-resumed --lease-seconds 10 --once` reclaimed (`attempt_count=2`) and completed to `cursor_us=3_000_000`.
  - **Repeated crash exhaustion & cancellation:** `max_attempts=2` across repeated lease expiries transitioned to `status="failed"` (`error_code="lease_attempts_exhausted"`); `cancel_job` -> `status="cancelled"`.
- **Observed Failures & Fixes During Follow-up:**
  - `verify_b5_postgres.py` initially passed `now=t0` (2026-12-18) to `claim_next_job` against a job enqueued at wall-clock `now()` (2026-12-20); aligned `enqueue_index_job(..., now=t0)` in Step 4.
  - Replaced `db.bind` with `db.get_bind()` in `repository.py` so `AsyncSession` dialect detection (`with_for_update(skip_locked=True)` on Postgres, naive UTC normalization on SQLite) works reliably.
- **Test & Lint Suite:**
  - `.\.venv\Scripts\python.exe -m pytest -q`: **83 passed, 4 skipped** (includes 3 tests in `backend/tests/test_index_jobs.py` covering expiry-before-reclaim rollback, crash exhaustion, explicit processor/CLI `--fixture-smoke` guard, long-chunk heartbeat renewal, and API routes).
  - `.\.venv\Scripts\ruff.exe check backend scripts/verify_b5_postgres.py vision/contracts/schemas.py`: **0 errors**.
  - `.\.venv\Scripts\python.exe scripts/validate_warehouse_registry.py`: **0 errors** (`84` tracker records).
  - `git diff --check`: **0 errors**.

## 4. Limitations

- **SQLite Concurrency:** SQLite is strictly single-worker for unit/API tests (`SKIP LOCKED` is PostgreSQL-only).
- **Deferred Indexing/Search Work:** Production embedding generation (`E.2`) and durable search jobs (`F.4`) remain in their respective milestones; `J.1` RBAC is still pending for `/recordings/{id}/index` and `/index-jobs/*`.
