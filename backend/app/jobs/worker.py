"""Durable IndexJob worker with lease renewal, cursor checkpointing, and CLI."""
from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from collections.abc import Callable
from typing import Protocol
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database import AsyncSessionLocal
from backend.app.database.models import IndexJob, Recording, VisualSegment
from backend.app.jobs.repository import (
    StaleLeaseError,
    advance_cursor,
    claim_next_job,
    complete_job,
    fail_job,
    renew_lease,
)

logger = logging.getLogger("frameflux.jobs.worker")


class IndexProcessor(Protocol):
    """Pluggable chunk processor for durable archive indexing jobs."""

    async def process_chunk(
        self,
        db: AsyncSession,
        job: IndexJob,
        recording: Recording,
    ) -> int | None:
        """Process one chunk starting at job.cursor_us.

        Return the next committed cursor_us, or None when the recording is complete.
        """


class FixtureIndexProcessor:
    """Deterministic chunked processor for B.5 smoke/tests without embedding or coverage writes."""

    def __init__(self, chunk_us: int = 1_000_000, step_delay_s: float = 0.0) -> None:
        self.chunk_us = max(1, chunk_us)
        self.step_delay_s = step_delay_s

    async def process_chunk(
        self,
        db: AsyncSession,
        job: IndexJob,
        recording: Recording,
    ) -> int | None:
        if self.step_delay_s > 0:
            await asyncio.sleep(self.step_delay_s)
        if job.cursor_us >= recording.duration_us:
            return None
        return min(recording.duration_us, job.cursor_us + self.chunk_us)


class IndexJobWorker:
    """Single-worker loop claiming, renewing, and checkpointing durable IndexJobs."""

    def __init__(
        self,
        *,
        processor: IndexProcessor | None = None,
        worker_id: str | None = None,
        db_factory: Callable[[], AsyncSession] = AsyncSessionLocal,
        lease_seconds: int = 30,
        poll_interval_s: float = 0.5,
        heartbeat_interval_s: float | None = None,
    ) -> None:
        if processor is None:
            raise ValueError(
                "IndexProcessor is required; pass FixtureIndexProcessor explicitly for B.5 smoke/tests"
            )
        self.worker_id = worker_id or f"worker-{uuid4().hex[:8]}"
        self.processor: IndexProcessor = processor
        self.db_factory = db_factory
        self.lease_seconds = lease_seconds
        self.poll_interval_s = poll_interval_s
        self.heartbeat_interval_s = (
            heartbeat_interval_s if heartbeat_interval_s is not None else max(0.25, lease_seconds / 3.0)
        )
        self._stop_event = asyncio.Event()

    def request_stop(self) -> None:
        """Signal the worker to stop cleanly after the current safe checkpoint."""
        self._stop_event.set()

    async def _run_chunk_with_heartbeat(
        self,
        db: AsyncSession,
        cur_job: IndexJob,
        rec: Recording,
        lease_token: str,
    ) -> int | None:
        """Execute process_chunk while renewing the lease periodically in a separate session."""
        job_id = cur_job.id
        chunk_task = asyncio.create_task(self.processor.process_chunk(db, cur_job, rec))
        lease_lost = False

        async def _heartbeat() -> None:
            nonlocal lease_lost
            while not chunk_task.done() and not self._stop_event.is_set():
                try:
                    await asyncio.wait_for(asyncio.shield(chunk_task), timeout=self.heartbeat_interval_s)
                    return
                except TimeoutError:
                    pass
                if chunk_task.done():
                    return
                try:
                    async with self.db_factory() as hb_db:
                        await renew_lease(hb_db, job_id, lease_token, lease_seconds=self.lease_seconds)
                except StaleLeaseError:
                    lease_lost = True
                    chunk_task.cancel()
                    return

        hb_task = asyncio.create_task(_heartbeat())
        try:
            result = await chunk_task
        except asyncio.CancelledError:
            if lease_lost:
                raise StaleLeaseError(f"Lease lost during chunk processing for job {job_id}") from None
            raise
        finally:
            if not hb_task.done():
                hb_task.cancel()
            await asyncio.gather(hb_task, return_exceptions=True)
        return result

    async def run_once(self) -> str | None:
        """Claim and execute at most one due job. Returns job_id if claimed, else None."""
        async with self.db_factory() as db:
            job = await claim_next_job(db, self.worker_id, lease_seconds=self.lease_seconds)
        if job is None:
            return None

        job_id = job.id
        lease_token = job.lease_token
        assert lease_token is not None

        try:
            while not self._stop_event.is_set():
                async with self.db_factory() as db:
                    cur_job = await db.get(IndexJob, job_id)
                    if cur_job is None or cur_job.status != "running" or cur_job.lease_token != lease_token:
                        raise StaleLeaseError(f"Lease lost for job {job_id}")
                    rec = await db.get(Recording, cur_job.recording_id)
                    if rec is None or rec.status != "ready":
                        await fail_job(
                            db,
                            job_id,
                            lease_token,
                            "recording_unavailable",
                            f"Recording {cur_job.recording_id} unavailable",
                        )
                        return job_id

                    next_cursor = await self._run_chunk_with_heartbeat(db, cur_job, rec, lease_token)
                    if next_cursor is None:
                        incomplete_rows = (
                            await db.execute(
                                select(VisualSegment.state, VisualSegment.error_code).where(
                                    VisualSegment.recording_id == cur_job.recording_id,
                                    VisualSegment.index_version == cur_job.pipeline_version,
                                    VisualSegment.state != "ready",
                                )
                            )
                        ).all()
                        if incomplete_rows:
                            reasons = sorted({code or state for state, code in incomplete_rows})
                            await complete_job(
                                db,
                                job_id,
                                lease_token,
                                final_cursor_us=cur_job.cursor_us,
                                status="completed_partial",
                                error_code="incomplete_segments",
                                error_message=f"{len(incomplete_rows)} incomplete segment(s): {', '.join(reasons)}",
                            )
                        else:
                            await complete_job(db, job_id, lease_token, final_cursor_us=cur_job.cursor_us)
                        return job_id

                    await advance_cursor(
                        db,
                        job_id,
                        lease_token,
                        next_cursor,
                        lease_seconds=self.lease_seconds,
                    )
        except StaleLeaseError:
            logger.warning("Worker %s lost lease for job %s; aborting cleanly", self.worker_id, job_id)
        except Exception as exc:
            logger.exception("Worker %s failed job %s", self.worker_id, job_id)
            try:
                async with self.db_factory() as db:
                    await fail_job(
                        db,
                        job_id,
                        lease_token,
                        type(exc).__name__,
                        str(exc),
                    )
            except StaleLeaseError:
                pass
        return job_id

    async def run_forever(self) -> None:
        """Poll for jobs until request_stop() is called."""
        while not self._stop_event.is_set():
            claimed = await self.run_once()
            if claimed is None and not self._stop_event.is_set():
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_interval_s)
                except TimeoutError:
                    pass


