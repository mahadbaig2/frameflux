"""PostgreSQL pgvector repository for Milestone E.3 exact cosine retrieval."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.models import EmbeddingModelRecord, VisualSegment, VisualVectorV1
from backend.app.memory.semantic_encoder import EncoderMetadata, validate_and_normalize_vectors

VECTOR_DIM_V1 = 512


@dataclass(frozen=True)
class VectorSearchHit:
    """Exact cosine retrieval hit from `visual_vectors_v1`."""

    observation_id: str
    model_key: str
    source_id: str
    segment_id: str
    recording_id: str
    capture_at: datetime
    distance: float
    similarity: float


def _require_postgresql(db: AsyncSession) -> None:
    bind = db.get_bind()
    dialect_name = bind.dialect.name if bind is not None else "unknown"
    if dialect_name != "postgresql":
        raise RuntimeError(
            f"Semantic pgvector search requires PostgreSQL, got dialect={dialect_name!r}. "
            "SQLite is reserved for legacy/unit fallback and does not support pgvector indexing."
        )


def _validate_vector_v1(vector: np.ndarray | Sequence[float], expected_dim: int = VECTOR_DIM_V1) -> list[float]:
    if vector is None:
        raise ValueError("Vector must not be None")
    arr = np.asarray(vector, dtype=np.float32)
    if arr.ndim != 1:
        raise ValueError(f"Expected 1D vector of length {expected_dim}, got shape {arr.shape}")
    normed = validate_and_normalize_vectors(
        arr.reshape(1, -1),
        expected_count=1,
        expected_dim=expected_dim,
    )
    return normed[0].tolist()


def _assert_model_matches_record(meta: EncoderMetadata, record: EmbeddingModelRecord) -> None:
    mismatches: list[str] = []
    for field in ("checkpoint_digest", "dimension", "normalization", "preprocess_revision", "tokenizer_revision"):
        left = getattr(meta, field)
        right = getattr(record, field)
        if left != right:
            mismatches.append(f"{field}: {left!r} != {right!r}")
    if mismatches:
        raise ValueError("Incompatible embedding model metadata: " + "; ".join(mismatches))


async def register_embedding_model(
    db: AsyncSession,
    meta: EncoderMetadata,
    *,
    active: bool = False,
) -> EmbeddingModelRecord:
    """Register or verify an immutable `embedding_models` entry for `visual_vectors_v1`."""
    if meta.dimension != VECTOR_DIM_V1:
        raise ValueError(
            f"visual_vectors_v1 requires dimension={VECTOR_DIM_V1}, got {meta.dimension} for {meta.model_key!r}"
        )
    if meta.normalization != "l2":
        raise ValueError(f"visual_vectors_v1 requires l2 normalization, got {meta.normalization!r}")

    existing = await db.get(EmbeddingModelRecord, meta.model_key)
    if existing is not None:
        _assert_model_matches_record(meta, existing)
        return existing

    record = EmbeddingModelRecord(
        model_key=meta.model_key,
        architecture=meta.architecture,
        pretrained_id=meta.pretrained_id,
        checkpoint_digest=meta.checkpoint_digest,
        dimension=meta.dimension,
        normalization=meta.normalization,
        preprocess_revision=meta.preprocess_revision,
        tokenizer_revision=meta.tokenizer_revision,
        license_ref=meta.license_ref,
        active=active,
    )
    db.add(record)
    await db.flush()
    return record


async def insert_visual_vector(
    db: AsyncSession,
    *,
    observation_id: str,
    source_id: str,
    segment_id: str,
    recording_id: str,
    capture_at: datetime,
    vector: np.ndarray | Sequence[float],
    meta: EncoderMetadata,
    is_available: bool = True,
) -> VisualVectorV1:
    """Validate and insert one observation vector tied to exact encoder provenance."""
    if not observation_id or not source_id or not segment_id or not recording_id:
        raise ValueError("observation_id, source_id, segment_id, and recording_id must be non-empty")

    model_record = await db.get(EmbeddingModelRecord, meta.model_key)
    if model_record is None:
        raise ValueError(f"Embedding model {meta.model_key!r} is not registered in embedding_models")
    _assert_model_matches_record(meta, model_record)

    vec_list = _validate_vector_v1(vector, expected_dim=model_record.dimension)

    row = VisualVectorV1(
        observation_id=observation_id,
        model_key=meta.model_key,
        source_id=source_id,
        segment_id=segment_id,
        recording_id=recording_id,
        capture_at=capture_at,
        is_available=is_available,
        checkpoint_digest=meta.checkpoint_digest,
        preprocess_revision=meta.preprocess_revision,
        tokenizer_revision=meta.tokenizer_revision,
        embedding=vec_list,
    )
    db.add(row)
    await db.flush()
    return row


async def search_exact_cosine(
    db: AsyncSession,
    *,
    query_vector: np.ndarray | Sequence[float],
    meta: EncoderMetadata,
    authorized_source_ids: Sequence[str],
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
    index_version: str | None = None,
    limit: int = 10,
) -> list[VectorSearchHit]:
    """Run exact pgvector `<=>` cosine ranking with source, time, availability, and model filters."""
    _require_postgresql(db)
    if limit <= 0:
        raise ValueError(f"limit must be positive, got {limit}")

    model_record = await db.get(EmbeddingModelRecord, meta.model_key)
    if model_record is None:
        raise ValueError(f"Embedding model {meta.model_key!r} is not registered in embedding_models")
    _assert_model_matches_record(meta, model_record)

    query_list = _validate_vector_v1(query_vector, expected_dim=model_record.dimension)

    allowed_sources = [s for s in authorized_source_ids if s]
    if not allowed_sources:
        return []

    distance_expr = VisualVectorV1.embedding.cosine_distance(query_list).label("distance")
    stmt = (
        select(
            VisualVectorV1.observation_id,
            VisualVectorV1.model_key,
            VisualVectorV1.source_id,
            VisualVectorV1.segment_id,
            VisualVectorV1.recording_id,
            VisualVectorV1.capture_at,
            distance_expr,
        )
        .where(
            VisualVectorV1.model_key == meta.model_key,
            VisualVectorV1.checkpoint_digest == meta.checkpoint_digest,
            VisualVectorV1.preprocess_revision == meta.preprocess_revision,
            VisualVectorV1.tokenizer_revision == meta.tokenizer_revision,
            VisualVectorV1.source_id.in_(allowed_sources),
            VisualVectorV1.is_available.is_(True),
        )
    )
    if index_version is not None:
        stmt = stmt.join(VisualSegment, VisualVectorV1.segment_id == VisualSegment.id).where(
            VisualSegment.index_version == index_version,
            VisualSegment.state == "ready",
        )
    if start_utc is not None:
        stmt = stmt.where(VisualVectorV1.capture_at >= start_utc)
    if end_utc is not None:
        stmt = stmt.where(VisualVectorV1.capture_at < end_utc)

    stmt = stmt.order_by(distance_expr.asc(), VisualVectorV1.observation_id.asc()).limit(limit)
    rows = (await db.execute(stmt)).all()

    hits: list[VectorSearchHit] = []
    for row in rows:
        dist = float(row.distance)
        sim = max(-1.0, min(1.0, 1.0 - dist))
        hits.append(
            VectorSearchHit(
                observation_id=row.observation_id,
                model_key=row.model_key,
                source_id=row.source_id,
                segment_id=row.segment_id,
                recording_id=row.recording_id,
                capture_at=row.capture_at,
                distance=dist,
                similarity=sim,
            )
        )
    return hits


def numpy_exact_cosine_reference(
    query_vector: np.ndarray | Sequence[float],
    candidates: Sequence[tuple[str, np.ndarray | Sequence[float]]],
    *,
    limit: int = 10,
) -> list[tuple[str, float]]:
    """Reference exact cosine ranking in NumPy with identical tie-breaking for parity tests."""
    q = np.asarray(_validate_vector_v1(query_vector), dtype=np.float32)
    scored: list[tuple[float, str, float]] = []
    for obs_id, vec in candidates:
        v = np.asarray(_validate_vector_v1(vec), dtype=np.float32)
        sim = float(np.clip(np.dot(q, v), -1.0, 1.0))
        dist = 1.0 - sim
        scored.append((dist, obs_id, sim))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [(obs_id, dist) for dist, obs_id, _sim in scored[:limit]]
