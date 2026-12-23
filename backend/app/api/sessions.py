"""Session lifecycle, LiveKit grants, bounded frame ingest, and WebSocket live stream."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from io import BytesIO
from typing import Any, Literal
from uuid import UUID

import numpy as np
from fastapi import APIRouter, Body, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.auth import (
    Principal,
    authenticate_websocket,
    require_any_authenticated,
    require_operator_or_admin,
    require_source_access,
)
from backend.app.core import settings
from backend.app.database import AsyncSessionLocal, StreamSession, VideoSource, get_db
from backend.app.database.models import SessionMedia
from backend.app.streams import session_manager
from backend.app.streams.zones import load_effective_zones_for_source
from vision.contracts import LineConfig, TimeBase, ZoneConfig

router = APIRouter(tags=["sessions"])


class SessionStartRequest(BaseModel):
    model_id: str | None = None
    threshold: float = Field(default=0.55, ge=0.05, le=0.95)
    fps: float = Field(default=5.0, ge=1.0, le=30.0)
    time_base: TimeBase = TimeBase.FILE_PTS
    save_evidence: bool = False
    predecessor_id: str | None = None
    zones: list[ZoneConfig] = Field(default_factory=list)
    lines: list[LineConfig] = Field(default_factory=list)


@router.post("/sources/{source_id}/sessions", status_code=202)
async def start_session(
    source_id: str,
    payload: SessionStartRequest = Body(default_factory=SessionStartRequest),
    principal: Principal = Depends(require_operator_or_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await require_source_access(
        db,
        principal,
        source_id,
        allowed_roles=("admin", "operator"),
        action="session.start",
    )
    source = await db.get(VideoSource, source_id)
    if source is None:
        raise HTTPException(404, "Source not found")

    cfg = source.config_json or {}
    zones = payload.zones or await load_effective_zones_for_source(db, source)
    lines = payload.lines or [LineConfig.model_validate(ln) for ln in cfg.get("lines", [])]

    requested_model = payload.model_id
    if requested_model is None:
        cfg_model = cfg.get("model_id")
        if settings.detector_backend.strip().lower() == "roboflow" and cfg_model in (None, settings.default_model_id):
            requested_model = None
        else:
            requested_model = cfg_model or settings.default_model_id

    try:
        managed = await session_manager.start_session(
            stream_id=UUID(source.id),
            source_name=source.name,
            model_id=requested_model,
            display_threshold=payload.threshold,
            target_fps=payload.fps,
            save_evidence=payload.save_evidence or bool(cfg.get("save_evidence", False)),
            zones=zones,
            lines=lines,
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, "Vision worker unavailable") from exc

    row = StreamSession(
        id=str(managed.session_id),
        source_id=source.id,
        predecessor_id=payload.predecessor_id,
        config_revision=source.config_revision,
        model_id=managed.model_id,
        model_version=managed.model_version,
        tracker_config_hash=managed.tracker_config_hash,
        rule_config_hash=managed.rule_config_hash,
        detector_release_id=managed.detector_release_id,
        time_base=payload.time_base.value,
        status=managed.state.value,
    )
    source.status = "running"
    db.add(row)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        await session_manager.stop_session(str(managed.session_id), "registration_failed")
        raise

    return {
        "session_id": str(managed.session_id),
        "stream_id": str(managed.stream_id),
        "status": managed.state.value,
        "model_id": managed.model_id,
        "model_version": managed.model_version,
        "tracker_config_hash": managed.tracker_config_hash,
        "rule_config_hash": managed.rule_config_hash,
        "detector_release_id": managed.detector_release_id,
        "ws_path": f"{settings.api_prefix}/sessions/{managed.session_id}/live",
    }


@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    managed = session_manager.get(session_id)
    row = await db.get(StreamSession, session_id)
    if row is None and managed is None:
        raise HTTPException(404, "Session not found")
    source_id = str(managed.stream_id) if managed else row.source_id  # type: ignore[union-attr]
    await require_source_access(db, principal, source_id, action="session.read")
    return {
        "session_id": session_id,
        "status": managed.state.value if managed else (row.status if row else "stopped"),
        "model_id": managed.model_id if managed else (row.model_id if row else None),
        "inference_fps": round(managed.inference_fps, 2) if managed else 0.0,
        "inference_ms": round(managed.last_inference_ms, 2) if managed else 0.0,
        "dropped_frames": managed.dropped_frames if managed else 0,
        "skipped_frames": managed.skipped_frames if managed else 0,
        "completed_frames": managed.completed_frames if managed else 0,
        "transport": managed.media_kind if managed else None,
        "diagnostics": managed.diagnostics() if managed else None,
        "received_frames": managed.received_frames if managed else 0,
        "active_tracks": managed.active_tracks if managed else 0,
    }


@router.delete("/sessions/{session_id}")
async def stop_session(
    session_id: str,
    principal: Principal = Depends(require_operator_or_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    managed = session_manager.get(session_id)
    row = await db.get(StreamSession, session_id)
    if row is None and managed is None:
        raise HTTPException(404, "Session not found")
    source_id = str(managed.stream_id) if managed else row.source_id  # type: ignore[union-attr]
    await require_source_access(
        db,
        principal,
        source_id,
        allowed_roles=("admin", "operator"),
        action="session.stop",
    )
    stopped = await session_manager.stop_session(session_id, reason="stopped_by_user")
    if not stopped:
        if row is None:
            raise HTTPException(404, "Session not found")
        if row.stopped_at is None:
            row.status = "stopped"
            row.stopped_at = datetime.now(UTC)
            await db.commit()
    return {"session_id": session_id, "status": "stopped"}


@router.post("/sessions/{session_id}/grant")
async def create_livekit_grant(
    session_id: str,
    principal: Principal = Depends(require_operator_or_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Mint a short-lived room-scoped LiveKit token when LiveKit is configured."""
    managed = session_manager.get(session_id)
    if managed is None:
        raise HTTPException(404, "Active session not found")
    await require_source_access(
        db,
        principal,
        str(managed.stream_id),
        allowed_roles=("admin", "operator"),
        action="session.livekit_grant",
    )
    if not (settings.livekit_url and settings.livekit_api_key and settings.livekit_api_secret):
        return {
            "livekit_enabled": False,
            "mode": "unconfigured",
            "reason": "LiveKit server credentials not configured in environment.",
        }
    return {
        "livekit_enabled": True,
        "url": settings.livekit_url,
        "room": f"frameflux-{session_id}",
        "token": _grant(session_id, True, identity=_publisher_identity(principal, session_id)),
    }


