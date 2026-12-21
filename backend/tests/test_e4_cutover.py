"""Tests for Milestone E.4 / OP.5 resumable backfill, version isolation, and atomic cutover/rollback."""
from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.database.models import (
    Base,
    CoverageInterval,
    IndexCutoverAudit,
    IndexJob,
    Recording,
    VideoSource,
    VisualObservation,
    VisualSegment,
    VisualVectorV1,
)
from backend.app.jobs.worker import IndexJobWorker
from backend.app.media.coverage import query_source_coverage
from backend.app.memory.cutover import (
    CutoverError,
    StaleCutoverError,
    activate_index_version,
    check_candidate_readiness,
    pin_active_index_version,
    plan_or_run_backfill,
    register_index_version,
    rollback_index_version,
)
from backend.app.memory.indexer import E2ArchiveIndexProcessor
from backend.app.memory.semantic_encoder import EncoderMetadata

MARKER_MP4 = Path(".models/warehouse/timestamp_marker.mp4")


class _StubEncoder:
    def __init__(self) -> None:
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
        out = []
        for img in images:
            arr = np.asarray(img, dtype=np.float32)
            v = np.zeros(512, dtype=np.float32)
            v[0] = float(arr[:, :, 0].mean()) + 1.0
            v[1] = float(arr[:, :, 1].mean()) + 1.0
            v[2] = float(arr[:, :, 2].mean()) + 1.0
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


