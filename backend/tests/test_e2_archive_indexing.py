"""Tests for Milestone E.2 periodic archive segmentation, B.5 worker integration, and failure recovery."""
from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.database.models import (
    Base,
    CoverageInterval,
    IndexJob,
    Recording,
    VideoSource,
    VisualObservation,
    VisualSegment,
    VisualVectorV1,
)
from backend.app.jobs.repository import (
    StaleLeaseError,
    advance_cursor,
    claim_next_job,
    enqueue_index_job,
)
from backend.app.jobs.worker import IndexJobWorker
from backend.app.media.coverage import query_source_coverage
from backend.app.media.observations import ObservationCandidate, persist_recording_observations
from backend.app.memory.indexer import E2ArchiveIndexProcessor
from backend.app.memory.segmenter import build_segment_windows, sample_segment_frames
from backend.app.memory.semantic_encoder import EncoderMetadata

MARKER_MP4 = Path(".models/warehouse/timestamp_marker.mp4")


class _DeterministicTestEncoder:
    """Fast 512-dim L2-normalized dual encoder for SQLite/unit contract tests."""

    def __init__(self, *, fail_on_call: int | None = None) -> None:
        self._calls = 0
        self._fail_on_call = fail_on_call
        self._meta = EncoderMetadata(
            model_key="openclip-vit-b-32-laion2b_s34b_b79k",
            architecture="ViT-B-32",
            pretrained_id="laion2b_s34b_b79k",
            checkpoint_digest="ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6",
            dimension=512,
            preprocess_revision="open_clip==2.32.0:ViT-B-32:laion2b_s34b_b79k:val",
            tokenizer_revision="open_clip==2.32.0:ViT-B-32:bpe",
            normalization="l2",
            license_ref="MIT",
            backend="test_stub",
            precision="float32",
            input_resolution=(224, 224),
        )

    def model_metadata(self) -> EncoderMetadata:
        return self._meta

    def encode_images(self, images) -> np.ndarray:
        self._calls += 1
        if self._fail_on_call is not None and self._calls == self._fail_on_call:
            raise RuntimeError("Simulated encoder OOM/failure")
        out = []
        for img in images:
            arr = np.asarray(img, dtype=np.float32)
            # Encode mean RGB channels into first 3 dims + constant tail for deterministic unit vector
            v = np.zeros(512, dtype=np.float32)
            v[0] = float(arr[:, :, 0].mean()) + 1.0
            v[1] = float(arr[:, :, 1].mean()) + 1.0
            v[2] = float(arr[:, :, 2].mean()) + 1.0
            v[3] = 1.0
            v /= np.linalg.norm(v)
            out.append(v)
        return np.stack(out, axis=0)

    def encode_texts(self, texts) -> np.ndarray:
        v = np.zeros((len(texts), 512), dtype=np.float32)
        v[:, 0] = 1.0
        return v


def _run_async(coro):
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            return runner.run(coro)
    return asyncio.run(coro)


def _seed_marker_recording(tmp_path: Path) -> tuple[Path, Recording]:
    rec_dir = tmp_path / "recordings"
    rec_dir.mkdir(parents=True, exist_ok=True)
    if not MARKER_MP4.exists():
        pytest.skip("timestamp_marker.mp4 fixture not present")
    dest = rec_dir / "marker_10s.mp4"
    dest.write_bytes(MARKER_MP4.read_bytes())

    t0 = datetime(2026, 12, 21, 0, 0, 0, tzinfo=UTC)
    rec = Recording(
        id=str(uuid4()),
        source_id=str(uuid4()),
        epoch_id=str(uuid4()),
        storage_key="marker_10s.mp4",
        capture_start=t0,
        capture_end=t0 + timedelta(seconds=10),
        origin_pts_us=0,
        duration_us=10_000_000,
        clock_quality="declared_file_origin",
        codec="h264",
        width=640,
        height=360,
        fps=24.0,
        byte_size=dest.stat().st_size,
        status="ready",
    )
    return rec_dir, rec


