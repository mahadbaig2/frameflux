"""Archive segment recording control and listing endpoints."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import cv2
from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.auth import Principal, require_admin, require_any_authenticated, require_source_access
from backend.app.core import settings
from backend.app.database import CoverageInterval, IndexJob, Recording, VideoSource, VisualObservation, get_db
from backend.app.jobs import (
    InvalidJobStateError,
    JobNotFoundError,
    cancel_job,
    enqueue_index_job,
    get_job,
)
from backend.app.media.archive import ArchiveError, resolve_storage_path
from backend.app.media.contracts import SourceAdmissionError
from backend.app.media.coverage import query_source_coverage
from backend.app.media.playback import build_playback_response, validate_playable_recording
from backend.app.media.recorder import archive_recorder_manager
from backend.app.media.timestamps import (
    TimestampMappingError,
    capture_at_to_recording_offset,
    decode_frame_at_offset,
    recording_offset_to_capture_at,
    resolve_capture_timestamp,
)
from backend.app.streams.rtsp import (
    RtspAdmissionPolicy,
    RtspSourceConfig,
    SourceConflictError,
    sanitize_error,
)

router = APIRouter(tags=["recordings"])


class RecordingStartRequest(BaseModel):
    segment_seconds: int = Field(default=60, ge=2, le=3600)


class IndexJobRequest(BaseModel):
    pipeline_version: str = Field(default="warehouse-v1", min_length=1, max_length=128)
    max_attempts: int = Field(default=3, ge=1, le=20)


def _serialize_index_job(row: IndexJob) -> dict[str, Any]:
    return {
        "job_id": row.id,
        "source_id": row.source_id,
        "recording_id": row.recording_id,
        "idempotency_key": row.idempotency_key,
        "pipeline_version": row.pipeline_version,
        "status": row.status,
        "attempt_count": row.attempt_count,
        "max_attempts": row.max_attempts,
        "cursor_us": row.cursor_us,
        "available_at": row.available_at.isoformat() if row.available_at else None,
        "lease_owner": row.lease_owner,
        "lease_expires_at": row.lease_expires_at.isoformat() if row.lease_expires_at else None,
        "error_code": row.error_code,
        "error_message": row.error_message,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
    }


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
    _admin: Principal = Depends(require_admin),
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
async def stop_source_recording(
    source_id: str,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Idempotently stop archive segment recording for a source."""
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    await archive_recorder_manager.stop_recording(source_id)
    return {"source_id": source_id, "state": "stopped"}