def main() -> None:
    parser = argparse.ArgumentParser(description="FrameFlux durable archive index worker")
    parser.add_argument("--worker-id", default=None)
    parser.add_argument("--lease-seconds", type=int, default=30)
    parser.add_argument("--poll-interval", type=float, default=0.5)
    parser.add_argument("--once", action="store_true", help="Process at most one job and exit")
    parser.add_argument(
        "--fixture-smoke",
        action="store_true",
        help="Explicitly opt into B.5 FixtureIndexProcessor for smoke testing",
    )
    parser.add_argument(
        "--e2-openclip",
        action="store_true",
        help="Run E.2 periodic archive indexing with the pinned local OpenCLIP encoder",
    )
    parser.add_argument("--cache-dir", default=".models/warehouse/e1/hf_cache")
    parser.add_argument("--batch-size", type=int, default=4)
    args = parser.parse_args()

    if not args.fixture_smoke and not args.e2_openclip:
        raise SystemExit(
            "Pass --e2-openclip for E.2 periodic archive indexing or --fixture-smoke for B.5 smoke testing."
        )

    if args.e2_openclip:
        from pathlib import Path

        from backend.app.memory.indexer import E2ArchiveIndexProcessor
        from backend.app.memory.semantic_encoder import load_semantic_encoder

        encoder = load_semantic_encoder(
            "openclip",
            device="cpu",
            local_files_only=True,
            cache_dir=Path(args.cache_dir),
        )
        processor: IndexProcessor = E2ArchiveIndexProcessor(encoder, batch_size=args.batch_size)
    else:
        processor = FixtureIndexProcessor()

    worker = IndexJobWorker(
        processor=processor,
        worker_id=args.worker_id,
        lease_seconds=args.lease_seconds,
        poll_interval_s=args.poll_interval,
    )

    async def _run() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, worker.request_stop)
            except NotImplementedError:
                pass
        if args.once:
            await worker.run_once()
        else:
            await worker.run_forever()

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(_run())


if __name__ == "__main__":
    main()
