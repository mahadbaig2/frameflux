"""Archive segment recording control and listing endpoints."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import settings
from backend.app.database import CoverageInterval, Recording, VideoSource, get_db
from backend.app.media.contracts import SourceAdmissionError
from backend.app.media.recorder import archive_recorder_manager
from backend.app.streams.rtsp import (
    RtspAdmissionPolicy,
    RtspSourceConfig,
    SourceConflictError,
    sanitize_error,
)

router = APIRouter(tags=["recordings"])


class RecordingStartRequest(BaseModel):
    segment_seconds: int = Field(default=60, ge=2, le=3600)


def _serialize_recording(row: Recording) -> dict[str, Any]:
    return {
        "id": row.id,
        "source_id": row.source_id,
        "epoch_id": row.epoch_id,
        "storage_key": row.storage_key,
        "capture_start": row.capture_start.isoformat() if row.capture_start else None,
        "capture_end": row.capture_end.isoformat() if row.capture_end else None,
        "origin_pts_us": row.origin_pts_us,
        "duration_us": row.duration_us,
        "clock_quality": row.clock_quality,
        "codec": row.codec,
        "width": row.width,
        "height": row.height,
        "fps": row.fps,
        "byte_size": row.byte_size,
        "sha256": row.sha256,
        "status": row.status,
        "error_reason": row.error_reason,
    }


def _serialize_coverage(row: CoverageInterval) -> dict[str, Any]:
    return {
        "id": row.id,
        "source_id": row.source_id,
        "epoch_id": row.epoch_id,
        "kind": row.kind,
        "start_at": row.start_at.isoformat() if row.start_at else None,
        "end_at": row.end_at.isoformat() if row.end_at else None,
        "status": row.status,
        "reason": row.reason,
        "recording_id": row.recording_id,
    }


@router.post("/sources/{source_id}/recording/start", status_code=202)
async def start_source_recording(
    source_id: str,
    payload: RecordingStartRequest = Body(default_factory=RecordingStartRequest),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Start independent RTSP archive segment recording for a configured source."""
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    if row.source_type != "rtsp" or not row.uri:
        raise HTTPException(422, "Archive recording is supported only for configured RTSP sources")

    cfg = row.config_json or {}
    rtsp_cfg = RtspSourceConfig(
        url=row.uri,
        secret_ref=cfg.get("secret_ref"),
        connect_timeout_s=float(cfg.get("connect_timeout_s", 5.0)),
        read_timeout_s=float(cfg.get("read_timeout_s", 5.0)),
        probe_timeout_s=float(cfg.get("probe_timeout_s", 15.0)),
        synthetic_replay=bool(cfg.get("synthetic_replay", False)),
    )
    try:
        runner = await archive_recorder_manager.start_recording(
            UUID(row.id),
            rtsp_cfg,
            segment_seconds=payload.segment_seconds or settings.recording_segment_seconds,
            policy=RtspAdmissionPolicy(),
        )
    except SourceConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except SourceAdmissionError as exc:
        raise HTTPException(422, sanitize_error(str(exc))) from exc
    return runner.status_dict()


@router.post("/sources/{source_id}/recording/stop")
async def stop_source_recording(source_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Idempotently stop archive segment recording for a source."""
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    await archive_recorder_manager.stop_recording(source_id)
    return {"source_id": source_id, "state": "stopped"}


@router.get("/sources/{source_id}/recording/status")
async def get_source_recording_status(source_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Return current independent archive recorder status."""
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    runner = archive_recorder_manager.get(source_id)
    if runner is not None:
        return runner.status_dict()
    return {"source_id": source_id, "state": "idle"}


@router.get("/sources/{source_id}/recordings")
async def list_source_recordings(
    source_id: str,
    include_non_ready: bool = False,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List finalized archive segments and recorded coverage/gap intervals."""
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")

    stmt = select(Recording).where(Recording.source_id == source_id)
    if not include_non_ready:
        stmt = stmt.where(Recording.status == "ready")
    recs = (await db.execute(stmt.order_by(Recording.capture_start.asc()))).scalars().all()
    covs = (
        await db.execute(
            select(CoverageInterval)
            .where(CoverageInterval.source_id == source_id, CoverageInterval.kind == "recorded")
            .order_by(CoverageInterval.start_at.asc())
        )
    ).scalars().all()
    return {
        "source_id": source_id,
        "recordings": [_serialize_recording(r) for r in recs],
        "coverage_intervals": [_serialize_coverage(c) for c in covs],
    }
