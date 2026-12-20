"""Single-worker SQLite and API tests for B.5 durable IndexJob foundation."""
from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.database import Base, CoverageInterval, Recording, VideoSource
from backend.app.jobs import (
    FixtureIndexProcessor,
    IndexJobWorker,
    InvalidJobStateError,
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
from backend.app.main import app
from backend.app.media.coverage import query_source_coverage


def _setup_sqlite_maker(db_file: Path):
    eng = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
    maker = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
    return eng, maker


async def _seed_recording(maker, *, duration_us: int = 4_000_000, status: str = "ready") -> tuple[str, str]:
    src_id = str(uuid4())
    rec_id = str(uuid4())
    ep_id = str(uuid4())
    t0 = datetime(2026, 12, 18, 10, 0, 0, tzinfo=UTC)
    async with maker() as db:
        db.add(VideoSource(id=src_id, name="Cam", source_type="rtsp", uri="rtsp://127.0.0.1:8554/warehouse-test"))
        db.add(
            Recording(
                id=rec_id,
                source_id=src_id,
                epoch_id=ep_id,
                storage_key=f"{src_id}/{ep_id}/000000.mp4",
                capture_start=t0,
                capture_end=t0 + timedelta(microseconds=duration_us),
                duration_us=duration_us,
                status=status,
            )
        )
        db.add(
            CoverageInterval(
                id=str(uuid4()),
                source_id=src_id,
                epoch_id=ep_id,
                kind="recorded",
                start_at=t0,
                end_at=t0 + timedelta(microseconds=duration_us),
                status="available" if status == "ready" else "gap",
                recording_id=rec_id,
                canonical_key=f"rec:{rec_id}",
            )
        )
        await db.commit()
    return src_id, rec_id


def test_expiry_before_reclaim_rollback_and_crash_exhaustion(tmp_path: Path) -> None:
    db_file = tmp_path / "jobs.db"

    async def _run() -> None:
        eng, maker = _setup_sqlite_maker(db_file)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        _, rec_id = await _seed_recording(maker)
        _, rec_writing = await _seed_recording(maker, status="writing")

        async with maker() as db:
            with pytest.raises(InvalidJobStateError):
                await enqueue_index_job(db, rec_writing)

            t0 = datetime(2026, 12, 18, 10, 5, 0, tzinfo=UTC)
            j1 = await enqueue_index_job(db, rec_id, pipeline_version="warehouse-v1", max_attempts=2, now=t0)
            j2 = await enqueue_index_job(db, rec_id, pipeline_version="warehouse-v1", max_attempts=2, now=t0)
            assert j1.id == j2.id
            assert j1.idempotency_key == f"{rec_id}:warehouse-v1"

            claimed1 = await claim_next_job(db, "worker-a", lease_seconds=10, now=t0)
            assert claimed1 is not None
            assert claimed1.attempt_count == 1
            claimed1_id = claimed1.id
            old_token = claimed1.lease_token
            assert old_token is not None

            await renew_lease(db, claimed1_id, old_token, lease_seconds=10, now=t0 + timedelta(seconds=2))
            await advance_cursor(
                db, claimed1_id, old_token, 1_500_000, lease_seconds=10, now=t0 + timedelta(seconds=3)
            )
            # Lease expires at exact boundary t_exp = t0 + 13s BEFORE any second claim!
            t_exp = t0 + timedelta(seconds=13)

            # Uncommitted chunk write must roll back when lease has expired before reclaim
            sentinel_id = str(uuid4())

            async def _uncommitted_chunk(s: AsyncSession) -> None:
                s.add(VideoSource(id=sentinel_id, name="Uncommitted", source_type="rtsp", uri="rtsp://127.0.0.1:8554/x"))

            with pytest.raises(StaleLeaseError):
                await renew_lease(db, claimed1_id, old_token, lease_seconds=10, now=t_exp)
            with pytest.raises(StaleLeaseError):
                await advance_cursor(
                    db, claimed1_id, old_token, 2_000_000, work_fn=_uncommitted_chunk, lease_seconds=10, now=t_exp
                )
            with pytest.raises(StaleLeaseError):
                await complete_job(db, claimed1_id, old_token, now=t_exp)
            with pytest.raises(StaleLeaseError):
                await fail_job(db, claimed1_id, old_token, "err", now=t_exp)

            assert await db.get(VideoSource, sentinel_id) is None
            persisted = await get_job(db, claimed1_id)
            assert persisted.cursor_us == 1_500_000
            assert persisted.lease_token == old_token  # still not reclaimed yet!

            # Worker-b reclaims at t0+20s (attempt 2 of max_attempts=2)
            reclaimed = await claim_next_job(db, "worker-b", lease_seconds=10, now=t0 + timedelta(seconds=20))
            assert reclaimed is not None
            assert reclaimed.id == claimed1_id
            assert reclaimed.attempt_count == 2
            assert reclaimed.cursor_us == 1_500_000
            reclaimed_token = reclaimed.lease_token
            assert reclaimed_token != old_token

            # Simulate worker-b also crashing & its lease expiring at t0+35s -> exhausted!
            assert await claim_next_job(db, "worker-c", lease_seconds=10, now=t0 + timedelta(seconds=35)) is None
            exhausted = await get_job(db, claimed1_id)
            assert exhausted.status == "failed"
            assert exhausted.error_code == "lease_attempts_exhausted"
            assert exhausted.attempt_count == 2

            # Separate job for retry backoff + cancellation check
            await enqueue_index_job(db, rec_id, pipeline_version="warehouse-v2", max_attempts=3, now=t0)
            c_claim = await claim_next_job(db, "worker-a", lease_seconds=10, now=t0)
            assert c_claim is not None
            retried = await fail_job(db, c_claim.id, c_claim.lease_token, "transient", now=t0)
            assert retried.status == "pending"
            assert await claim_next_job(db, "worker-a", now=t0) is None

            c_claim2 = await claim_next_job(db, "worker-a", lease_seconds=10, now=t0 + timedelta(seconds=10))
            assert c_claim2 is not None
            c_claim2_id = c_claim2.id
            c_claim2_token = c_claim2.lease_token
            cancelled = await cancel_job(db, c_claim2_id)
            assert cancelled.status == "cancelled"
            assert (await cancel_job(db, c_claim2_id)).status == "cancelled"
            with pytest.raises(StaleLeaseError):
                await advance_cursor(db, c_claim2_id, c_claim2_token, 500_000, now=t0 + timedelta(seconds=11))

        await eng.dispose()

    asyncio.run(_run())


def test_worker_requires_explicit_processor_and_heartbeat_renews_long_chunk(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="IndexProcessor is required"):
        IndexJobWorker()

    # CLI refuses to run silently without --fixture-smoke
    cli_res = subprocess.run(
        [sys.executable, "-m", "backend.app.jobs.worker", "--once"],
        capture_output=True,
        text=True,
    )
    assert cli_res.returncode != 0
    assert "fixture-smoke" in cli_res.stderr

    db_file = tmp_path / "worker_hb.db"

    async def _run() -> None:
        eng, maker = _setup_sqlite_maker(db_file)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        src_id, rec_id = await _seed_recording(maker, duration_us=2_000_000)
        async with maker() as db:
            job = await enqueue_index_job(db, rec_id, pipeline_version="warehouse-v1")

        # Long chunk (1.3s) with 1s lease survives via 0.3s heartbeat renewal!
        w_hb = IndexJobWorker(
            worker_id="w-hb",
            processor=FixtureIndexProcessor(chunk_us=2_000_000, step_delay_s=1.3),
            db_factory=maker,
            lease_seconds=1,
            heartbeat_interval_s=0.3,
        )
        await w_hb.run_once()

        t_win_start = datetime(2026, 12, 18, 10, 0, 0, tzinfo=UTC)
        t_win_end = t_win_start + timedelta(seconds=10)
        async with maker() as db:
            done = await get_job(db, job.id)
            assert done.status == "completed"
            assert done.cursor_us == 2_000_000
            # Fixture processor never marks footage as indexed in B.4 coverage
            cov = await query_source_coverage(db, src_id, t_win_start, t_win_end)
            assert cov["recorded_seconds"] == 2.0
            assert cov["indexed_seconds"] == 0.0

        await eng.dispose()

    asyncio.run(_run())


def test_index_job_api_routes() -> None:
    with TestClient(app) as client:
        assert client.post(f"/api/v1/recordings/{uuid4()}/index", json={}).status_code == 404
        assert client.get(f"/api/v1/index-jobs/{uuid4()}").status_code == 404

        async def _seed() -> tuple[str, str]:
            from backend.app.database import AsyncSessionLocal

            src_id = str(uuid4())
            rec_id = str(uuid4())
            t0 = datetime(2026, 12, 18, 11, 0, 0, tzinfo=UTC)
            async with AsyncSessionLocal() as db:
                db.add(VideoSource(id=src_id, name="API Cam", source_type="rtsp", uri="rtsp://127.0.0.1:8554/warehouse-test"))
                db.add(
                    Recording(
                        id=rec_id,
                        source_id=src_id,
                        epoch_id=str(uuid4()),
                        storage_key=f"{src_id}/ep/0.mp4",
                        capture_start=t0,
                        capture_end=t0 + timedelta(seconds=5),
                        duration_us=5_000_000,
                        status="ready",
                    )
                )
                await db.commit()
            return src_id, rec_id

        src_id, rec_id = asyncio.run(_seed())
        r1 = client.post(f"/api/v1/recordings/{rec_id}/index", json={"pipeline_version": "warehouse-v1"})
        assert r1.status_code == 202, r1.text
        r2 = client.post(f"/api/v1/recordings/{rec_id}/index", json={"pipeline_version": "warehouse-v1"})
        assert r2.status_code == 202
        assert r1.json()["job_id"] == r2.json()["job_id"]

        jid = r1.json()["job_id"]
        g = client.get(f"/api/v1/index-jobs/{jid}")
        assert g.status_code == 200
        assert g.json()["status"] == "pending"

        c = client.post(f"/api/v1/index-jobs/{jid}/cancel")
        assert c.status_code == 200
        assert c.json()["status"] == "cancelled"
        assert client.delete(f"/api/v1/sources/{src_id}").status_code == 204