def _publisher_identity(principal: Principal, sid: str) -> str:
    return f"{principal.username}-{sid[:8]}"


def _grant(sid: str, publisher: bool, *, identity: str | None = None) -> str:
    from livekit import api
    return (
        api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(identity or (f"browser-{sid[:8]}" if publisher else "worker"))
        .with_ttl(timedelta(minutes=10))
        .with_grants(api.VideoGrants(
            room_join=True, room=f"frameflux-{sid}", can_publish=publisher,
            can_publish_sources=["camera", "screen_share"] if publisher else None,
            can_subscribe=not publisher, can_publish_data=False,
        )).to_jwt()
    )


class MediaInput(BaseModel):
    kind: Literal["live", "demo", "file"]
    track_sid: str | None = Field(None, pattern=r"^TR_[a-zA-Z0-9_-]{1,100}$")
    upload_id: UUID | None = None


@router.post("/sessions/{session_id}/media")
async def attach_media(
    session_id: str,
    media: MediaInput,
    principal: Principal = Depends(require_operator_or_admin),
    db: AsyncSession = Depends(get_db),
):
    managed = session_manager.get(session_id)
    if not managed:
        raise HTTPException(404, "Session ended")
    await require_source_access(
        db,
        principal,
        str(managed.stream_id),
        allowed_roles=("admin", "operator"),
        action="session.attach_media",
    )
    async with managed.media_lock:
        if managed.media_kind or managed._closed or managed.frame_seq:
            raise HTTPException(409, "Input already selected or session ended")
        expires_at = None
        if media.kind == "live":
            if not media.track_sid or not settings.livekit_url:
                raise HTTPException(422, "LiveKit video track required")
            args = ("join", managed.target_fps, settings.livekit_url, _grant(session_id, False),
                    _publisher_identity(principal, session_id), media.track_sid)
        else:
            path = "public/demo.mp4"
            if media.kind == "file":
                from .sources import upload_path
                video_file = upload_path(media.upload_id)
                expires_at = datetime.fromtimestamp(video_file.stat().st_mtime + 3600, UTC)
                path = str(video_file)
            args = ("file", path)
        managed.media_kind = media.kind
        try:
            attached = await asyncio.to_thread(managed.engine.call, *args)
            if media.kind != "live":
                managed.input_rate = float(attached)
        except RuntimeError as exc:
            raise HTTPException(503, "Media connection failed") from exc
        db.add(SessionMedia(
            session_id=session_id, kind=media.kind,
            upload_id=str(media.upload_id) if media.kind == "file" else None,
            expires_at=expires_at, fps=managed.target_fps, threshold=managed.display_threshold,
        ))
        await db.commit()
        managed.media_expires = expires_at
        managed.last_heartbeat = time.monotonic()
        managed.media_task = asyncio.create_task(session_manager.consume(managed))
        return {"transport": media.kind}


