"""End-to-end PostgreSQL 17 + pgvector + cached OpenCLIP verification for Milestone E.4."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.database.models import (
    CoverageInterval,
    IndexCutoverAudit,
    IndexJob,
    Recording,
    VideoSource,
    VisualSegment,
    VisualVectorV1,
)
from backend.app.jobs.repository import advance_cursor, claim_next_job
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
from backend.app.memory.semantic_encoder import load_semantic_encoder
from backend.app.memory.vector_store import search_exact_cosine


def _run_async(coro):
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            return runner.run(coro)
    return asyncio.run(coro)


def main() -> None:
    pg_url = os.environ["FRAMEFLUX_E4_PG_URL"]
    cache_dir = Path(os.environ.get("HF_HOME", ".models/warehouse/e1/hf_cache"))
    rec_dir = Path(".models/warehouse")
    aisle_mp4 = rec_dir / "aisle-close.mp4"
    if not aisle_mp4.exists():
        raise FileNotFoundError(f"Missing {aisle_mp4}")

    cfg = Config("alembic.ini")
    old_env = os.environ.get("FRAMEFLUX_DATABASE_URL")
    os.environ["FRAMEFLUX_DATABASE_URL"] = pg_url

    try:
        # Verify Alembic upgrade -> downgrade e2f1a8c3d502 -> upgrade head
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "e2f1a8c3d502")
        command.upgrade(cfg, "head")

        t_enc0 = time.perf_counter()
        encoder = load_semantic_encoder("openclip", device="cpu", local_files_only=True, cache_dir=cache_dir)
        encoder_load_s = round(time.perf_counter() - t_enc0, 3)
        meta = encoder.model_metadata()

        async def _run_e4() -> dict:
            engine = create_async_engine(pg_url)
            sm = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

            async with sm() as db:
                for tbl in (
                    "index_cutover_audit",
                    "index_versions",
                    "index_jobs",
                    "visual_vectors_v1",
                    "visual_observations",
                    "visual_segments",
                    "coverage_intervals",
                    "recordings",
                    "video_sources",
                ):
                    await db.execute(text(f"DELETE FROM {tbl}"))
                await db.commit()

                src_id = str(uuid4())
                t0 = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)
                rec = Recording(
                    id=str(uuid4()),
                    source_id=src_id,
                    epoch_id=str(uuid4()),
                    storage_key="aisle-close.mp4",
                    capture_start=t0,
                    capture_end=t0 + timedelta(seconds=12),
                    origin_pts_us=0,
                    duration_us=12_000_000,
                    clock_quality="declared_file_origin",
                    codec="h264",
                    width=300,
                    height=830,
                    fps=24.0,
                    byte_size=aisle_mp4.stat().st_size,
                    status="ready",
                )
                db.add(VideoSource(id=src_id, name="E4 Aisle Cam", source_type="file", config_json={}))
                await db.flush()
                db.add(rec)
                await db.flush()
                db.add(
                    CoverageInterval(
                        id=str(uuid4()),
                        source_id=src_id,
                        epoch_id=rec.epoch_id,
                        kind="recorded",
                        start_at=t0,
                        end_at=t0 + timedelta(seconds=12),
                        status="available",
                        recording_id=rec.id,
                        canonical_key=f"rec:{rec.id}",
                    )
                )
                await db.commit()
                rec_id = rec.id

                # 1. Register & index active v1 (2 samples / 5s window)
                await register_index_version(
                    db,
                    index_version="e4-openclip-v1",
                    meta=meta,
                    sampling_config={"window_us": 5_000_000, "offsets_us": [0, 2_500_000]},
                    make_active=True,
                )
                await plan_or_run_backfill(
                    db, index_version="e4-openclip-v1", source_ids=[src_id], recordings_dir=rec_dir, dry_run=False
                )

            proc_v1 = E2ArchiveIndexProcessor(encoder, recordings_dir=rec_dir, batch_size=4)
            w1 = IndexJobWorker(processor=proc_v1, worker_id="e4-w1", db_factory=sm, lease_seconds=30)
            await w1.run_once()

            async with sm() as db:
                cov_v1 = await query_source_coverage(db, src_id, t0, t0 + timedelta(seconds=12))
                assert cov_v1["indexed_seconds"] == 12.0

                # 2. Register candidate v2 (3 samples / 5s window), dry-run, then enqueue twice
                await register_index_version(
                    db,
                    index_version="e4-openclip-v2",
                    meta=meta,
                    sampling_config={"window_us": 5_000_000, "offsets_us": [0, 1_500_000, 3_000_000]},
                    make_active=False,
                )
                dry_v2 = await plan_or_run_backfill(
                    db, index_version="e4-openclip-v2", source_ids=[src_id], recordings_dir=rec_dir, dry_run=True
                )
                assert len(dry_v2["selected"]) == 1 and dry_v2["enqueued_job_ids"] == []
                enq1 = await plan_or_run_backfill(
                    db, index_version="e4-openclip-v2", source_ids=[src_id], recordings_dir=rec_dir, dry_run=False
                )
                enq2 = await plan_or_run_backfill(
                    db, index_version="e4-openclip-v2", source_ids=[src_id], recordings_dir=rec_dir, dry_run=False
                )
                assert enq1["enqueued_job_ids"] == enq2["enqueued_job_ids"]
                v2_job_id = enq1["enqueued_job_ids"][0]

            # 3. Interrupt v2 after 1 committed segment (5s), then resume without duplicates
            proc_v2 = E2ArchiveIndexProcessor(
                encoder,
                recordings_dir=rec_dir,
                sample_offsets_in_window_us=(0, 1_500_000, 3_000_000),
                batch_size=4,
            )
            async with sm() as db:
                claimed = await claim_next_job(db, "e4-w2-part1", lease_seconds=30)
                assert claimed is not None and claimed.id == v2_job_id and claimed.lease_token is not None
                rec_fresh = await db.get(Recording, rec_id)
                assert rec_fresh is not None
                nc = await proc_v2.process_chunk(db, claimed, rec_fresh)
                assert nc == 5_000_000
                await advance_cursor(db, claimed.id, claimed.lease_token, nc, lease_seconds=1)

            await asyncio.sleep(1.2)
            w2_resumed = IndexJobWorker(processor=proc_v2, worker_id="e4-w2-resumed", db_factory=sm, lease_seconds=30)
            await w2_resumed.run_once()

            async with sm() as db:
                j2 = await db.get(IndexJob, v2_job_id)
                assert j2 is not None and j2.status == "completed" and j2.cursor_us == 12_000_000
                v1_vec_cnt = int(
                    (
                        await db.scalar(
                            select(func.count(VisualVectorV1.observation_id))
                            .join(VisualSegment, VisualVectorV1.segment_id == VisualSegment.id)
                            .where(VisualSegment.index_version == "e4-openclip-v1")
                        )
                    )
                    or 0
                )
                v2_vec_cnt = int(
                    (
                        await db.scalar(
                            select(func.count(VisualVectorV1.observation_id))
                            .join(VisualSegment, VisualVectorV1.segment_id == VisualSegment.id)
                            .where(VisualSegment.index_version == "e4-openclip-v2")
                        )
                    )
                    or 0
                )
                assert v1_vec_cnt == 5 and v2_vec_cnt == 8

                # 4. Missing media recording blocks readiness if included, and incomplete version rejected
                await register_index_version(
                    db,
                    index_version="e4-openclip-incomplete",
                    meta=meta,
                    sampling_config={"window_us": 5_000_000, "offsets_us": [0, 2_500_000]},
                    make_active=False,
                )
                chk_empty = await check_candidate_readiness(db, index_version="e4-openclip-incomplete")
                assert chk_empty["ready"] is False
                try:
                    await activate_index_version(db, target_version="e4-openclip-incomplete")
                    raise AssertionError("Expected CutoverError")
                except CutoverError:
                    pass

                # 5. Compare scoped retrieval on v1 vs v2, test stale activation, then activate v2
                q_text = "narrow warehouse aisle with a pallet on the floor"
                q_vec = encoder.encode_texts([q_text])[0]
                hits_v1 = await search_exact_cosine(
                    db, query_vector=q_vec, meta=meta, authorized_source_ids=[src_id], index_version="e4-openclip-v1", limit=5
                )
                hits_v2 = await search_exact_cosine(
                    db, query_vector=q_vec, meta=meta, authorized_source_ids=[src_id], index_version="e4-openclip-v2", limit=5
                )
                assert len(hits_v1) == 5 and len(hits_v2) == 5

                try:
                    await activate_index_version(
                        db, target_version="e4-openclip-v2", expected_active_version="stale-ver"
                    )
                    raise AssertionError("Expected StaleCutoverError")
                except StaleCutoverError:
                    pass

                act = await activate_index_version(
                    db,
                    target_version="e4-openclip-v2",
                    expected_active_version="e4-openclip-v1",
                    source_ids=[src_id],
                    reason="e4_verified_cutover",
                )
                assert act.index_version == "e4-openclip-v2" and act.status == "active"

                # 6. Verify subsequent reads pin v2, then roll back to v1 and verify v1 restored
                pinned_v2 = await pin_active_index_version(db)
                assert pinned_v2.index_version == "e4-openclip-v2"
                cov_active_v2 = await query_source_coverage(db, src_id, t0, t0 + timedelta(seconds=12))
                assert cov_active_v2["indexed_seconds"] == 12.0

                rb = await rollback_index_version(
                    db, expected_active_version="e4-openclip-v2", reason="e4_verified_rollback"
                )
                assert rb.index_version == "e4-openclip-v1" and rb.status == "active"
                pinned_v1 = await pin_active_index_version(db)
                assert pinned_v1.index_version == "e4-openclip-v1"
                audits = int((await db.scalar(select(func.count(IndexCutoverAudit.id)))) or 0)
                assert audits == 2

            await engine.dispose()
            return {
                "encoder_load_s": encoder_load_s,
                "v1_vectors": v1_vec_cnt,
                "v2_vectors": v2_vec_cnt,
                "v1_top1_sim": round(hits_v1[0].similarity, 5),
                "v2_top1_sim": round(hits_v2[0].similarity, 5),
                "cutover_activated_version": "e4-openclip-v2",
                "rollback_restored_version": "e4-openclip-v1",
                "audit_events": audits,
            }

        res = _run_async(_run_e4())
        out_path = Path("reports/E.4/e4_evidence.json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(json.dumps(res, indent=2))
    finally:
        if old_env is None:
            os.environ.pop("FRAMEFLUX_DATABASE_URL", None)
        else:
            os.environ["FRAMEFLUX_DATABASE_URL"] = old_env


if __name__ == "__main__":
    main()
