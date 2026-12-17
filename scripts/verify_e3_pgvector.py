"""Capture live PostgreSQL + pgvector query plan, latency, and populated migration evidence for E.3."""
from __future__ import annotations

import asyncio
import json
import os
import statistics
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import numpy as np
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.database.models import VideoSource
from backend.app.memory.semantic_encoder import EncoderMetadata
from backend.app.memory.vector_store import (
    VECTOR_DIM_V1,
    insert_visual_vector,
    register_embedding_model,
    search_exact_cosine,
)


def _run_async(coro):
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            return runner.run(coro)
    return asyncio.run(coro)


def main() -> None:
    pg_url = os.environ["FRAMEFLUX_E3_PG_URL"]
    sample = json.loads(Path("tests/fixtures/warehouse/e3_openclip_sample.json").read_text(encoding="utf-8"))
    s_meta = sample["metadata"]
    meta = EncoderMetadata(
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

    cfg = Config("alembic.ini")
    old_env = os.environ.get("FRAMEFLUX_DATABASE_URL")
    os.environ["FRAMEFLUX_DATABASE_URL"] = pg_url
    try:
        command.upgrade(cfg, "head")

        async def _bench() -> dict:
            engine = create_async_engine(pg_url)
            session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

            async with session_maker() as db:
                pg_ver = (await db.execute(text("SELECT version()"))).scalar_one()
                ext_ver = (await db.execute(text("SELECT extversion FROM pg_extension WHERE extname='vector'"))).scalar_one()

                await db.execute(text("DELETE FROM visual_vectors_v1"))
                await db.execute(text("DELETE FROM embedding_models"))
                await db.execute(text("DELETE FROM video_sources"))
                await db.commit()

                await register_embedding_model(db, meta, active=True)
                src_a = VideoSource(id=str(uuid4()), name="Bench Cam A", source_type="rtsp", config_json={})
                src_b = VideoSource(id=str(uuid4()), name="Bench Cam B", source_type="rtsp", config_json={})
                db.add_all([src_a, src_b])
                await db.commit()

                rng = np.random.default_rng(42)
                base_t = datetime(2026, 12, 18, 2, 0, 0, tzinfo=UTC)
                for i in range(200):
                    vec = rng.normal(size=VECTOR_DIM_V1).astype(np.float32)
                    vec /= np.linalg.norm(vec)
                    await insert_visual_vector(
                        db,
                        observation_id=f"bench-obs-{i:04d}",
                        source_id=src_a.id if i % 2 == 0 else src_b.id,
                        segment_id=f"seg-{i // 2:04d}",
                        recording_id="rec-bench-01",
                        capture_at=base_t + timedelta(seconds=i * 2),
                        vector=vec,
                        meta=meta,
                        is_available=(i % 10 != 9),
                    )
                await db.commit()
                await db.execute(text("ANALYZE visual_vectors_v1"))

                q_vec = np.asarray(sample["texts"][0]["vector"], dtype=np.float32)
                q_str = "[" + ",".join(f"{x:.8f}" for x in q_vec.tolist()) + "]"

                explain_rows = (
                    await db.execute(
                        text(
                            "EXPLAIN (ANALYZE, BUFFERS) "
                            "SELECT v.observation_id, v.embedding <=> CAST(:qv AS vector(512)) AS distance "
                            "FROM visual_vectors_v1 v "
                            "WHERE v.model_key = :mk "
                            "  AND v.checkpoint_digest = :cd "
                            "  AND v.preprocess_revision = :pr "
                            "  AND v.tokenizer_revision = :tr "
                            "  AND v.source_id = :sid "
                            "  AND v.is_available = true "
                            "  AND v.capture_at >= :t0 AND v.capture_at < :t1 "
                            "ORDER BY v.embedding <=> CAST(:qv AS vector(512)) ASC, v.observation_id ASC "
                            "LIMIT 10"
                        ),
                        {
                            "qv": q_str,
                            "mk": meta.model_key,
                            "cd": meta.checkpoint_digest,
                            "pr": meta.preprocess_revision,
                            "tr": meta.tokenizer_revision,
                            "sid": src_a.id,
                            "t0": base_t,
                            "t1": base_t + timedelta(seconds=400),
                        },
                    )
                ).scalars().all()

                # Warmup + 10 timed exact searches
                await search_exact_cosine(db, query_vector=q_vec, meta=meta, authorized_source_ids=[src_a.id], limit=10)
                latencies_ms: list[float] = []
                for _ in range(10):
                    t0 = time.perf_counter()
                    hits = await search_exact_cosine(
                        db,
                        query_vector=q_vec,
                        meta=meta,
                        authorized_source_ids=[src_a.id],
                        start_utc=base_t,
                        end_utc=base_t + timedelta(seconds=400),
                        limit=10,
                    )
                    latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                    assert len(hits) == 10

                row_count = (await db.execute(text("SELECT count(*) FROM visual_vectors_v1"))).scalar_one()

            await engine.dispose()
            return {
                "postgres_version": pg_ver,
                "pgvector_version": ext_ver,
                "corpus_rows": int(row_count),
                "query_latencies_ms": [round(x, 3) for x in latencies_ms],
                "p50_latency_ms": round(statistics.median(latencies_ms), 3),
                "p95_latency_ms": round(max(latencies_ms), 3),
                "explain_analyze_buffers": list(explain_rows),
            }

        evidence = _run_async(_bench())

        # Populated downgrade -> upgrade test
        command.downgrade(cfg, "d182a20f91c4")
        command.upgrade(cfg, "head")
        evidence["populated_downgrade_upgrade_passed"] = True

        out_path = Path("reports/E.3/pgvector_evidence.json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        print(json.dumps({k: v for k, v in evidence.items() if k != "explain_analyze_buffers"}, indent=2))
    finally:
        if old_env is None:
            os.environ.pop("FRAMEFLUX_DATABASE_URL", None)
        else:
            os.environ["FRAMEFLUX_DATABASE_URL"] = old_env


if __name__ == "__main__":
    main()