def test_backfill_dry_run_partial_rejection_cutover_and_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not MARKER_MP4.exists():
        pytest.skip("timestamp_marker.mp4 fixture not present")

    rec_dir = tmp_path / "recordings"
    rec_dir.mkdir(parents=True, exist_ok=True)
    (rec_dir / "marker_10s.mp4").write_bytes(MARKER_MP4.read_bytes())
    db_path = tmp_path / "e4_test.db"

    t0 = datetime(2026, 12, 21, 10, 0, 0, tzinfo=UTC)
    src_id = str(uuid4())
    rec_id = str(uuid4())
    missing_rec_id = str(uuid4())
    enc = _StubEncoder()
    meta = enc.model_metadata()

    async def _run() -> None:
        engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sm = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        async with sm() as db:
            db.add(VideoSource(id=src_id, name="E4 Cam", source_type="file", config_json={}))
            await db.flush()
            db.add_all(
                [
                    Recording(
                        id=rec_id,
                        source_id=src_id,
                        epoch_id="ep-1",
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
                        byte_size=100,
                        status="ready",
                    ),
                    Recording(
                        id=missing_rec_id,
                        source_id=src_id,
                        epoch_id="ep-2",
                        storage_key="missing_file.mp4",
                        capture_start=t0 + timedelta(seconds=20),
                        capture_end=t0 + timedelta(seconds=30),
                        origin_pts_us=0,
                        duration_us=10_000_000,
                        clock_quality="declared_file_origin",
                        status="ready",
                    ),
                ]
            )
            await db.flush()
            db.add(
                CoverageInterval(
                    id=str(uuid4()),
                    source_id=src_id,
                    epoch_id="ep-1",
                    kind="recorded",
                    start_at=t0,
                    end_at=t0 + timedelta(seconds=10),
                    status="available",
                    recording_id=rec_id,
                    canonical_key=f"rec:{rec_id}",
                )
            )
            await db.commit()

            # Register active v1 and candidate v2
            await register_index_version(
                db,
                index_version="e4-v1",
                meta=meta,
                sampling_config={"window_us": 5_000_000, "offsets_us": [0, 2_500_000]},
                make_active=True,
            )
            await register_index_version(
                db,
                index_version="e4-v2",
                meta=meta,
                sampling_config={"window_us": 5_000_000, "offsets_us": [0, 1_500_000, 3_000_000]},
                make_active=False,
            )

            # Dry-run backfill touches nothing
            dry = await plan_or_run_backfill(
                db, index_version="e4-v1", source_ids=[src_id], recordings_dir=rec_dir, dry_run=True
            )
            assert len(dry["selected"]) == 1
            assert len(dry["missing_media"]) == 1
            assert dry["enqueued_job_ids"] == []
            assert (await db.scalar(select(func.count(IndexJob.id)))) == 0

            # Enqueue v1 twice -> deduplicates
            run1 = await plan_or_run_backfill(
                db, index_version="e4-v1", source_ids=[src_id], recordings_dir=rec_dir, dry_run=False
            )
            run2 = await plan_or_run_backfill(
                db, index_version="e4-v1", source_ids=[src_id], recordings_dir=rec_dir, dry_run=False
            )
            assert run1["enqueued_job_ids"] == run2["enqueued_job_ids"]
            assert (await db.scalar(select(func.count(IndexJob.id)))) == 1

        # Index v1
        proc_v1 = E2ArchiveIndexProcessor(enc, recordings_dir=rec_dir, batch_size=4)
        w1 = IndexJobWorker(processor=proc_v1, worker_id="w-v1", db_factory=sm, lease_seconds=15)
        await w1.run_once()

        # Enqueue and index v2 (denser sampling: 3 offsets per 5s window -> 6 vectors)
        async with sm() as db:
            await plan_or_run_backfill(
                db, index_version="e4-v2", source_ids=[src_id], recordings_dir=rec_dir, dry_run=False
            )
            # Before v2 runs, active coverage is still v1 (10s), candidate v2 is 0s
            cov_active_before = await query_source_coverage(db, src_id, t0, t0 + timedelta(seconds=10))
            cov_v2_before = await query_source_coverage(
                db, src_id, t0, t0 + timedelta(seconds=10), index_version="e4-v2"
            )
            assert cov_active_before["indexed_seconds"] == 10.0
            assert cov_v2_before["indexed_seconds"] == 0.0

        proc_v2 = E2ArchiveIndexProcessor(
            enc,
            recordings_dir=rec_dir,
            sample_offsets_in_window_us=(0, 1_500_000, 3_000_000),
            batch_size=4,
        )
        w2 = IndexJobWorker(processor=proc_v2, worker_id="w-v2", db_factory=sm, lease_seconds=15)
        await w2.run_once()

        async with sm() as db:
            # Both versions coexist without overwriting
            v1_segs = await db.scalar(select(func.count(VisualSegment.id)).where(VisualSegment.index_version == "e4-v1"))
            v2_segs = await db.scalar(select(func.count(VisualSegment.id)).where(VisualSegment.index_version == "e4-v2"))
            assert v1_segs == 2 and v2_segs == 2
            assert (await db.scalar(select(func.count(VisualObservation.id)))) == 10
            assert (await db.scalar(select(func.count(VisualVectorV1.observation_id)))) == 10

            # Stale expected_active_version rejected
            with pytest.raises(StaleCutoverError):
                await activate_index_version(db, target_version="e4-v2", expected_active_version="wrong-ver")

            # Activate v2 atomically
            act = await activate_index_version(
                db, target_version="e4-v2", expected_active_version="e4-v1", source_ids=[src_id], reason="test_cutover"
            )
            assert act.status == "active" and act.previous_version == "e4-v1"
            pinned = await pin_active_index_version(db)
            assert pinned.index_version == "e4-v2"

            # Roll back to v1 and verify v1 restored
            rb = await rollback_index_version(db, expected_active_version="e4-v2", reason="test_rollback")
            assert rb.index_version == "e4-v1" and rb.status == "active"
            assert (await pin_active_index_version(db)).index_version == "e4-v1"
            assert (await db.scalar(select(func.count(IndexCutoverAudit.id)))) == 2

            # Partial candidate job must be rejected by activation check
            await register_index_version(
                db,
                index_version="e4-bad",
                meta=meta,
                sampling_config={"window_us": 5_000_000, "offsets_us": [0, 2_500_000]},
                make_active=False,
            )
            await plan_or_run_backfill(
                db, index_version="e4-bad", source_ids=[src_id], recordings_dir=rec_dir, dry_run=False
            )

        from backend.app.memory import indexer as indexer_mod

        orig_sampler = indexer_mod.sample_segment_frames
        monkeypatch.setattr(
            indexer_mod,
            "sample_segment_frames",
            lambda p, offs, **kw: [] if kw.get("window_start_us", 0) == 0 else orig_sampler(p, offs, **kw),
        )
        w_bad = IndexJobWorker(processor=proc_v1, worker_id="w-bad", db_factory=sm, lease_seconds=15)
        await w_bad.run_once()

        async with sm() as db:
            chk = await check_candidate_readiness(db, index_version="e4-bad", source_ids=[src_id])
            assert chk["ready"] is False
            assert len(chk["partial_jobs"]) == 1
            with pytest.raises(CutoverError, match="completed_partial"):
                await activate_index_version(db, target_version="e4-bad", source_ids=[src_id])

        await engine.dispose()

    _run_async(_run())