@router.get("/sources/{source_id}/recording/status")
async def get_source_recording_status(
    source_id: str,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return current independent archive recorder status."""
    await require_source_access(db, principal, source_id, action="recording.status")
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
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List finalized archive segments and recorded coverage/gap intervals."""
    await require_source_access(db, principal, source_id, action="recording.list")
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


@router.get("/sources/{source_id}/coverage")
async def get_source_coverage(
    source_id: str,
    start: datetime = Query(...),
    end: datetime = Query(...),
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return distinct recorded vs indexed coverage and gaps for [start, end)."""
    await require_source_access(db, principal, source_id, action="coverage.read")
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    try:
        return await query_source_coverage(db, source_id, start, end)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/sources/{source_id}/playback/resolve")
async def resolve_source_playback(
    source_id: str,
    capture_at: datetime = Query(...),
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Resolve a UTC capture_at timestamp to a playable recording and offset_us."""
    await require_source_access(db, principal, source_id, action="recording.resolve")
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    try:
        res = await resolve_capture_timestamp(db, source_id, capture_at)
    except TimestampMappingError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {
        "source_id": source_id,
        "recording_id": res.recording_id,
        "epoch_id": res.epoch_id,
        "interval_id": res.interval_id,
        "offset_us": res.offset_us,
        "offset_s": round(res.offset_us / 1_000_000.0, 6),
        "capture_at": res.capture_at.isoformat(),
        "capture_start": res.capture_start.isoformat(),
        "capture_end": res.capture_end.isoformat(),
        "duration_us": res.duration_us,
        "clock_quality": res.clock_quality,
        "clock_basis": res.clock_basis,
        "estimated": res.estimated,
        "playback_url": f"{settings.api_prefix}/recordings/{res.recording_id}/playback",
        "frame_url": f"{settings.api_prefix}/recordings/{res.recording_id}/frame?offset_us={res.offset_us}",
    }


@router.get("/recordings/{recording_id}/playback")
async def playback_recording(
    recording_id: str,
    range_header: str | None = Header(default=None, alias="Range"),
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Serve range-capable MP4 playback for a ready, unexpired archive recording."""
    row = await db.get(Recording, recording_id)
    if row is not None:
        await require_source_access(db, principal, row.source_id, action="recording.playback")
    path = validate_playable_recording(row)
    assert row is not None
    return build_playback_response(row, path, range_header)


@router.get("/recordings/{recording_id}/frame")
async def extract_recording_frame(
    recording_id: str,
    offset_us: int | None = Query(default=None, ge=0),
    capture_at: datetime | None = Query(default=None),
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Decode and return the frame closest to offset_us or capture_at as JPEG."""
    row = await db.get(Recording, recording_id)
    if row is not None:
        await require_source_access(db, principal, row.source_id, action="recording.frame")
    path = validate_playable_recording(row)
    assert row is not None

    if capture_at is not None:
        try:
            mapped = capture_at_to_recording_offset(row, capture_at)
            target_us = mapped.offset_us
        except TimestampMappingError as exc:
            raise HTTPException(422, str(exc)) from exc
    elif offset_us is not None:
        try:
            recording_offset_to_capture_at(row, offset_us)
            target_us = offset_us
        except TimestampMappingError as exc:
            raise HTTPException(422, str(exc)) from exc
    else:
        target_us = 0

    try:
        match = await asyncio.to_thread(decode_frame_at_offset, path, target_us, row.origin_pts_us)
    except TimestampMappingError as exc:
        raise HTTPException(422, str(exc)) from exc

    from vision.processing import rgb_to_bgr

    ok, buf = cv2.imencode(".jpg", rgb_to_bgr(match.rgb), [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise HTTPException(500, "Failed to encode frame")

    cap_res = recording_offset_to_capture_at(row, min(max(0, match.actual_offset_us), row.duration_us))
    return Response(
        content=buf.tobytes(),
        media_type="image/jpeg",
        headers={
            "Cache-Control": "private, no-store",
            "X-FrameFlux-Recording-Id": row.id,
            "X-FrameFlux-Epoch-Id": row.epoch_id,
            "X-FrameFlux-Target-Offset-Us": str(match.target_offset_us),
            "X-FrameFlux-Actual-Offset-Us": str(match.actual_offset_us),
            "X-FrameFlux-Offset-Error-Us": str(match.offset_error_us),
            "X-FrameFlux-Capture-At": cap_res.capture_at.isoformat(),
            "X-FrameFlux-Clock-Quality": cap_res.clock_quality,
            "X-FrameFlux-Clock-Basis": cap_res.clock_basis,
        },
    )


@router.post("/recordings/{recording_id}/index", status_code=202)
async def enqueue_recording_index_job(
    recording_id: str,
    payload: IndexJobRequest = Body(default_factory=IndexJobRequest),
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Idempotently schedule a durable indexing job for a ready recording."""
    try:
        job = await enqueue_index_job(
            db,
            recording_id,
            pipeline_version=payload.pipeline_version,
            max_attempts=payload.max_attempts,
        )
    except JobNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except InvalidJobStateError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _serialize_index_job(job)


@router.get("/index-jobs/{job_id}")
async def get_index_job_status(
    job_id: str,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return durable index job state, lease owner, and committed cursor_us."""
    try:
        job = await get_job(db, job_id)
    except JobNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    await require_source_access(db, principal, job.source_id, action="index_job.read")
    return _serialize_index_job(job)


@router.post("/index-jobs/{job_id}/cancel")
async def cancel_index_job_endpoint(
    job_id: str,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Idempotently cancel an index job and fence active workers."""
    try:
        job = await cancel_job(db, job_id)
    except JobNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    return _serialize_index_job(job)


def _serialize_observation(row: VisualObservation) -> dict[str, Any]:
    return {
        "id": row.id,
        "observation_key": row.observation_key,
        "recording_id": row.recording_id,
        "source_id": row.source_id,
        "epoch_id": row.epoch_id,
        "session_id": row.session_id,
        "event_id": row.event_id,
        "segment_id": row.segment_id,
        "kind": row.kind,
        "selection_reason": row.selection_reason,
        "offset_us": row.offset_us,
        "capture_at": row.capture_at.isoformat() if row.capture_at else None,
        "clock_quality": row.clock_quality,
        "track_id": row.track_id,
        "object_class": row.object_class,
        "confidence": row.confidence,
        "bbox_xyxy": (
            [row.bbox_x1, row.bbox_y1, row.bbox_x2, row.bbox_y2]
            if row.bbox_x1 is not None
            else None
        ),
        "frame_width": row.frame_width,
        "frame_height": row.frame_height,
        "crop_sha256": row.crop_sha256,
        "crop_bounds_px": (
            [row.crop_x1_px, row.crop_y1_px, row.crop_x2_px, row.crop_y2_px]
            if row.crop_x1_px is not None
            else None
        ),
        "crop_padding_ratio": row.crop_padding_ratio,
        "crop_url": f"{settings.api_prefix}/observations/{row.id}/crop" if row.crop_key else None,
        "model_id": row.model_id,
        "model_version": row.model_version,
        "pipeline_version": row.pipeline_version,
        "tracker_config_hash": row.tracker_config_hash,
        "rule_revision": row.rule_revision,
        "geometry_revision": row.geometry_revision,
        "detector_release_id": row.detector_release_id,
    }


@router.get("/recordings/{recording_id}/observations")
async def list_recording_observations(
    recording_id: str,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List persisted traceable visual observations for a recording."""
    rec = await db.get(Recording, recording_id)
    if rec is None:
        raise HTTPException(404, "Recording not found")
    await require_source_access(db, principal, rec.source_id, action="observation.list")
    rows = (
        await db.execute(
            select(VisualObservation)
            .where(VisualObservation.recording_id == recording_id)
            .order_by(VisualObservation.offset_us.asc(), VisualObservation.id.asc())
        )
    ).scalars().all()
    return [_serialize_observation(r) for r in rows]


@router.get("/observations/{observation_id}/crop")
async def get_observation_crop(
    observation_id: str,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Serve a private padded crop JPEG for a persisted visual observation."""
    row = await db.get(VisualObservation, observation_id)
    if row is None:
        raise HTTPException(404, "Observation crop not found")
    await require_source_access(db, principal, row.source_id, action="observation.crop")
    if not row.crop_key:
        raise HTTPException(404, "Observation crop not found")
    if row.expires_at is not None and row.expires_at.replace(tzinfo=UTC) <= datetime.now(UTC):
        raise HTTPException(410, "Observation crop has expired")
    try:
        path = resolve_storage_path(settings.evidence_dir, row.crop_key)
    except ArchiveError as exc:
        raise HTTPException(404, "Invalid crop storage path") from exc
    if not path.is_file():
        raise HTTPException(404, "Observation crop file missing")
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "private, no-store",
            "X-FrameFlux-Observation-Id": row.id,
            "X-FrameFlux-Recording-Id": row.recording_id,
        },
    )
