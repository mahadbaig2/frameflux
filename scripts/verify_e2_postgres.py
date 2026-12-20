"""End-to-end PostgreSQL + pgvector + cached OpenCLIP verification for Milestone E.2."""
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
    cancel_job,
    claim_next_job,
    enqueue_index_job,
)
from backend.app.jobs.worker import IndexJobWorker
from backend.app.media.coverage import query_source_coverage
from backend.app.media.timestamps import decode_frame_at_offset, recording_offset_to_capture_at
from backend.app.memory import indexer as indexer_mod
from backend.app.memory.indexer import E2ArchiveIndexProcessor
from backend.app.memory.semantic_encoder import EncoderMetadata, load_semantic_encoder
from backend.app.memory.vector_store import register_embedding_model, search_exact_cosine


def _run_async(coro):
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            return runner.run(coro)
    return asyncio.run(coro)


def main() -> None:
    pg_url = os.environ["FRAMEFLUX_E2_PG_URL"]
    cache_dir = Path(os.environ.get("HF_HOME", ".models/warehouse/e1/hf_cache"))
    rec_dir = Path(".models/warehouse")
    aisle_mp4 = rec_dir / "aisle-close.mp4"
    if not aisle_mp4.exists():
        raise FileNotFoundError(f"Missing {aisle_mp4}")

    cfg = Config("alembic.ini")
    old_env = os.environ.get("FRAMEFLUX_DATABASE_URL")
    os.environ["FRAMEFLUX_DATABASE_URL"] = pg_url

    try:
        # 1. Populated migration test: upgrade head -> downgrade d4e5f6a7b8c9 -> seed orphan -> upgrade head
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "d4e5f6a7b8c9")

        async def _seed_orphan_and_check_fks() -> dict:
            engine = create_async_engine(pg_url)
            sm = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with sm() as db:
                await db.execute(text("DELETE FROM visual_vectors_v1"))
                await db.execute(text("DELETE FROM embedding_models"))
                await db.execute(text("DELETE FROM video_sources"))
                src_id = str(uuid4())
                db.add(VideoSource(id=src_id, name="Orphan Mig Cam", source_type="file", config_json={}))
                await db.flush()
                meta = EncoderMetadata(
                    model_key="openclip-vit-b-32-laion2b_s34b_b79k",
                    architecture="ViT-B-32",
                    pretrained_id="laion2b_s34b_b79k",
                    checkpoint_digest="ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6",
                    dimension=512,
                    preprocess_revision="open_clip==2.32.0:ViT-B-32:laion2b_s34b_b79k:val",
                    tokenizer_revision="open_clip==2.32.0:ViT-B-32:bpe",
                    normalization="l2",
                    license_ref="MIT",
                    backend="open_clip",
                    precision="float32",
                    input_resolution=(224, 224),
                )
                await register_embedding_model(db, meta, active=True)
                vec = [1.0] + [0.0] * 511
                vec_str = "[" + ",".join(str(x) for x in vec) + "]"
                await db.execute(
                    text(
                        "INSERT INTO visual_vectors_v1 "
                        "(observation_id, model_key, source_id, segment_id, recording_id, capture_at, is_available, checkpoint_digest, preprocess_revision, tokenizer_revision, embedding, created_at) "
                        "VALUES ('orphan-obs-1', :mk, :sid, 'orphan-seg-1', 'orphan-rec-1', NOW(), true, :cd, :pr, :tr, CAST(:v AS vector(512)), NOW())"
                    ),
                    {
                        "mk": meta.model_key,
                        "sid": src_id,
                        "cd": meta.checkpoint_digest,
                        "pr": meta.preprocess_revision,
                        "tr": meta.tokenizer_revision,
                        "v": vec_str,
                    },
                )
                await db.commit()
            await engine.dispose()
            return {"orphan_seeded": True}

        _run_async(_seed_orphan_and_check_fks())
        command.upgrade(cfg, "head")

        async def _verify_migrated_fks() -> dict:
            engine = create_async_engine(pg_url)
            sm = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with sm() as db:
                archived = (
                    await db.execute(text("SELECT count(*) FROM visual_vectors_v1_orphan_archive"))
                ).scalar_one()
                remaining = (await db.execute(text("SELECT count(*) FROM visual_vectors_v1"))).scalar_one()
                fks = (
                    await db.execute(
                        text(
                            "SELECT constraint_name FROM information_schema.table_constraints "
                            "WHERE constraint_type = 'FOREIGN KEY' "
                            "AND table_name IN ('visual_vectors_v1', 'visual_observations') "
                            "AND constraint_name LIKE 'fk_visual_%' "
                            "ORDER BY constraint_name"
                        )
                    )
                ).scalars().all()
            await engine.dispose()
            return {"archived_orphans": int(archived), "active_vectors_after_mig": int(remaining), "fk_names": list(fks)}

        mig_check = _run_async(_verify_migrated_fks())
        assert mig_check["archived_orphans"] == 1
        assert mig_check["active_vectors_after_mig"] == 0

        # 2. Load pinned OpenCLIP offline from local cache
        t_enc0 = time.perf_counter()
        encoder = load_semantic_encoder("openclip", device="cpu", local_files_only=True, cache_dir=cache_dir)
        encoder_load_s = round(time.perf_counter() - t_enc0, 3)
        meta = encoder.model_metadata()

        async def _run_e2_workflow() -> dict:
            engine = create_async_engine(pg_url)
            sm = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

            async with sm() as db:
                await db.execute(text("DELETE FROM index_jobs"))
                await db.execute(text("DELETE FROM visual_vectors_v1"))
                await db.execute(text("DELETE FROM visual_observations"))
                await db.execute(text("DELETE FROM visual_segments"))
                await db.execute(text("DELETE FROM coverage_intervals"))
                await db.execute(text("DELETE FROM recordings"))
                await db.execute(text("DELETE FROM video_sources"))
                await db.commit()

                src_id = str(uuid4())
                t0 = datetime(2026, 12, 21, 1, 0, 0, tzinfo=UTC)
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
                db.add(VideoSource(id=src_id, name="E2 Aisle Cam", source_type="file", config_json={}))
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

                job1 = await enqueue_index_job(db, rec.id, pipeline_version="e2-openclip-v1")
                job2 = await enqueue_index_job(db, rec.id, pipeline_version="e2-openclip-v1")
                assert job1.id == job2.id

            # Step 2a: Process ONLY 1 segment (5s) then stop worker to simulate restart/resume
            rec_id = rec.id
            proc = E2ArchiveIndexProcessor(encoder, recordings_dir=rec_dir, batch_size=4)
            async with sm() as db:
                claimed = await claim_next_job(db, "e2-worker-1", lease_seconds=30)
                assert claimed is not None and claimed.lease_token is not None
                rec_fresh = await db.get(Recording, rec_id)
                assert rec_fresh is not None
                next_cur = await proc.process_chunk(db, claimed, rec_fresh)
                assert next_cur == 5_000_000
                await advance_cursor(db, claimed.id, claimed.lease_token, next_cur, lease_seconds=1)

            cov_mid = None
            async with sm() as db:
                cov_mid = await query_source_coverage(db, src_id, t0, t0 + timedelta(seconds=12))
                assert cov_mid["recorded_seconds"] == 12.0
                assert cov_mid["indexed_seconds"] == 5.0

            # Let 1s lease expire, verify StaleLeaseError rolls back uncommitted chunk
            await asyncio.sleep(1.2)
            async with sm() as db:
                stale_job = await db.get(IndexJob, job1.id)
                assert stale_job is not None and stale_job.lease_token is not None
                rec_fresh2 = await db.get(Recording, rec_id)
                assert rec_fresh2 is not None
                try:
                    nc = await proc.process_chunk(db, stale_job, rec_fresh2)
                    assert nc == 10_000_000
                    await advance_cursor(db, stale_job.id, stale_job.lease_token, nc, lease_seconds=10)
                    raise AssertionError("Expected StaleLeaseError")
                except StaleLeaseError:
                    pass

            # Step 2b: Resume with second worker until completion
            t_idx0 = time.perf_counter()
            worker2 = IndexJobWorker(processor=proc, worker_id="e2-worker-2", db_factory=sm, lease_seconds=30)
            await worker2.run_once()
            resume_elapsed_s = round(time.perf_counter() - t_idx0, 3)

            async with sm() as db:
                final_job = await db.get(IndexJob, job1.id)
                assert final_job is not None and final_job.status == "completed"
                assert final_job.cursor_us == 12_000_000
                seg_count = int((await db.scalar(select(func.count(VisualSegment.id)))) or 0)
                obs_count = int((await db.scalar(select(func.count(VisualObservation.id)))) or 0)
                vec_count = int((await db.scalar(select(func.count(VisualVectorV1.observation_id)))) or 0)
                cov_final = await query_source_coverage(db, src_id, t0, t0 + timedelta(seconds=12))
                assert cov_final["indexed_seconds"] == 12.0
                assert seg_count == 3 and obs_count == 5 and vec_count == 5

                # Verify playback offset alignment on final short segment observation (>= 10_000_000 us)
                last_obs = await db.scalar(
                    select(VisualObservation).order_by(VisualObservation.offset_us.desc()).limit(1)
                )
                assert last_obs is not None and last_obs.offset_us >= 10_000_000
                decoded_check = decode_frame_at_offset(aisle_mp4, last_obs.offset_us, origin_pts_us=0)
                expected_cap = recording_offset_to_capture_at(rec, decoded_check.actual_offset_us).capture_at
                assert abs((last_obs.capture_at - expected_cap).total_seconds()) < 1e-3

                # Exact cosine text->image retrieval smoke via E.3 repository
                q_text = "narrow warehouse aisle with a pallet on the floor"
                q_vec = encoder.encode_texts([q_text])[0]
                hits = await search_exact_cosine(
                    db,
                    query_vector=q_vec,
                    meta=meta,
                    authorized_source_ids=[src_id],
                    limit=5,
                )
                assert len(hits) == 5

                # Missing media recording fails without false indexed coverage
                bad_rec = Recording(
                    id=str(uuid4()),
                    source_id=src_id,
                    epoch_id=str(uuid4()),
                    storage_key="does_not_exist.mp4",
                    capture_start=t0 + timedelta(seconds=30),
                    capture_end=t0 + timedelta(seconds=40),
                    origin_pts_us=0,
                    duration_us=10_000_000,
                    clock_quality="declared_file_origin",
                    status="ready",
                )
                db.add(bad_rec)
                await db.commit()
                bad_job = await enqueue_index_job(db, bad_rec.id, pipeline_version="e2-openclip-v1")

            worker_bad = IndexJobWorker(processor=proc, worker_id="e2-worker-bad", db_factory=sm, lease_seconds=10)
            await worker_bad.run_once()
            async with sm() as db:
                bad_job_after = await db.get(IndexJob, bad_job.id)
                assert bad_job_after is not None and bad_job_after.status == "pending"
                cov_bad = await query_source_coverage(
                    db, src_id, t0 + timedelta(seconds=30), t0 + timedelta(seconds=40)
                )
                assert cov_bad["indexed_seconds"] == 0.0
                await db.delete(bad_job_after)
                await db.commit()

            # Step 3: Heartbeat renewal during slow chunk (> 2s lease) + 2nd worker cannot reclaim
            class _SlowOpenCLIPProxy:
                def __init__(self, inner, delay_s: float = 2.6, slow_calls: int = 1) -> None:
                    self._inner = inner
                    self._delay_s = delay_s
                    self._slow_calls = slow_calls
                    self._calls = 0

                def model_metadata(self):
                    return self._inner.model_metadata()

                def encode_images(self, images):
                    self._calls += 1
                    if self._calls <= self._slow_calls:
                        time.sleep(self._delay_s)
                    return self._inner.encode_images(images)

                def encode_texts(self, texts):
                    return self._inner.encode_texts(texts)

            async with sm() as db:
                hb_job = await enqueue_index_job(db, rec_id, pipeline_version="e2-openclip-hb")

            slow_proc = E2ArchiveIndexProcessor(_SlowOpenCLIPProxy(encoder, delay_s=2.6, slow_calls=1), recordings_dir=rec_dir, batch_size=4)
            hb_worker = IndexJobWorker(
                processor=slow_proc,
                worker_id="e2-hb-worker",
                db_factory=sm,
                lease_seconds=2,
                heartbeat_interval_s=0.4,
            )
            contender_claimed: list[str | None] = []

            async def _contender_check() -> None:
                await asyncio.sleep(1.3)
                async with sm() as c_db:
                    c_job = await claim_next_job(c_db, "e2-contender", lease_seconds=5)
                    contender_claimed.append(c_job.id if c_job else None)

            await asyncio.gather(hb_worker.run_once(), _contender_check())
            assert contender_claimed == [None], f"Second worker reclaimed healthy job: {contender_claimed}"
            async with sm() as db:
                hb_done = await db.get(IndexJob, hb_job.id)
                assert hb_done is not None and hb_done.status == "completed"

            # Step 4: Mid-chunk cancellation discards late inference and commits no vectors/coverage for chunk 2
            async with sm() as db:
                cancel_j = await enqueue_index_job(db, rec_id, pipeline_version="e2-openclip-cancel")

            cancel_proc = E2ArchiveIndexProcessor(_SlowOpenCLIPProxy(encoder, delay_s=1.8, slow_calls=3), recordings_dir=rec_dir, batch_size=4)
            cancel_worker = IndexJobWorker(
                processor=cancel_proc,
                worker_id="e2-cancel-worker",
                db_factory=sm,
                lease_seconds=2,
                heartbeat_interval_s=0.3,
            )

            async def _cancel_on_chunk2() -> None:
                for _ in range(40):
                    await asyncio.sleep(0.2)
                    async with sm() as chk_db:
                        cur = await chk_db.get(IndexJob, cancel_j.id)
                        if cur and cur.cursor_us >= 5_000_000:
                            await asyncio.sleep(0.3)
                            await cancel_job(chk_db, cancel_j.id)
                            return

            await asyncio.gather(cancel_worker.run_once(), _cancel_on_chunk2())
            async with sm() as db:
                cj_after = await db.get(IndexJob, cancel_j.id)
                assert cj_after is not None and cj_after.status == "cancelled"
                assert cj_after.cursor_us == 5_000_000

            # Step 5: Early failed window [0, 5s) followed by good windows [5s, 12s) -> completed_partial + gap
            async with sm() as db:
                part_j = await enqueue_index_job(db, rec_id, pipeline_version="e2-openclip-partial")

            orig_sampler = indexer_mod.sample_segment_frames

            def _skip_first_window(media_path, offsets, **kwargs):
                if kwargs.get("window_start_us", 0) == 0:
                    return []
                return orig_sampler(media_path, offsets, **kwargs)

            indexer_mod.sample_segment_frames = _skip_first_window
            try:
                part_worker = IndexJobWorker(processor=proc, worker_id="e2-part-worker", db_factory=sm, lease_seconds=10)
                await part_worker.run_once()
            finally:
                indexer_mod.sample_segment_frames = orig_sampler

            async with sm() as db:
                pj_after = await db.get(IndexJob, part_j.id)
                assert pj_after is not None and pj_after.status == "completed_partial"
                assert pj_after.error_code == "incomplete_segments"
                part_cov_rows = (
                    await db.execute(
                        select(CoverageInterval).where(
                            CoverageInterval.canonical_key.like(f"indexed:{rec_id}:%:e2-openclip-partial")
                        )
                    )
                ).scalars().all()
                statuses = sorted((r.status, r.reason) for r in part_cov_rows)
                assert statuses == [("available", ""), ("available", ""), ("gap", "zero_frames_decoded")]

            await engine.dispose()
            return {
                "encoder_load_s": encoder_load_s,
                "resume_2_segments_elapsed_s": resume_elapsed_s,
                "coverage_mid_recovery": cov_mid["indexed_seconds"],
                "coverage_after_recovery": cov_final["indexed_seconds"],
                "segments_committed": seg_count,
                "observations_committed": obs_count,
                "vectors_committed": vec_count,
                "retrieval_query": q_text,
                "top1_hit": {
                    "observation_id": hits[0].observation_id,
                    "similarity": round(hits[0].similarity, 5),
                },
                "slow_chunk_contender_reclaim": contender_claimed[0],
                "cancel_mid_chunk2_cursor_us": 5_000_000,
                "early_failed_window_job_status": "completed_partial",
            }

        wf_res = _run_async(_run_e2_workflow())
        evidence = {"migration_check": mig_check, "workflow": wf_res}
        out_path = Path("reports/E.2/e2_evidence.json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        print(json.dumps(evidence, indent=2))
    finally:
        if old_env is None:
            os.environ.pop("FRAMEFLUX_DATABASE_URL", None)
        else:
            os.environ["FRAMEFLUX_DATABASE_URL"] = old_env


if __name__ == "__main__":
    main()
