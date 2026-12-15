"""Session lifecycle, LiveKit grants, bounded frame ingest, and WebSocket live stream."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from io import BytesIO
from typing import Any, Literal
from uuid import UUID

import numpy as np
from fastapi import APIRouter, Body, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import settings
from backend.app.database import StreamSession, VideoSource, get_db
from backend.app.streams import session_manager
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
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    source = await db.get(VideoSource, source_id)
    if source is None:
        raise HTTPException(404, "Source not found")

    cfg = source.config_json or {}
    zones = payload.zones or [ZoneConfig.model_validate(z) for z in cfg.get("zones", [])]
    lines = payload.lines or [LineConfig.model_validate(ln) for ln in cfg.get("lines", [])]

    managed = await session_manager.start_session(
        stream_id=UUID(source.id),
        source_name=source.name,
        model_id=payload.model_id or cfg.get("model_id") or settings.default_model_id,
        display_threshold=payload.threshold,
        target_fps=payload.fps,
        save_evidence=payload.save_evidence or bool(cfg.get("save_evidence", False)),
        zones=zones,
        lines=lines,
    )

    row = StreamSession(
        id=str(managed.session_id),
        source_id=source.id,
        predecessor_id=payload.predecessor_id,
        config_revision=source.config_revision,
        model_id=managed.model_id,
        model_version=managed.engine.detector.model_version,
        time_base=payload.time_base.value,
        status=managed.state.value,
    )
    source.status = "running"
    db.add(row)
    await db.commit()

    return {
        "session_id": str(managed.session_id),
        "stream_id": str(managed.stream_id),
        "status": managed.state.value,
        "model_id": managed.model_id,
        "model_version": managed.engine.detector.model_version,
        "ws_path": f"{settings.api_prefix}/sessions/{managed.session_id}/live",
    }


@router.get("/sessions/{session_id}")
async def get_session(session_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    managed = session_manager.get(session_id)
    row = await db.get(StreamSession, session_id)
    if row is None and managed is None:
        raise HTTPException(404, "Session not found")
    return {
        "session_id": session_id,
        "status": managed.state.value if managed else (row.status if row else "stopped"),
        "model_id": managed.model_id if managed else (row.model_id if row else None),
        "inference_fps": round(managed.inference_fps, 2) if managed else 0.0,
        "inference_ms": round(managed.last_inference_ms, 2) if managed else 0.0,
        "dropped_frames": managed.dropped_frames if managed else 0,
        "skipped_frames": managed.skipped_frames if managed else 0,
        "completed_frames": managed.completed_frames if managed else 0,
        "active_tracks": managed.active_tracks if managed else 0,
    }


@router.delete("/sessions/{session_id}")
async def stop_session(session_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    stopped = await session_manager.stop_session(session_id, reason="stopped_by_user")
    if not stopped:
        row = await db.get(StreamSession, session_id)
        if row is None:
            raise HTTPException(404, "Session not found")
        row.status = "stopped"
        row.stopped_at = datetime.now(UTC)
        await db.commit()
    return {"session_id": session_id, "status": "stopped"}


@router.post("/sessions/{session_id}/grant")
async def create_livekit_grant(session_id: str) -> dict[str, Any]:
    """Mint a short-lived room-scoped LiveKit token when LiveKit is configured."""
    managed = session_manager.get(session_id)
    if managed is None:
        raise HTTPException(404, "Active session not found")
    if not (settings.livekit_url and settings.livekit_api_key and settings.livekit_api_secret):
        return {
            "livekit_enabled": False,
            "mode": "websocket_http_fallback",
            "reason": "LiveKit server credentials not configured in environment.",
        }
    from livekit import api as lk_api
    from livekit import rtc

    room_name = f"frameflux-{session_id}"
    browser = f"browser-{session_id[:8]}"

    def grant(identity: str) -> str:
        return (
            lk_api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
            .with_identity(identity)
            .with_ttl(timedelta(minutes=10))
            .with_grants(lk_api.VideoGrants(room_join=True, room=room_name, can_publish=False,
                                            can_publish_data=True))
            .to_jwt()
        )

    async with managed.media_lock:
        if session_manager.get(session_id) is not managed:
            raise HTTPException(404, "Session ended")
        if managed.media_room is None:
            room = rtc.Room()
            pending: set[asyncio.Task] = set()

            async def infer(reader: rtc.ByteStreamReader) -> None:
                try:
                    async with asyncio.timeout(10):
                        frame = bytearray()
                        async for chunk in reader:
                            if len(frame) + len(chunk) > 2_000_000:
                                return
                            frame.extend(chunk)
                        t = float(reader.info.name.removesuffix(".jpg"))
                        if not 0 <= t <= 864000:
                            return
                        result = await session_manager.process_frame_sync(
                            session_id=session_id, rgb=_decode_jpeg_to_rgb(bytes(frame)),
                            source_us=round(t * 1_000_000), time_base=TimeBase.FILE_PTS,
                            threshold=managed.display_threshold,
                        )
                        if session_manager.get(session_id) is not managed:
                            return
                        await room.local_participant.send_text(
                            json.dumps(result), topic="prediction",
                            destination_identities=[browser], compress=False,
                        )
                except Exception:
                    logging.exception("LiveKit frame failed")

            def receive(reader: rtc.ByteStreamReader, identity: str) -> None:
                if identity == browser and not pending:
                    task = asyncio.create_task(infer(reader))
                    pending.add(task)
                    task.add_done_callback(pending.discard)

            room.register_byte_stream_handler("frame", receive)
            try:
                await asyncio.wait_for(room.connect(settings.livekit_url, grant("worker")), 12)
            except Exception as exc:
                await room.disconnect()
                raise HTTPException(503, "LiveKit worker unavailable") from exc
            managed.media_room = room

    token = grant(browser)
    return {
        "livekit_enabled": True,
        "url": settings.livekit_url,
        "room": f"frameflux-{session_id}",
        "token": token,
    }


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
) -> dict[str, Any]:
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


@router.websocket("/sessions/{session_id}/live")
async def session_live_ws(websocket: WebSocket, session_id: str) -> None:
    managed = session_manager.get(session_id)
    if managed is None:
        await websocket.close(code=4404, reason="Session not found")
        return

    await websocket.accept()
    managed.subscribers.add(websocket)
    try:
        await websocket.send_json(
            {
                "v": 1,
                "type": "status",
                "session_id": session_id,
                "stream_id": str(managed.stream_id),
                "state": managed.state.value,
                "model_id": managed.model_id,
                "model_version": managed.engine.detector.model_version,
            }
        )
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_json({"v": 1, "type": "heartbeat", "session_id": session_id})
    except WebSocketDisconnect:
        pass
    finally:
        managed.subscribers.discard(websocket)
