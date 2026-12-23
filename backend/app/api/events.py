"""Temporal events query, filtering, export, and deletion endpoints."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.auth import Principal, require_admin, require_any_authenticated, require_source_access
from backend.app.database import StreamSession, TemporalEvent, get_db
from backend.app.database.models import SessionMedia, WarehouseScan

from .sources import upload_path

router = APIRouter(tags=["events"])


def playback_info(media: SessionMedia | None) -> dict[str, Any]:
    if media is None:
        return {"status": "unknown"}
    info = {"kind": media.kind, "fps": media.fps, "threshold": media.threshold}
    if media.kind == "live":
        return {**info, "status": "not_recorded"}
    if media.kind == "demo":
        return {**info, "status": "available", "url": "/demo.mp4"}
    if media.expires_at:
        expiry = media.expires_at.replace(tzinfo=UTC)
        info["expires_at"] = expiry.isoformat()
        if expiry <= datetime.now(UTC):
            return {**info, "status": "expired"}
    try:
        uid = UUID(media.upload_id or "")
        upload_path(uid)
    except (HTTPException, ValueError):
        return {**info, "status": "missing"}
    return {**info, "status": "available", "url": f"/api/v1/uploads/{uid}"}


def _serialize_event(row: TemporalEvent, media=None, session=None) -> dict[str, Any]:
    return {
        "id": row.id,
        "playback": playback_info(media),
        "config_revision": session.config_revision if session else None,
        "session_status": session.status if session else None,
        "termination_reason": session.termination_reason if session else None,
        "stream_id": row.stream_id,
        "session_id": row.session_id,
        "epoch_id": row.epoch_id,
        "source_name": row.source_name,
        "track_id": row.track_id,
        "event_type": row.event_type,
        "object_class": row.object_class,
        "first_observed_us": row.first_observed_us,
        "last_observed_us": row.last_observed_us,
        "confirmation_us": row.confirmation_us,
        "capture_at": row.capture_at.isoformat() if row.capture_at else None,
        "recording_id": row.recording_id,
        "clock_quality": row.clock_quality,
        "committed_at": row.committed_at.isoformat() if row.committed_at else None,
        "hit_count": row.hit_count,
        "confidence_mean": row.confidence_mean,
        "confidence_max": row.confidence_max,
        "rule_revision": row.rule_revision,
        "model_id": row.model_id,
        "model_version": row.model_version,
        "tracker_config_hash": row.tracker_config_hash,
        "detector_release_id": row.detector_release_id,
        "geometry_id": row.geometry_id,
        "geometry_name": row.geometry_name,
        "geometry_revision": row.geometry_revision,
        "coverage_status": row.coverage_status,
        "gap_flag": row.gap_flag,
        "reason": row.reason,
        "idempotency_key": row.idempotency_key,
    }


@router.get("/events")
async def list_events(
    session_id: str | None = None,
    stream_id: str | None = None,
    event_type: str | None = None,
    object_class: str | None = None,
    q: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    if stream_id:
        await require_source_access(db, principal, stream_id, action="event.list")
    stmt = (select(TemporalEvent, SessionMedia, StreamSession)
            .outerjoin(SessionMedia, SessionMedia.session_id == TemporalEvent.session_id)
            .outerjoin(StreamSession, StreamSession.id == TemporalEvent.session_id)
            .order_by(desc(TemporalEvent.committed_at), desc(TemporalEvent.id)))
    if not principal.is_admin:
        permitted = sorted(principal.permitted_source_ids or ())
        if not permitted:
            return []
        stmt = stmt.where(TemporalEvent.stream_id.in_(permitted))
    if since:
        stmt = stmt.where(TemporalEvent.committed_at >= since.astimezone(UTC))
    if until:
        stmt = stmt.where(TemporalEvent.committed_at < until.astimezone(UTC))
    if session_id:
        stmt = stmt.where(TemporalEvent.session_id == session_id)
    if stream_id:
        stmt = stmt.where(TemporalEvent.stream_id == stream_id)
    if event_type:
        stmt = stmt.where(TemporalEvent.event_type == event_type)
    if object_class:
        stmt = stmt.where(TemporalEvent.object_class == object_class)
    if q:
        pattern = f"%{q}%"
        stmt = stmt.where(
            or_(
                TemporalEvent.source_name.ilike(pattern),
                TemporalEvent.object_class.ilike(pattern),
                TemporalEvent.event_type.ilike(pattern),
                TemporalEvent.reason.ilike(pattern),
            )
        )
    stmt = stmt.offset(offset).limit(limit)
    return [_serialize_event(*record) for record in (await db.execute(stmt)).all()]


@router.get("/events/{event_id}")
async def get_event(
    event_id: str,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    row = await db.get(TemporalEvent, event_id)
    if row is None:
        raise HTTPException(404, "Event not found")
    await require_source_access(db, principal, row.stream_id, action="event.read")
    return _serialize_event(row, await db.get(SessionMedia, row.session_id), await db.get(StreamSession, row.session_id))


@router.delete("/events/{event_id}", status_code=204)
async def delete_event(
    event_id: str,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    row = await db.get(TemporalEvent, event_id)
    if row is None:
        raise HTTPException(404, "Event not found")
    await db.execute(delete(WarehouseScan).where(WarehouseScan.entry_event_id == event_id))
    await db.delete(row)
    await db.commit()


@router.delete("/events", status_code=204)
async def clear_events(
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    await db.execute(delete(WarehouseScan))
    await db.execute(delete(TemporalEvent))
    await db.commit()
