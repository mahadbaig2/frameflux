"""Single-worker SQLite and API tests for B.5 durable IndexJob foundation."""
from __future__ import annotations

import asyncio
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


def test_enqueue_idempotency_lease_fencing_retry_and_cancel(tmp_path: Path) -> None:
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

            # Lease expires at t0+13s; worker-b reclaims at t0+20s
            reclaimed = await claim_next_job(db, "worker-b", lease_seconds=10, now=t0 + timedelta(seconds=20))
            assert reclaimed is not None
            assert reclaimed.id == claimed1_id
            assert reclaimed.attempt_count == 2
            assert reclaimed.cursor_us == 1_500_000
            reclaimed_id = reclaimed.id
            reclaimed_token = reclaimed.lease_token
            assert reclaimed_token != old_token

            # Former owner worker-a is fenced out on all mutations
            with pytest.raises(StaleLeaseError):
                await renew_lease(db, claimed1_id, old_token)
            with pytest.raises(StaleLeaseError):
                await advance_cursor(db, claimed1_id, old_token, 2_000_000)
            with pytest.raises(StaleLeaseError):
                await complete_job(db, claimed1_id, old_token)
            with pytest.raises(StaleLeaseError):
                await fail_job(db, claimed1_id, old_token, "err")

            # Attempt 2 of max_attempts=2 fails -> terminal 'failed'
            failed = await fail_job(
                db, reclaimed_id, reclaimed_token, "boom", "simulated error", now=t0 + timedelta(seconds=21)
            )
            assert failed.status == "failed"
            assert failed.error_code == "boom"

            # Separate job for cancellation + retry backoff check
            await enqueue_index_job(db, rec_id, pipeline_version="warehouse-v2", max_attempts=3, now=t0)
            c_claim = await claim_next_job(db, "worker-a", lease_seconds=10, now=t0)
            assert c_claim is not None
            # Fail once -> pending with backoff (not failed)
            retried = await fail_job(db, c_claim.id, c_claim.lease_token, "transient", now=t0)
            assert retried.status == "pending"
            assert await claim_next_job(db, "worker-a", now=t0) is None  # not due yet

            # Claim when due, then cancel
            c_claim2 = await claim_next_job(db, "worker-a", lease_seconds=10, now=t0 + timedelta(seconds=10))
            assert c_claim2 is not None
            c_claim2_id = c_claim2.id
            c_claim2_token = c_claim2.lease_token
            cancelled = await cancel_job(db, c_claim2_id)
            assert cancelled.status == "cancelled"
            # Idempotent cancel
            cancelled2 = await cancel_job(db, c_claim2_id)
            assert cancelled2.status == "cancelled"
            with pytest.raises(StaleLeaseError):
                await advance_cursor(db, c_claim2_id, c_claim2_token, 500_000)

        await eng.dispose()

    asyncio.run(_run())


def test_worker_resume_and_incomplete_job_never_marks_coverage_indexed(tmp_path: Path) -> None:
    db_file = tmp_path / "worker_resume.db"

    async def _run() -> None:
        eng, maker = _setup_sqlite_maker(db_file)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        src_id, rec_id = await _seed_recording(maker, duration_us=3_000_000)
        async with maker() as db:
            job = await enqueue_index_job(db, rec_id, pipeline_version="warehouse-v1")

        # Processor stops worker after 2nd chunk (cursor=2_000_000) to simulate process exit
        w1_holder: list[IndexJobWorker] = []

        class _ChunkThenStop(FixtureIndexProcessor):
            async def process_chunk(self, db, j, rec):
                nxt = await super().process_chunk(db, j, rec)
                if j.cursor_us == 1_000_000:
                    w1_holder[0].request_stop()
                return nxt

        w1 = IndexJobWorker(
            worker_id="w1",
            processor=_ChunkThenStop(chunk_us=1_000_000),
            db_factory=maker,
            lease_seconds=1,
        )
        w1_holder.append(w1)
        await w1.run_once()

        t_win_start = datetime(2026, 12, 18, 10, 0, 0, tzinfo=UTC)
        t_win_end = t_win_start + timedelta(seconds=10)
        async with maker() as db:
            mid = await db.get(type(job), job.id)
            assert mid is not None
            assert mid.status == "running"
            assert mid.cursor_us == 2_000_000
            # Incomplete job MUST NOT mark footage as indexed in B.4 coverage!
            cov = await query_source_coverage(db, src_id, t_win_start, t_win_end)
            assert cov["recorded_seconds"] == 3.0
            assert cov["indexed_seconds"] == 0.0

        # Wait past 1s lease expiry, then w2 reclaims and completes from cursor=2_000_000
        await asyncio.sleep(1.1)
        w2 = IndexJobWorker(
            worker_id="w2",
            processor=FixtureIndexProcessor(chunk_us=1_000_000),
            db_factory=maker,
            lease_seconds=10,
        )
        await w2.run_once()

        async with maker() as db:
            done = await db.get(type(job), job.id)
            assert done is not None
            assert done.status == "completed"
            assert done.cursor_us == 3_000_000
            cov2 = await query_source_coverage(db, src_id, t_win_start, t_win_end)
            assert cov2["indexed_seconds"] == 0.0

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
