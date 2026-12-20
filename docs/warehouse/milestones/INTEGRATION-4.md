# Integration Candidate 4 — `D.1` + `B.5` (`work/warehouse-integration-4`)

Status: **PASSED (Merged to `dev`; `D.2`, `D.3`, and `E.2` next)**
Base `origin/dev` SHA: `dc182e8210eaa082eab623aef2a281aebca5012b`
Integration Branch: `work/warehouse-integration-4`
Alembic Head: `b5a1c2d3e4f6` (single head)

## 1. Integrated Commits (Zero Conflicts)

| Track | Source Branch | Reviewed Input SHA | Cherry-Pick Commit | Notes |
|---|---|---|---|---|
| `D.1` | `origin/work/warehouse-d1` | `00afb7c3424639ada385b2d67140c2e95fc4a864` | `dda4fb0` | Tracking regressions, worker epoch/ordering tests, `D.1.md` |
| `B.5` (1/2) | `origin/work/warehouse-b5` | `06898e4` | `e8bf9f7` | Durable `IndexJob` table, `SKIP LOCKED` repository, lease-fenced worker, API routes |
| `B.5` (2/2) | `origin/work/warehouse-b5` | `4a24ace677cdfdaddb8f9a61a9ae320e355e6467` | `a09aa29` | Unexpired lease predicate before reclaim, crash exhaustion, explicit fixture opt-in, `scripts/verify_b5_postgres.py` |

## 2. Validation Results

| Check | Command / Scope | Exit | Outcome |
|---|---|---|---|
| Alembic Single Head & PG17 Upgrade | `alembic heads` + `alembic upgrade head` on `pgvector/pgvector:pg17` | `0` | Single head `b5a1c2d3e4f6`; upgraded `-> b5a1c2d3e4f6` cleanly |
| `B.5` PostgreSQL Verifier | `FRAMEFLUX_B5_PG_URL=... python scripts/verify_b5_postgres.py` | `0` | Downgrade/re-upgrade `b5a1c2d3e4f6 <-> a5f131caadad`, duplicate enqueue idempotency, `SKIP LOCKED` independent claims (`pg-worker-1`, `pg-worker-2`), `renew_boundary`/`advance_expired`/`complete_expired`/`fail_expired`/`uncommitted_write_rolled_back` all `true`, `resumed_attempt_count=2`, `final_cursor_us=3000000`, `crash_exhausted_status=failed`, `cancelled_status=cancelled` |
| Registry & Lint | `scripts/validate_warehouse_registry.py` + `ruff check vision/ backend/ benchmarks/ scripts/` | `0` | All passed (`sources=6`, `fixtures=4`, `queries=10`, `tracker=84`, `0` cycles) |
| `D.1` & `B.5` Focused Suite | `pytest vision/tests/test_tracking_regression.py backend/tests/test_worker_tracking.py backend/tests/test_index_jobs.py -v` | `0` | **`11 passed in 10.51s`** |
| Full Python Suite | `pytest -q` (disposable SQLite DB, provisioned assets) | `0` | **`91 passed, 4 skipped`** in `81.45s` |
