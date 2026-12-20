"""Reproducible disposable PostgreSQL verification for B.5 durable index jobs."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.database import CoverageInterval, IndexJob, Recording, VideoSource
from backend.app.jobs import (
    StaleLeaseError,
    advance_cursor,
    cancel_job,
    claim_next_job,
    complete_job,
    enqueue_index_job,
    fail_job,
    get_job,
    renew_lease,
)
from backend.app.media.coverage import query_source_coverage


async def _run_pg_checks(db_url: str) -> dict:
    report: dict = {"started_utc": datetime.now(UTC).isoformat()}
    eng = create_async_engine(db_url)
    maker = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)

    t0 = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
    src_id = str(uuid4())
    r1_id, r2_id, r3_id, r4_id = str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())

    async with maker() as db:
        db.add(VideoSource(id=src_id, name="PG Cam", source_type="rtsp", uri="rtsp://127.0.0.1:8554/warehouse-test"))
        await db.flush()
        for idx, (rid, dur) in enumerate(
            [(r1_id, 3_000_000), (r2_id, 3_000_000), (r3_id, 3_000_000), (r4_id, 3_000_000)]
        ):
            ep = str(uuid4())
            db.add(
                Recording(
                    id=rid,
                    source_id=src_id,
                    epoch_id=ep,
                    storage_key=f"{src_id}/{ep}/{idx:06d}.mp4",
                    capture_start=t0 + timedelta(seconds=idx * 10),
                    capture_end=t0 + timedelta(seconds=idx * 10, microseconds=dur),
                    duration_us=dur,
                    status="ready",
                )
            )
            await db.flush()
            db.add(
                CoverageInterval(
                    id=str(uuid4()),
                    source_id=src_id,
                    epoch_id=ep,
                    kind="recorded",
                    start_at=t0 + timedelta(seconds=idx * 10),
                    end_at=t0 + timedelta(seconds=idx * 10, microseconds=dur),
                    status="available",
                    recording_id=rid,
                    canonical_key=f"rec:{rid}",
                )
            )
        await db.commit()

    # 1. Concurrent duplicate enqueue (5 concurrent requests -> 1 row)
    async def _enq(rid: str) -> str:
        async with maker() as db:
            j = await enqueue_index_job(db, rid, pipeline_version="warehouse-v1", max_attempts=2)
            return j.id

    dup_ids = await asyncio.gather(*[_enq(r1_id) for _ in range(5)])
    assert len(set(dup_ids)) == 1
    report["concurrent_duplicate_enqueue_job_id"] = dup_ids[0]

    # 2. Enqueue r2_id and claim concurrently from 2 workers (FOR UPDATE SKIP LOCKED)
    await _enq(r2_id)

    async def _claim(wid: str) -> tuple[str | None, str | None]:
        async with maker() as db:
            j = await claim_next_job(db, wid, lease_seconds=5)
            return (j.id, j.lease_token) if j else (None, None)

    (c1_id, c1_tok), (c2_id, c2_tok) = await asyncio.gather(_claim("pg-worker-1"), _claim("pg-worker-2"))
    assert c1_id is not None and c2_id is not None and c1_id != c2_id
    report["skip_locked_independent_claims"] = {"pg-worker-1": c1_id, "pg-worker-2": c2_id}

    async with maker() as db:
        await complete_job(db, c1_id, c1_tok, final_cursor_us=3_000_000)
        await complete_job(db, c2_id, c2_tok, final_cursor_us=3_000_000)

    # 3. Expiry-before-reclaim fencing + uncommitted chunk rollback + process crash/resume
    async with maker() as db:
        j3 = await enqueue_index_job(db, r3_id, pipeline_version="warehouse-v1", max_attempts=3)
        j3_id = j3.id

    crash_script = (
        "import asyncio, os, sys\n"
        "if sys.platform == 'win32': asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())\n"
        "from backend.app.database import AsyncSessionLocal\n"
        "from backend.app.jobs import claim_next_job, advance_cursor\n"
        "async def main():\n"
        "    async with AsyncSessionLocal() as db:\n"
        "        j = await claim_next_job(db, 'proc-crash', lease_seconds=2)\n"
        "        assert j is not None\n"
        "        print(f'TOKEN:{j.lease_token}', flush=True)\n"
        "        print(f'EXP:{j.lease_expires_at.isoformat()}', flush=True)\n"
        "        await advance_cursor(db, j.id, j.lease_token, 1_000_000, lease_seconds=2)\n"
        "        os._exit(1)\n"
        "asyncio.run(main())\n"
    )
    p1 = subprocess.run([sys.executable, "-c", crash_script], capture_output=True, text=True)
    assert p1.returncode != 0
    old_token = next(ln.split("TOKEN:", 1)[1] for ln in p1.stdout.splitlines() if ln.startswith("TOKEN:"))

    # Wait for 2s lease expiry, then test all 4 mutations BEFORE any second worker reclaims!
    await asyncio.sleep(2.3)
    sentinel_src = str(uuid4())
    async with maker() as db:
        mid = await get_job(db, j3_id)
        assert mid.status == "running" and mid.lease_token == old_token and mid.cursor_us == 1_000_000
        exp_boundary = mid.lease_expires_at

        async def _uncommitted_chunk(s: AsyncSession) -> None:
            s.add(VideoSource(id=sentinel_src, name="RollbackCheck", source_type="rtsp", uri="rtsp://127.0.0.1:8554/x"))

        rejected = {}
        for name, coro in [
            ("renew_boundary", renew_lease(db, j3_id, old_token, lease_seconds=5, now=exp_boundary)),
            ("advance_expired", advance_cursor(db, j3_id, old_token, 2_000_000, work_fn=_uncommitted_chunk)),
            ("complete_expired", complete_job(db, j3_id, old_token, final_cursor_us=3_000_000)),
            ("fail_expired", fail_job(db, j3_id, old_token, "late_err")),
        ]:
            try:
                await coro
                rejected[name] = False
            except StaleLeaseError:
                rejected[name] = True
            assert rejected[name] is True, f"Expected StaleLeaseError for {name}"

        assert await db.get(VideoSource, sentinel_src) is None
        still_mid = await get_job(db, j3_id)
        assert still_mid.cursor_us == 1_000_000
        cov = await query_source_coverage(db, src_id, t0, t0 + timedelta(seconds=60))
        assert cov["recorded_seconds"] == 12.0
        assert cov["indexed_seconds"] == 0.0

    # Launch real CLI worker with explicit --fixture-smoke to reclaim & complete from cursor=1_000_000
    p2 = subprocess.run(
        [
            sys.executable,
            "-m",
            "backend.app.jobs.worker",
            "--fixture-smoke",
            "--worker-id",
            "proc-resumed",
            "--lease-seconds",
            "10",
            "--once",
        ],
        capture_output=True,
        text=True,
    )
    assert p2.returncode == 0, p2.stderr

    async with maker() as db:
        done = await get_job(db, j3_id)
        assert done.status == "completed" and done.attempt_count == 2 and done.cursor_us == 3_000_000
        done_attempts, done_cursor = done.attempt_count, done.cursor_us

        # 4. Repeated crash / lease-expiry exhaustion (max_attempts=2)
        j4 = await enqueue_index_job(db, r4_id, pipeline_version="crash-exhaust", max_attempts=2, now=t0)
        j4_id = j4.id
        c_a = await claim_next_job(db, "w-crash-1", lease_seconds=1, now=t0)
        assert c_a is not None and c_a.attempt_count == 1
        c_b = await claim_next_job(db, "w-crash-2", lease_seconds=1, now=t0 + timedelta(seconds=5))
        assert c_b is not None and c_b.attempt_count == 2
        assert await claim_next_job(db, "w-crash-3", lease_seconds=1, now=t0 + timedelta(seconds=10)) is None
        j4_exhausted = await get_job(db, j4_id)
        assert j4_exhausted.status == "failed" and j4_exhausted.error_code == "lease_attempts_exhausted"

        # 5. Cancellation check
        j_can = await enqueue_index_job(db, r4_id, pipeline_version="cancel-test", max_attempts=2)
        cancelled = await cancel_job(db, j_can.id)
        assert cancelled.status == "cancelled"

        total_jobs = (await db.execute(select(func.count()).select_from(IndexJob))).scalar_one()
        report["expiry_before_reclaim"] = {
            "rejected": rejected,
            "uncommitted_write_rolled_back": True,
            "resumed_attempt_count": done_attempts,
            "final_cursor_us": done_cursor,
            "incomplete_indexed_seconds": cov["indexed_seconds"],
        }
        report["crash_exhausted_status"] = j4_exhausted.status
        report["cancelled_status"] = cancelled.status
        report["total_jobs"] = total_jobs

    await eng.dispose()
    report["finished_utc"] = datetime.now(UTC).isoformat()
    return report


def main() -> None:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    db_url = os.environ["FRAMEFLUX_DATABASE_URL"]
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
    res = asyncio.run(_run_pg_checks(db_url))
    subprocess.run([sys.executable, "-m", "alembic", "downgrade", "a5f131caadad"], check=True)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