def _decode_jpeg_to_rgb(data: bytes) -> np.ndarray:
    if len(data) > 2_000_000:
        raise HTTPException(413, "Frame payload too large")
    try:
        with Image.open(BytesIO(data), formats=["JPEG"]) as im:
            if im.width > 1920 or im.height > 1080:
                raise ValueError("Frame dimensions exceed 1080p limit")
            return np.asarray(im.convert("RGB"), dtype=np.uint8)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, f"Invalid JPEG frame: {exc}") from exc


@router.post("/sessions/{session_id}/frame")
async def ingest_frame(
    session_id: str,
    t: float = Query(ge=0.0, le=864000.0),
    threshold: float = Query(default=0.55, ge=0.05, le=0.95),
    time_base: TimeBase = Query(default=TimeBase.FILE_PTS),
    mode: Literal["sync", "async"] = Query(default="sync"),
    data: bytes = Body(media_type="image/jpeg"),
    principal: Principal = Depends(require_operator_or_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    managed = session_manager.get(session_id)
    if managed is not None:
        await require_source_access(
            db,
            principal,
            str(managed.stream_id),
            allowed_roles=("admin", "operator"),
            action="session.ingest_frame",
        )
    rgb = _decode_jpeg_to_rgb(data)
    source_us = round(t * 1_000_000)
    try:
        if mode == "async":
            return await session_manager.submit_frame(
                session_id=session_id,
                rgb=rgb,
                source_us=source_us,
                time_base=time_base,
                threshold=threshold,
            )
        return await session_manager.process_frame_sync(
            session_id=session_id,
            rgb=rgb,
            source_us=source_us,
            time_base=time_base,
            threshold=threshold,
        )
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


async def _verify_ws_still_authorized(websocket: WebSocket, stream_id: str) -> tuple[bool, int, str]:
    """Re-verify WebSocket session validity and live camera permission."""
    async with AsyncSessionLocal() as db:
        principal = await authenticate_websocket(websocket, db)
        if principal is None:
            return False, 4401, "Session expired or revoked"
        try:
            await require_source_access(
                db,
                principal,
                stream_id,
                action="session.live_ws_recheck",
            )
        except HTTPException:
            return False, 4403, "Camera access revoked"
    return True, 0, ""


@router.websocket("/sessions/{session_id}/live")
async def session_live_ws(websocket: WebSocket, session_id: str) -> None:
    if websocket.headers.get("origin") not in (*settings.allowed_origins, None):
        await websocket.close(code=4403)
        return

    async with AsyncSessionLocal() as db:
        principal = await authenticate_websocket(websocket, db)
        if principal is None:
            await websocket.close(code=4401, reason="Authentication required")
            return
        managed = session_manager.get(session_id)
        if managed is None:
            await websocket.close(code=4404, reason="Session not found")
            return
        try:
            await require_source_access(
                db,
                principal,
                str(managed.stream_id),
                action="session.live_ws",
            )
        except HTTPException:
            await websocket.close(code=4403, reason="Access denied")
            return

    await websocket.accept()
    managed.subscribers.add(websocket)
    reauth_interval = max(0.05, float(settings.ws_reauth_interval_s))
    last_reauth = time.monotonic()
    try:
        await websocket.send_json(
            {
                "v": 1,
                "type": "status",
                "session_id": session_id,
                "stream_id": str(managed.stream_id),
                "state": managed.state.value,
                "model_id": managed.model_id,
                "model_version": managed.model_version,
            }
        )
        while True:
            remaining = max(0.05, reauth_interval - (time.monotonic() - last_reauth))
            try:
                msg = await asyncio.wait_for(websocket.receive_text(), timeout=remaining)
            except TimeoutError:
                ok, close_code, close_reason = await _verify_ws_still_authorized(
                    websocket, str(managed.stream_id)
                )
                last_reauth = time.monotonic()
                if not ok:
                    await websocket.close(code=close_code, reason=close_reason)
                    return
                continue

            if time.monotonic() - last_reauth >= reauth_interval:
                ok, close_code, close_reason = await _verify_ws_still_authorized(
                    websocket, str(managed.stream_id)
                )
                last_reauth = time.monotonic()
                if not ok:
                    await websocket.close(code=close_code, reason=close_reason)
                    return

            managed.last_heartbeat = time.monotonic()
            if msg.startswith("{") and len(msg) < 100 and managed.media_kind in ("demo", "file"):
                try:
                    t = float(json.loads(msg)["position"])
                    if 0 <= t <= 864000:
                        if managed.position is not None:
                            managed.dropped_frames += 1
                            managed.queue_high_water = 1
                        managed.position = t
                except (KeyError, TypeError, ValueError):
                    continue
            if msg == "ping":
                await websocket.send_json({"v": 1, "type": "heartbeat", "session_id": session_id})
    except WebSocketDisconnect:
        pass
    finally:
        managed.subscribers.discard(websocket)
        if not managed.subscribers and not managed._closed:
            await session_manager.stop_session(session_id, "socket_interrupted")
