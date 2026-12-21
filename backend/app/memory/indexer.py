"""Periodic archive indexing processor connecting E.1 encoder, E.2 segmenter, D.4 observations, E.3 pgvector, and B.5 jobs."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import settings
from backend.app.database.models import (
    CoverageInterval,
    IndexJob,
    Recording,
    VisualObservation,
    VisualSegment,
    VisualVectorV1,
)
from backend.app.media.archive import resolve_storage_path
from backend.app.media.observations import make_observation_key
from backend.app.media.playback import validate_playable_recording
from backend.app.media.timestamps import decode_frame_at_offset, recording_offset_to_capture_at
from backend.app.memory.segmenter import (
    DEFAULT_SAMPLE_OFFSETS_IN_WINDOW_US,
    DEFAULT_SEGMENT_WINDOW_US,
    build_segment_windows,
    sample_segment_frames,
)
from backend.app.memory.semantic_encoder import SemanticDualEncoder, validate_and_normalize_vectors
from backend.app.memory.vector_store import VECTOR_DIM_V1, register_embedding_model

logger = logging.getLogger("frameflux.memory.indexer")


def _dialect_name(db: AsyncSession) -> str:
    try:
        return db.get_bind().dialect.name
    except Exception:
        return "sqlite"


def _bind_dt(dt: datetime, db: AsyncSession) -> datetime:
    utc_dt = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    utc_dt = utc_dt.astimezone(UTC)
    if _dialect_name(db) == "sqlite":
        return utc_dt.replace(tzinfo=None)
    return utc_dt


def _load_crop_rgb(crop_path: Path) -> np.ndarray | None:
    if not crop_path.exists():
        return None
    bgr = cv2.imread(str(crop_path), cv2.IMREAD_COLOR)
    if bgr is None or bgr.size == 0:
        return None
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


async def _upsert_indexed_coverage(
    db: AsyncSession,
    *,
    recording: Recording,
    start_at: datetime,
    end_at: datetime,
    start_offset_us: int,
    end_offset_us: int,
    pipeline_version: str,
    status: str,
    reason: str = "",
) -> None:
    """Idempotently record indexed coverage (`available`) or explicit `gap` for a segment window."""
    cov_key = f"indexed:{recording.id}:{start_offset_us}:{end_offset_us}:{pipeline_version}"
    cov_values = {
        "id": str(uuid4()),
        "source_id": recording.source_id,
        "epoch_id": recording.epoch_id,
        "kind": "indexed",
        "start_at": _bind_dt(start_at, db),
        "end_at": _bind_dt(end_at, db),
        "status": status,
        "reason": reason[:256],
        "recording_id": recording.id if status == "available" else None,
        "index_version": pipeline_version,
        "canonical_key": cov_key,
    }
    if _dialect_name(db) == "postgresql":
        stmt = pg_insert(CoverageInterval).values(**cov_values).on_conflict_do_nothing(index_elements=["canonical_key"])
    else:
        stmt = sqlite_insert(CoverageInterval).values(**cov_values).on_conflict_do_nothing(index_elements=["canonical_key"])
    await db.execute(stmt)


class E2ArchiveIndexProcessor:
    """B.5 IndexProcessor that segments recordings, samples scenes, reuses D.4 crops, and writes pgvector rows."""

    def __init__(
        self,
        encoder: SemanticDualEncoder,
        *,
        recordings_dir: Path | None = None,
        evidence_dir: Path | None = None,
        window_us: int = DEFAULT_SEGMENT_WINDOW_US,
        sample_offsets_in_window_us: Sequence[int] = DEFAULT_SAMPLE_OFFSETS_IN_WINDOW_US,
        batch_size: int = 4,
    ) -> None:
        if batch_size <= 0:
            raise ValueError(f"batch_size must be positive, got {batch_size}")
        meta = encoder.model_metadata()
        if meta.dimension != VECTOR_DIM_V1:
            raise ValueError(f"E.2 requires {VECTOR_DIM_V1}-dim encoder, got {meta.dimension}")
        if meta.normalization != "l2":
            raise ValueError(f"E.2 requires l2-normalized encoder, got {meta.normalization!r}")
        if not meta.checkpoint_digest or meta.checkpoint_digest == "unknown":
            raise ValueError("E.2 requires a verified checkpoint_digest on encoder metadata")

        self.encoder = encoder
        self.meta = meta
        self.recordings_dir = recordings_dir
        self.evidence_dir = evidence_dir or settings.evidence_dir
        self.window_us = window_us
        self.sample_offsets_in_window_us = tuple(sample_offsets_in_window_us)
        self.batch_size = batch_size

    async def process_chunk(
        self,
        db: AsyncSession,
        job: IndexJob,
        recording: Recording,
    ) -> int | None:
        """Process one segment window starting at job.cursor_us inside the active B.5 transaction."""
        await register_embedding_model(db, self.meta, active=True)

        media_path = validate_playable_recording(recording, recordings_dir=self.recordings_dir)
        windows = build_segment_windows(
            recording,
            window_us=self.window_us,
            sample_offsets_in_window_us=self.sample_offsets_in_window_us,
            index_version=job.pipeline_version,
        )

        target_win = next((w for w in windows if w.end_offset_us > job.cursor_us), None)
        if target_win is None:
            return None

        existing_seg = await db.scalar(
            select(VisualSegment).where(VisualSegment.segment_key == target_win.segment_key)
        )
        if existing_seg is not None and existing_seg.state == "ready":
            return target_win.end_offset_us

        if existing_seg is None:
            seg = VisualSegment(
                id=str(uuid4()),
                segment_key=target_win.segment_key,
                recording_id=recording.id,
                source_id=recording.source_id,
                epoch_id=recording.epoch_id,
                start_offset_us=target_win.start_offset_us,
                end_offset_us=target_win.end_offset_us,
                capture_start=_bind_dt(target_win.capture_start, db),
                capture_end=_bind_dt(target_win.capture_end, db),
                index_version=job.pipeline_version,
                state="pending",
                expected_observations=len(target_win.sample_offsets_us),
                committed_observations=0,
            )
            db.add(seg)
            await db.flush()
        else:
            seg = existing_seg
            seg.state = "pending"
            seg.expected_observations = len(target_win.sample_offsets_us)
            seg.error_code = None
            seg.error_message = None
            await db.flush()

        decoded_samples = await asyncio.to_thread(
            sample_segment_frames,
            media_path,
            target_win.sample_offsets_us,
            origin_pts_us=recording.origin_pts_us,
            window_start_us=target_win.start_offset_us,
            window_end_us=target_win.end_offset_us,
        )
        if not decoded_samples:
            seg.state = "failed"
            seg.committed_observations = 0
            seg.error_code = "zero_frames_decoded"
            seg.error_message = f"No decodable frames in [{target_win.start_offset_us}, {target_win.end_offset_us})"
            await _upsert_indexed_coverage(
                db,
                recording=recording,
                start_at=target_win.capture_start,
                end_at=target_win.capture_end,
                start_offset_us=target_win.start_offset_us,
                end_offset_us=target_win.end_offset_us,
                pipeline_version=job.pipeline_version,
                status="gap",
                reason="zero_frames_decoded",
            )
            await db.flush()
            return target_win.end_offset_us

        expires_at = _bind_dt(datetime.now(UTC) + timedelta(days=settings.evidence_retention_days), db)
        model_ver_short = self.meta.checkpoint_digest[:12]

        # Collect (VisualObservation, rgb_array) pairs that still need a vector for self.meta.model_key
        to_encode: list[tuple[VisualObservation, np.ndarray]] = []
        committed_obs_count = 0

        for sample in decoded_samples:
            obs_key = make_observation_key(
                recording_id=recording.id,
                offset_us=sample.requested_offset_us,
                kind="scene",
                track_id=None,
                model_id=self.meta.model_key,
                model_version=model_ver_short,
                pipeline_version=job.pipeline_version,
            )
            obs = await db.scalar(select(VisualObservation).where(VisualObservation.observation_key == obs_key))
            if obs is None:
                mapped = recording_offset_to_capture_at(recording, sample.actual_offset_us)
                obs = VisualObservation(
                    id=str(uuid4()),
                    observation_key=obs_key,
                    recording_id=recording.id,
                    source_id=recording.source_id,
                    epoch_id=recording.epoch_id,
                    session_id=None,
                    event_id=None,
                    segment_id=seg.id,
                    kind="scene",
                    selection_reason="periodic_scene",
                    offset_us=sample.actual_offset_us,
                    capture_at=_bind_dt(mapped.capture_at, db),
                    clock_quality=mapped.clock_quality,
                    track_id=None,
                    object_class=None,
                    confidence=None,
                    bbox_x1=None,
                    bbox_y1=None,
                    bbox_x2=None,
                    bbox_y2=None,
                    frame_width=sample.width,
                    frame_height=sample.height,
                    crop_key=None,
                    crop_sha256=None,
                    crop_x1_px=None,
                    crop_y1_px=None,
                    crop_x2_px=None,
                    crop_y2_px=None,
                    crop_padding_ratio=None,
                    model_id=self.meta.model_key,
                    model_version=model_ver_short,
                    pipeline_version=job.pipeline_version,
                    expires_at=expires_at,
                )
                db.add(obs)
                await db.flush()
            elif obs.segment_id is None:
                obs.segment_id = seg.id

            has_vec = await db.scalar(
                select(VisualVectorV1.observation_id).where(
                    VisualVectorV1.observation_id == obs.id,
                    VisualVectorV1.model_key == self.meta.model_key,
                )
            )
            if has_vec is None:
                to_encode.append((obs, sample.rgb))
            else:
                committed_obs_count += 1

        # Reuse valid existing D.4 crop/event observations in this [start, end) window
        d4_rows = (
            await db.execute(
                select(VisualObservation).where(
                    VisualObservation.recording_id == recording.id,
                    VisualObservation.kind.in_(("crop", "event")),
                    VisualObservation.offset_us >= target_win.start_offset_us,
                    VisualObservation.offset_us < target_win.end_offset_us,
                )
            )
        ).scalars().all()
        for d4_obs in d4_rows:
            if d4_obs.segment_id is None:
                d4_obs.segment_id = seg.id
            has_vec = await db.scalar(
                select(VisualVectorV1.observation_id).where(
                    VisualVectorV1.observation_id == d4_obs.id,
                    VisualVectorV1.model_key == self.meta.model_key,
                )
            )
            if has_vec is not None:
                committed_obs_count += 1
                continue
            rgb: np.ndarray | None = None
            if d4_obs.crop_key:
                crop_path = resolve_storage_path(self.evidence_dir, d4_obs.crop_key)
                rgb = await asyncio.to_thread(_load_crop_rgb, crop_path)
            if rgb is None:
                decoded = await asyncio.to_thread(
                    decode_frame_at_offset,
                    media_path,
                    d4_obs.offset_us,
                    origin_pts_us=recording.origin_pts_us,
                )
                rgb = decoded.rgb
            to_encode.append((d4_obs, rgb))

        # Bounded batch encoding offloaded from event loop
        dialect = _dialect_name(db)
        for idx in range(0, len(to_encode), self.batch_size):
            chunk_pairs = to_encode[idx : idx + self.batch_size]
            batch_rgbs = [rgb for _, rgb in chunk_pairs]
            vecs = await asyncio.to_thread(self.encoder.encode_images, batch_rgbs)
            normed = validate_and_normalize_vectors(
                vecs,
                expected_count=len(chunk_pairs),
                expected_dim=self.meta.dimension,
            )
            for (obs, _), vec in zip(chunk_pairs, normed, strict=True):
                vec_payload = vec.tolist()
                if dialect == "postgresql":
                    stmt = (
                        pg_insert(VisualVectorV1)
                        .values(
                            observation_id=obs.id,
                            model_key=self.meta.model_key,
                            source_id=recording.source_id,
                            segment_id=seg.id,
                            recording_id=recording.id,
                            capture_at=obs.capture_at,
                            is_available=True,
                            checkpoint_digest=self.meta.checkpoint_digest,
                            preprocess_revision=self.meta.preprocess_revision,
                            tokenizer_revision=self.meta.tokenizer_revision,
                            embedding=vec_payload,
                        )
                        .on_conflict_do_nothing(index_elements=["observation_id", "model_key"])
                    )
                else:
                    stmt = (
                        sqlite_insert(VisualVectorV1)
                        .values(
                            observation_id=obs.id,
                            model_key=self.meta.model_key,
                            source_id=recording.source_id,
                            segment_id=seg.id,
                            recording_id=recording.id,
                            capture_at=obs.capture_at,
                            is_available=True,
                            checkpoint_digest=self.meta.checkpoint_digest,
                            preprocess_revision=self.meta.preprocess_revision,
                            tokenizer_revision=self.meta.tokenizer_revision,
                            embedding=vec_payload,
                        )
                        .on_conflict_do_nothing(index_elements=["observation_id", "model_key"])
                    )
                await db.execute(stmt)
                committed_obs_count += 1

        seg.committed_observations = committed_obs_count
        if len(decoded_samples) < len(target_win.sample_offsets_us):
            seg.state = "partial"
            seg.error_code = "partial_eof_samples"
            seg.error_message = (
                f"Decoded {len(decoded_samples)}/{len(target_win.sample_offsets_us)} scene samples"
            )
            await _upsert_indexed_coverage(
                db,
                recording=recording,
                start_at=target_win.capture_start,
                end_at=target_win.capture_end,
                start_offset_us=target_win.start_offset_us,
                end_offset_us=target_win.end_offset_us,
                pipeline_version=job.pipeline_version,
                status="gap",
                reason="partial_eof_samples",
            )
            await db.flush()
            return target_win.end_offset_us

        seg.state = "ready"
        await _upsert_indexed_coverage(
            db,
            recording=recording,
            start_at=target_win.capture_start,
            end_at=target_win.capture_end,
            start_offset_us=target_win.start_offset_us,
            end_offset_us=target_win.end_offset_us,
            pipeline_version=job.pipeline_version,
            status="available",
        )
        await db.flush()
        return target_win.end_offset_us
