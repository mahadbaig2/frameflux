"""Tests for Milestone E.3 pgvector schema, validation, and exact cosine retrieval."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.database.models import (
    Base,
    EmbeddingModelRecord,
    Recording,
    VideoSource,
    VisualObservation,
    VisualSegment,
)
from backend.app.memory.semantic_encoder import EncoderMetadata
from backend.app.memory.vector_store import (
    VECTOR_DIM_V1,
    insert_visual_vector,
    numpy_exact_cosine_reference,
    register_embedding_model,
    search_exact_cosine,
)


def _openclip_meta(digest: str = "ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6") -> EncoderMetadata:
    return EncoderMetadata(
        model_key="openclip-vit-b-32-laion2b_s34b_b79k",
        architecture="ViT-B-32",
        pretrained_id="laion2b_s34b_b79k",
        checkpoint_digest=digest,
        dimension=VECTOR_DIM_V1,
        preprocess_revision="open_clip==2.32.0:ViT-B-32:laion2b_s34b_b79k:val",
        tokenizer_revision="open_clip==2.32.0:ViT-B-32:bpe",
        normalization="l2",
        license_ref="MIT (laion/CLIP-ViT-B-32-laion2B-s34B-b79K)",
        backend="open_clip",
        precision="float32",
        input_resolution=(224, 224),
    )


def _unit_vec(seed: int, dim: int = VECTOR_DIM_V1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.normal(size=dim).astype(np.float32)
    v /= np.linalg.norm(v)
    return v


def _run_async(coro):
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            return runner.run(coro)
    return asyncio.run(coro)


def test_sqlite_fallback_and_validation_rejections(tmp_path: Path) -> None:
    db_path = tmp_path / "e3_sqlite_fallback.db"

    async def _run() -> None:
        engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with session_maker() as db:
            meta = _openclip_meta()
            # Wrong dimension rejected
            bad_dim_meta = EncoderMetadata(**{**meta.__dict__, "dimension": 768})
            with pytest.raises(ValueError, match="dimension=512"):
                await register_embedding_model(db, bad_dim_meta)

            # Non-l2 norm rejected
            bad_norm_meta = EncoderMetadata(**{**meta.__dict__, "normalization": "none"})
            with pytest.raises(ValueError, match="l2"):
                await register_embedding_model(db, bad_norm_meta)

            # Register valid model, then reject conflicting digest on same model_key
            await register_embedding_model(db, meta, active=True)
            with pytest.raises(ValueError, match="Incompatible embedding model metadata"):
                await register_embedding_model(db, _openclip_meta(digest="0" * 64))

            src = VideoSource(id=str(uuid4()), name="SQLite Cam", source_type="file", config_json={})
            db.add(src)
            await db.flush()

            # Reject None, wrong dim, NaN, Inf, zero-norm, unregistered model
            for bad_vec in (
                None,
                np.ones(128, dtype=np.float32),
                np.full(VECTOR_DIM_V1, np.nan, dtype=np.float32),
                np.full(VECTOR_DIM_V1, np.inf, dtype=np.float32),
                np.zeros(VECTOR_DIM_V1, dtype=np.float32),
            ):
                with pytest.raises(ValueError):
                    await insert_visual_vector(
                        db,
                        observation_id=str(uuid4()),
                        source_id=src.id,
                        segment_id=str(uuid4()),
                        recording_id=str(uuid4()),
                        capture_at=datetime.now(UTC),
                        vector=bad_vec,  # type: ignore[arg-type]
                        meta=meta,
                    )

            unreg_meta = EncoderMetadata(**{**meta.__dict__, "model_key": "unregistered-model"})
            with pytest.raises(ValueError, match="not registered"):
                await insert_visual_vector(
                    db,
                    observation_id=str(uuid4()),
                    source_id=src.id,
                    segment_id=str(uuid4()),
                    recording_id=str(uuid4()),
                    capture_at=datetime.now(UTC),
                    vector=_unit_vec(1),
                    meta=unreg_meta,
                )

            # SQLite must refuse semantic pgvector search
            with pytest.raises(RuntimeError, match="requires PostgreSQL"):
                await search_exact_cosine(
                    db,
                    query_vector=_unit_vec(1),
                    meta=meta,
                    authorized_source_ids=[src.id],
                )
        await engine.dispose()

    _run_async(_run())


PG_URL = os.environ.get("FRAMEFLUX_E3_PG_URL")


@pytest.mark.skipif(not PG_URL, reason="Set FRAMEFLUX_E3_PG_URL to run live PostgreSQL + pgvector tests.")
def test_postgres_pgvector_migrations_parity_and_isolation() -> None:
    assert PG_URL is not None
    sample_path = Path("tests/fixtures/warehouse/e3_openclip_sample.json")
    assert sample_path.exists(), "Run E.3 OpenCLIP sample generator first."
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    s_meta = sample["metadata"]
    real_meta = EncoderMetadata(
        model_key=s_meta["model_key"],
        architecture=s_meta["architecture"],
        pretrained_id=s_meta["pretrained_id"],
        checkpoint_digest=s_meta["checkpoint_digest"],
        dimension=int(s_meta["dimension"]),
        preprocess_revision=s_meta["preprocess_revision"],
        tokenizer_revision=s_meta["tokenizer_revision"],
        normalization=s_meta["normalization"],
        license_ref=s_meta["license_ref"],
        backend=s_meta["backend"],
        precision=s_meta["precision"],
        input_resolution=tuple(s_meta["input_resolution"]),  # type: ignore[arg-type]
    )

    # 1. Verify Alembic upgrade -> downgrade -> upgrade on live PostgreSQL
    cfg = Config("alembic.ini")
    old_env = os.environ.get("FRAMEFLUX_DATABASE_URL")
    os.environ["FRAMEFLUX_DATABASE_URL"] = PG_URL
    try:
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "d182a20f91c4")
        command.upgrade(cfg, "head")
    finally:
        if old_env is None:
            os.environ.pop("FRAMEFLUX_DATABASE_URL", None)
        else:
            os.environ["FRAMEFLUX_DATABASE_URL"] = old_env

    async def _run_pg() -> None:
        engine = create_async_engine(PG_URL)
        session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        async with session_maker() as db:
            # Verify vector extension is active
            ext_ver = (await db.execute(text("SELECT extversion FROM pg_extension WHERE extname='vector'"))).scalar_one()
            assert ext_ver

            # Clean slate for deterministic assertions
            await db.execute(text("DELETE FROM visual_vectors_v1"))
            await db.execute(text("DELETE FROM visual_observations"))
            await db.execute(text("DELETE FROM visual_segments"))
            await db.execute(text("DELETE FROM recordings"))
            await db.execute(text("DELETE FROM embedding_models"))
            await db.execute(text("DELETE FROM video_sources"))
            await db.commit()

            await register_embedding_model(db, real_meta, active=True)
            other_meta = EncoderMetadata(
                **{
                    **real_meta.__dict__,
                    "model_key": "alt-512-model-v2",
                    "checkpoint_digest": "f" * 64,
                }
            )
            await register_embedding_model(db, other_meta, active=False)

            src_a_id = str(uuid4())
            src_b_id = str(uuid4())
            src_a = VideoSource(id=src_a_id, name="Cam A", source_type="rtsp", config_json={})
            src_b = VideoSource(id=src_b_id, name="Cam B", source_type="rtsp", config_json={})
            db.add_all([src_a, src_b])
            await db.flush()

            base_t = datetime(2026, 12, 18, 1, 0, 0, tzinfo=UTC)
            rec_a_id = str(uuid4())
            rec_b_id = str(uuid4())
            seg_a_id = str(uuid4())
            seg_b_id = str(uuid4())
            db.add_all([
                Recording(
                    id=rec_a_id,
                    source_id=src_a_id,
                    epoch_id="ep-a",
                    storage_key=f"rec-{rec_a_id}.mp4",
                    capture_start=base_t,
                    capture_end=base_t + timedelta(seconds=60),
                    duration_us=60_000_000,
                    status="ready",
                ),
                Recording(
                    id=rec_b_id,
                    source_id=src_b_id,
                    epoch_id="ep-b",
                    storage_key=f"rec-{rec_b_id}.mp4",
                    capture_start=base_t,
                    capture_end=base_t + timedelta(seconds=60),
                    duration_us=60_000_000,
                    status="ready",
                ),
            ])
            await db.flush()
            db.add_all([
                VisualSegment(
                    id=seg_a_id,
                    segment_key=f"{rec_a_id}:0:5000000:e3-test",
                    recording_id=rec_a_id,
                    source_id=src_a_id,
                    epoch_id="ep-a",
                    start_offset_us=0,
                    end_offset_us=5_000_000,
                    capture_start=base_t,
                    capture_end=base_t + timedelta(seconds=5),
                    index_version="e3-test",
                    state="ready",
                ),
                VisualSegment(
                    id=seg_b_id,
                    segment_key=f"{rec_b_id}:0:5000000:e3-test",
                    recording_id=rec_b_id,
                    source_id=src_b_id,
                    epoch_id="ep-b",
                    start_offset_us=0,
                    end_offset_us=5_000_000,
                    capture_start=base_t,
                    capture_end=base_t + timedelta(seconds=5),
                    index_version="e3-test",
                    state="ready",
                ),
            ])
            await db.flush()

            obs_real_026 = "00000000-0000-0000-0000-000000000001"
            obs_sim_cam1 = "00000000-0000-0000-0000-000000000002"
            obs_tie_a = "00000000-0000-0000-0000-000000000010"
            obs_tie_b = "00000000-0000-0000-0000-000000000011"
            obs_unavail = "00000000-0000-0000-0000-000000000020"
            obs_other_src = "00000000-0000-0000-0000-000000000030"
            obs_other_model = "00000000-0000-0000-0000-000000000040"
            for oid, sid, rid, segid in (
                (obs_real_026, src_a_id, rec_a_id, seg_a_id),
                (obs_sim_cam1, src_a_id, rec_a_id, seg_a_id),
                (obs_tie_a, src_a_id, rec_a_id, seg_a_id),
                (obs_tie_b, src_a_id, rec_a_id, seg_a_id),
                (obs_unavail, src_a_id, rec_a_id, seg_a_id),
                (obs_other_src, src_b_id, rec_b_id, seg_b_id),
                (obs_other_model, src_a_id, rec_a_id, seg_a_id),
            ):
                db.add(
                    VisualObservation(
                        id=oid,
                        observation_key=f"e3-test:{oid}",
                        recording_id=rid,
                        source_id=sid,
                        epoch_id="ep-a" if sid == src_a_id else "ep-b",
                        segment_id=segid,
                        kind="scene",
                        selection_reason="periodic_scene",
                        offset_us=0,
                        capture_at=base_t,
                        clock_quality="declared_file_origin",
                        frame_width=640,
                        frame_height=360,
                        model_id=real_meta.model_key,
                        model_version="e3-test",
                        pipeline_version="e3-test",
                    )
                )
            await db.commit()

            vec_real_026 = np.asarray(sample["images"][0]["vector"], dtype=np.float32)
            vec_sim_cam1 = np.asarray(sample["images"][1]["vector"], dtype=np.float32)
            tie_vec = np.zeros(VECTOR_DIM_V1, dtype=np.float32)
            tie_vec[0] = 1.0

            await insert_visual_vector(
                db,
                observation_id=obs_real_026,
                source_id=src_a_id,
                segment_id=seg_a_id,
                recording_id=rec_a_id,
                capture_at=base_t,
                vector=vec_real_026,
                meta=real_meta,
            )
            await insert_visual_vector(
                db,
                observation_id=obs_sim_cam1,
                source_id=src_a_id,
                segment_id=seg_a_id,
                recording_id=rec_a_id,
                capture_at=base_t + timedelta(seconds=10),
                vector=vec_sim_cam1,
                meta=real_meta,
            )
            await insert_visual_vector(
                db,
                observation_id=obs_tie_b,
                source_id=src_a_id,
                segment_id=seg_a_id,
                recording_id=rec_a_id,
                capture_at=base_t + timedelta(seconds=20),
                vector=tie_vec,
                meta=real_meta,
            )
            await insert_visual_vector(
                db,
                observation_id=obs_tie_a,
                source_id=src_a_id,
                segment_id=seg_a_id,
                recording_id=rec_a_id,
                capture_at=base_t + timedelta(seconds=20),
                vector=tie_vec,
                meta=real_meta,
            )
            await insert_visual_vector(
                db,
                observation_id=obs_unavail,
                source_id=src_a_id,
                segment_id=seg_a_id,
                recording_id=rec_a_id,
                capture_at=base_t + timedelta(seconds=25),
                vector=vec_real_026,
                meta=real_meta,
                is_available=False,
            )
            await insert_visual_vector(
                db,
                observation_id=obs_other_src,
                source_id=src_b_id,
                segment_id=seg_b_id,
                recording_id=rec_b_id,
                capture_at=base_t + timedelta(seconds=5),
                vector=vec_real_026,
                meta=real_meta,
            )
            await insert_visual_vector(
                db,
                observation_id=obs_other_model,
                source_id=src_a_id,
                segment_id=seg_a_id,
                recording_id=rec_a_id,
                capture_at=base_t + timedelta(seconds=5),
                vector=vec_real_026,
                meta=other_meta,
            )
            await db.commit()

            # Duplicate insert rejected
            with pytest.raises(IntegrityError):
                await insert_visual_vector(
                    db,
                    observation_id=obs_real_026,
                    source_id=src_a_id,
                    segment_id=str(uuid4()),
                    recording_id=str(uuid4()),
                    capture_at=base_t,
                    vector=vec_real_026,
                    meta=real_meta,
                )
            await db.rollback()

            # Raw SQL dimension mismatch rejected by pgvector vector(512)
            with pytest.raises(DBAPIError):
                await db.execute(
                    text(
                        "INSERT INTO visual_vectors_v1 "
                        "(observation_id, model_key, source_id, segment_id, recording_id, capture_at, is_available, checkpoint_digest, preprocess_revision, tokenizer_revision, embedding, created_at) "
                        "VALUES (:oid, :mk, :sid, :segid, :rid, NOW(), true, :cd, :pr, :tr, '[1,0,0]'::vector, NOW())"
                    ),
                    {
                        "oid": obs_real_026,
                        "mk": other_meta.model_key,
                        "sid": src_a_id,
                        "segid": seg_a_id,
                        "rid": rec_a_id,
                        "cd": other_meta.checkpoint_digest,
                        "pr": other_meta.preprocess_revision,
                        "tr": other_meta.tokenizer_revision,
                    },
                )
            await db.rollback()

            # Real OpenCLIP text query vs real OpenCLIP image embeddings + NumPy parity
            q_overhead = np.asarray(sample["texts"][0]["vector"], dtype=np.float32)
            pg_hits = await search_exact_cosine(
                db,
                query_vector=q_overhead,
                meta=real_meta,
                authorized_source_ids=[src_a_id],
                limit=10,
            )
            np_ref = numpy_exact_cosine_reference(
                q_overhead,
                [
                    (obs_real_026, vec_real_026),
                    (obs_sim_cam1, vec_sim_cam1),
                    (obs_tie_a, tie_vec),
                    (obs_tie_b, tie_vec),
                ],
                limit=10,
            )
            assert [h.observation_id for h in pg_hits] == [obs for obs, _ in np_ref]
            assert pg_hits[0].observation_id == np_ref[0][0]
            for h, (_, np_dist) in zip(pg_hits, np_ref, strict=True):
                assert abs(h.distance - np_dist) < 1e-5

            # Exact tie stability: obs_tie_a < obs_tie_b
            tie_hits = await search_exact_cosine(
                db,
                query_vector=tie_vec,
                meta=real_meta,
                authorized_source_ids=[src_a_id],
                start_utc=base_t + timedelta(seconds=20),
                end_utc=base_t + timedelta(seconds=21),
                limit=10,
            )
            assert [h.observation_id for h in tie_hits] == [obs_tie_a, obs_tie_b]

            # Empty authorized_source_ids fails closed
            assert (
                await search_exact_cosine(
                    db,
                    query_vector=q_overhead,
                    meta=real_meta,
                    authorized_source_ids=[],
                )
                == []
            )

            # Model mismatch rejected
            bad_digest_meta = EncoderMetadata(**{**real_meta.__dict__, "checkpoint_digest": "0" * 64})
            with pytest.raises(ValueError, match="Incompatible embedding model metadata"):
                await search_exact_cosine(
                    db,
                    query_vector=q_overhead,
                    meta=bad_digest_meta,
                    authorized_source_ids=[src_a_id],
                )

            # FK RESTRICT prevents deleting referenced embedding_models row
            with pytest.raises(IntegrityError):
                await db.execute(delete(EmbeddingModelRecord).where(EmbeddingModelRecord.model_key == real_meta.model_key))
                await db.flush()
            await db.rollback()

            # FK CASCADE deletes visual_vectors_v1 when parent video_sources row is deleted
            await db.execute(delete(VideoSource).where(VideoSource.id == src_b_id))
            await db.commit()
            remaining_b = (
                await db.execute(
                    text("SELECT count(*) FROM visual_vectors_v1 WHERE observation_id = :oid"),
                    {"oid": obs_other_src},
                )
            ).scalar_one()
            assert remaining_b == 0

        await engine.dispose()

    _run_async(_run_pg())