def test_segment_windows_clip_final_short_segment(tmp_path: Path) -> None:
    t0 = datetime(2026, 12, 21, 0, 0, 0, tzinfo=UTC)
    rec = Recording(
        id="rec-12s",
        source_id="src-1",
        epoch_id="ep-1",
        storage_key="rec-12s.mp4",
        capture_start=t0,
        capture_end=t0 + timedelta(seconds=12),
        duration_us=12_000_000,
        clock_quality="declared_file_origin",
        status="ready",
    )
    wins = build_segment_windows(rec, index_version="e2-v1")
    assert [(w.start_offset_us, w.end_offset_us) for w in wins] == [
        (0, 5_000_000),
        (5_000_000, 10_000_000),
        (10_000_000, 12_000_000),
    ]
    assert wins[0].sample_offsets_us == (0, 2_500_000)
    assert wins[1].sample_offsets_us == (5_000_000, 7_500_000)
    # Final 2s segment (< 2.5s) still samples at 10.0s
    assert wins[2].sample_offsets_us == (10_000_000,)


def test_sequential_pyav_sampling_and_e2_worker_lifecycle(tmp_path: Path) -> None:
    rec_dir, rec = _seed_marker_recording(tmp_path)
    ev_dir = tmp_path / "evidence"
    db_path = tmp_path / "e2_test.db"

    samples = sample_segment_frames(
        rec_dir / rec.storage_key,
        [0, 2_500_000],
        origin_pts_us=0,
        window_start_us=0,
        window_end_us=5_000_000,
    )
    assert len(samples) == 2
    assert samples[0].actual_offset_us >= 0
    assert samples[1].actual_offset_us >= 2_500_000

    rec_id = rec.id
    src_id = rec.source_id
    t0 = rec.capture_start
    t_end = rec.capture_end

    async def _run() -> None:
        engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        async with session_maker() as db:
            db.add(VideoSource(id=rec.source_id, name="E2 Marker Cam", source_type="file", config_json={}))
            await db.flush()
            db.add(rec)
            db.add(
                CoverageInterval(
                    id=str(uuid4()),
                    source_id=rec.source_id,
                    epoch_id=rec.epoch_id,
                    kind="recorded",
                    start_at=rec.capture_start,
                    end_at=rec.capture_end,
                    status="available",
                    recording_id=rec.id,
                    canonical_key=f"rec:{rec.id}",
                )
            )
            await db.commit()

            # Verify D.4 commit=False rolls back cleanly on failure
            res_uncommitted = await persist_recording_observations(
                db,
                rec,
                [
                    ObservationCandidate(
                        offset_us=1_000_000,
                        kind="crop",
                        track_id="trk-1",
                        object_class="pallet",
                        confidence=0.9,
                        bbox_xyxy=(0.2, 0.2, 0.6, 0.6),
                        pipeline_version="d4-v1",
                    )
                ],
                recordings_dir=rec_dir,
                evidence_dir=ev_dir,
                apply_selection=False,
                commit=False,
            )
            assert len(res_uncommitted.inserted) == 1
            await db.rollback()
            assert (await db.scalar(select(func.count(VisualObservation.id)))) == 0

            rec_loaded = await db.get(Recording, rec_id)
            assert rec_loaded is not None

            # Now persist 1 valid D.4 crop in [0, 5s) so E.2 reuses it
            await persist_recording_observations(
                db,
                rec_loaded,
                [
                    ObservationCandidate(
                        offset_us=1_000_000,
                        kind="crop",
                        track_id="trk-1",
                        object_class="pallet",
                        confidence=0.9,
                        bbox_xyxy=(0.2, 0.2, 0.6, 0.6),
                        pipeline_version="d4-v1",
                    )
                ],
                recordings_dir=rec_dir,
                evidence_dir=ev_dir,
                apply_selection=False,
                commit=True,
            )

            # Enqueue twice -> idempotent single job
            j1 = await enqueue_index_job(db, rec.id, pipeline_version="e2-openclip-v1")
            j2 = await enqueue_index_job(db, rec.id, pipeline_version="e2-openclip-v1")
            assert j1.id == j2.id

        # 1. Encoder failure on 1st call -> job fails/retries, NO false indexed coverage
        failing_proc = E2ArchiveIndexProcessor(
            _DeterministicTestEncoder(fail_on_call=1),
            recordings_dir=rec_dir,
            evidence_dir=ev_dir,
            batch_size=4,
        )
        worker_fail = IndexJobWorker(
            processor=failing_proc,
            worker_id="w-fail",
            db_factory=session_maker,
            lease_seconds=10,
        )
        await worker_fail.run_once()

        async with session_maker() as db:
            job_after_fail = await db.get(IndexJob, j1.id)
            assert job_after_fail is not None
            assert job_after_fail.status == "pending"
            assert job_after_fail.cursor_us == 0
            assert (await db.scalar(select(func.count(VisualSegment.id)))) == 0
            assert (await db.scalar(select(func.count(VisualVectorV1.observation_id)))) == 0
            cov = await query_source_coverage(db, src_id, t0, t_end)
            assert cov["recorded_seconds"] == 10.0
            assert cov["indexed_seconds"] == 0.0
            # Make job immediately due for next claim
            await db.execute(
                text("UPDATE index_jobs SET available_at = :t"),
                {"t": (datetime.now(UTC) - timedelta(seconds=5)).replace(tzinfo=None)},
            )
            await db.commit()

        # 2. Stale lease rollback: claim, let lease expire, run process_chunk + advance_cursor -> StaleLeaseError
        good_proc = E2ArchiveIndexProcessor(
            _DeterministicTestEncoder(),
            recordings_dir=rec_dir,
            evidence_dir=ev_dir,
            batch_size=4,
        )
        async with session_maker() as db:
            claimed = await claim_next_job(db, "w-stale", lease_seconds=1)
            assert claimed is not None and claimed.lease_token is not None
            rec_fresh = await db.get(Recording, rec_id)
            assert rec_fresh is not None
            await asyncio.sleep(1.2)
            with pytest.raises(StaleLeaseError):
                next_cur = await good_proc.process_chunk(db, claimed, rec_fresh)
                assert next_cur is not None
                await advance_cursor(db, claimed.id, claimed.lease_token, next_cur, lease_seconds=10)

        async with session_maker() as db:
            assert (await db.scalar(select(func.count(VisualSegment.id)))) == 0
            assert (await db.scalar(select(func.count(VisualVectorV1.observation_id)))) == 0
            cov = await query_source_coverage(db, src_id, t0, t_end)
            assert cov["indexed_seconds"] == 0.0

        # 3. Normal worker run -> indexes all segments (2 x 5s windows = 4 scene obs + 1 D.4 crop = 5 vectors)
        worker_ok = IndexJobWorker(
            processor=good_proc,
            worker_id="w-ok",
            db_factory=session_maker,
            lease_seconds=15,
        )
        await worker_ok.run_once()

        async with session_maker() as db:
            done_job = await db.get(IndexJob, j1.id)
            assert done_job is not None
            assert done_job.status == "completed"
            assert done_job.cursor_us == 10_000_000
            assert (await db.scalar(select(func.count(VisualSegment.id)))) == 2
            assert (await db.scalar(select(func.count(VisualObservation.id)))) == 5
            assert (await db.scalar(select(func.count(VisualVectorV1.observation_id)))) == 5
            cov = await query_source_coverage(db, src_id, t0, t_end)
            assert cov["recorded_seconds"] == 10.0
            assert cov["indexed_seconds"] == 10.0

        await engine.dispose()

    _run_async(_run())
