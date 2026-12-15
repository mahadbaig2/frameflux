"""Bounded asynchronous stream session manager and WebSocket broadcast hub."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import cv2
import numpy as np
from fastapi import WebSocket
from sqlalchemy.exc import IntegrityError

from backend.app.core import settings
from backend.app.database import AsyncSessionLocal, EventEvidence, StreamSession, TemporalEvent
from vision.contracts import (
    LineConfig,
    PredictionMessage,
    SourceLifecycleState,
    StreamHealthContract,
    TemporalEventContract,
    TimeBase,
    ZoneConfig,
)
from vision.engine import VisionEngine
from vision.processing import FrameInput, rgb_to_bgr

logger = logging.getLogger("frameflux.streams")


@dataclass
class PendingFrame:
    """Single-slot replaceable frame waiting for inference."""

    frame: FrameInput
    received_monotonic: float


@dataclass
class ManagedSession:
    """Runtime state for an active processing session."""

    stream_id: UUID
    session_id: UUID
    source_name: str
    model_id: str
    display_threshold: float
    target_fps: float
    save_evidence: bool
    engine: VisionEngine
    state: SourceLifecycleState = SourceLifecycleState.STARTING
    pending: PendingFrame | None = None
    in_flight: bool = False
    last_source_us: int = -1
    frame_seq: int = 0
    dropped_frames: int = 0
    skipped_frames: int = 0
    completed_frames: int = 0
    media_room: Any = None
    media_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    failed_inferences: int = 0
    last_inference_ms: float = 0.0
    last_processing_ms: float = 0.0
    inference_fps: float = 0.0
    active_tracks: int = 0
    last_completed_wall: float = 0.0
    subscribers: set[WebSocket] = field(default_factory=set)
    _task: asyncio.Task[None] | None = None
    _wake: asyncio.Event = field(default_factory=asyncio.Event)
    _executor: ThreadPoolExecutor = field(default_factory=lambda: ThreadPoolExecutor(max_workers=1, thread_name_prefix="ff-vision"))
    _closed: bool = False


class SessionManager:
    """Manages active bounded VisionEngine sessions and WebSocket subscribers."""

    def __init__(self) -> None:
        self._sessions: dict[str, ManagedSession] = {}
        self._lock = asyncio.Lock()

    def list_active(self) -> list[dict[str, Any]]:
        return [
            {
                "session_id": str(s.session_id),
                "stream_id": str(s.stream_id),
                "source_name": s.source_name,
                "state": s.state.value,
                "model_id": s.model_id,
                "inference_fps": round(s.inference_fps, 2),
                "inference_ms": round(s.last_inference_ms, 2),
                "dropped_frames": s.dropped_frames,
                "skipped_frames": s.skipped_frames,
                "completed_frames": s.completed_frames,
                "active_tracks": s.active_tracks,
                "queue_depth": 1 if s.pending is not None else 0,
            }
            for s in self._sessions.values()
        ]

    def get(self, session_id: str) -> ManagedSession | None:
        return self._sessions.get(session_id)

    async def start_session(
        self,
        stream_id: UUID,
        source_name: str,
        model_id: str | None = None,
        display_threshold: float = 0.50,
        target_fps: float = 5.0,
        save_evidence: bool = False,
        zones: list[ZoneConfig] | None = None,
        lines: list[LineConfig] | None = None,
        session_id: UUID | None = None,
    ) -> ManagedSession:
        sid = session_id or uuid4()
        chosen_model = model_id or settings.default_model_id

        async with self._lock:
            if len(self._sessions) >= settings.max_concurrent_sessions:
                # Evict oldest session cleanly
                oldest_id = next(iter(self._sessions))
                await self._stop_unlocked(oldest_id, reason="evicted_capacity")

            engine = VisionEngine.from_model_id(
                model_id=chosen_model,
                device=settings.default_device,
                display_threshold=display_threshold,
                stream_id=stream_id,
                session_id=sid,
            )
            if zones is not None:
                engine.event_engine.zones = zones
            if lines is not None:
                engine.event_engine.lines = lines

            managed = ManagedSession(
                stream_id=stream_id,
                session_id=sid,
                source_name=source_name,
                model_id=chosen_model,
                display_threshold=display_threshold,
                target_fps=target_fps,
                save_evidence=save_evidence,
                engine=engine,
                state=SourceLifecycleState.RUNNING,
            )
            managed._task = asyncio.create_task(self._worker_loop(managed), name=f"session-{sid}")
            self._sessions[str(sid)] = managed
            return managed

    async def stop_session(self, session_id: str, reason: str = "stopped_by_user") -> bool:
        async with self._lock:
            return await self._stop_unlocked(session_id, reason=reason)

    async def _stop_unlocked(self, session_id: str, reason: str) -> bool:
        managed = self._sessions.pop(session_id, None)
        if managed is None:
            return False
        managed._closed = True
        async with managed.media_lock:
            if managed.media_room:
                await managed.media_room.disconnect()
        managed.state = SourceLifecycleState.STOPPED
        managed._wake.set()
        if managed._task is not None:
            managed._task.cancel()
            try:
                await managed._task
            except asyncio.CancelledError:
                pass
        # Cancelling an await does not stop native inference already running in the executor.
        await asyncio.to_thread(managed._executor.shutdown, wait=True, cancel_futures=True)
        closed_events = managed.engine.event_engine.close_session(max(0, managed.last_source_us))
        if closed_events:
            await self._persist_events(managed, closed_events, frame_rgb=None)
        managed.engine.close()

        async with AsyncSessionLocal() as db:
            row = await db.get(StreamSession, session_id)
            if row is not None:
                row.status = SourceLifecycleState.STOPPED.value
                row.termination_reason = reason
                row.stopped_at = datetime.now(UTC)
                await db.commit()
        return True

    async def submit_frame(
        self,
        session_id: str,
        rgb: np.ndarray,
        source_us: int,
        time_base: TimeBase = TimeBase.FILE_PTS,
        threshold: float | None = None,
    ) -> dict[str, Any]:
        """Submit a frame into the 1-slot replaceable buffer without blocking on inference."""
        managed = self._sessions.get(session_id)
        if managed is None or managed._closed:
            raise KeyError(f"Session {session_id} not active")

        if threshold is not None:
            managed.display_threshold = threshold
            managed.engine.display_threshold = threshold

        if source_us <= managed.last_source_us:
            managed.skipped_frames += 1
            return {"accepted": False, "reason": "out_of_order_or_duplicate"}

        managed.last_source_us = source_us
        managed.frame_seq += 1
        h, w = rgb.shape[:2]
        frame_in = FrameInput(
            rgb=rgb,
            width=w,
            height=h,
            frame_id=managed.frame_seq,
            source_us=source_us,
            session_id=managed.session_id,
            stream_id=managed.stream_id,
            time_base=time_base,
        )

        if managed.pending is not None:
            # Latest-frame replacement policy: drop waiting stale frame
            managed.dropped_frames += 1

        managed.pending = PendingFrame(frame=frame_in, received_monotonic=time.monotonic())
        managed._wake.set()
        return {
            "accepted": True,
            "frame_id": managed.frame_seq,
            "queue_depth": 1,
            "dropped_frames": managed.dropped_frames,
        }

    async def process_frame_sync(
        self,
        session_id: str,
        rgb: np.ndarray,
        source_us: int,
        time_base: TimeBase = TimeBase.FILE_PTS,
        threshold: float | None = None,
    ) -> dict[str, Any]:
        """Run inference in the session's worker executor and return immediate JSON for HTTP fallback."""
        managed = self._sessions.get(session_id)
        if managed is None or managed._closed:
            raise KeyError(f"Session {session_id} not active")

        if threshold is not None:
            managed.display_threshold = threshold
            managed.engine.display_threshold = threshold

        if source_us <= managed.last_source_us:
            managed.skipped_frames += 1
            raise ValueError("Out of order frame timestamp")

        managed.last_source_us = source_us
        managed.frame_seq += 1
        h, w = rgb.shape[:2]
        frame_in = FrameInput(
            rgb=rgb,
            width=w,
            height=h,
            frame_id=managed.frame_seq,
            source_us=source_us,
            session_id=managed.session_id,
            stream_id=managed.stream_id,
            time_base=time_base,
        )

        loop = asyncio.get_running_loop()
        managed.in_flight = True
        try:
            res = await loop.run_in_executor(managed._executor, managed.engine.process_frame, frame_in)
        finally:
            managed.in_flight = False

        await self._handle_result(managed, res.prediction, res.events, rgb)
        return {
            "prediction": res.prediction.model_dump(mode="json"),
            "events": [e.model_dump(mode="json") for e in res.events],
            "changed": bool(res.events),
            "ms": round(res.prediction.processing_ms),
        }

    async def _worker_loop(self, managed: ManagedSession) -> None:
        loop = asyncio.get_running_loop()
        while not managed._closed:
            await managed._wake.wait()
            managed._wake.clear()
            while managed.pending is not None and not managed._closed:
                item = managed.pending
                managed.pending = None
                managed.in_flight = True
                try:
                    res = await loop.run_in_executor(managed._executor, managed.engine.process_frame, item.frame)
                    await self._handle_result(managed, res.prediction, res.events, item.frame.rgb)
                except Exception as exc:
                    managed.failed_inferences += 1
                    managed.state = SourceLifecycleState.DEGRADED
                    logger.warning("Inference failure in session %s: %s", managed.session_id, exc)
                    await self._broadcast_health(managed, f"Inference error: {exc}")
                finally:
                    managed.in_flight = False

    async def _handle_result(
        self,
        managed: ManagedSession,
        prediction: PredictionMessage,
        events: list[TemporalEventContract],
        rgb: np.ndarray,
    ) -> None:
        now = time.monotonic()
        if managed.last_completed_wall > 0:
            dt = now - managed.last_completed_wall
            if dt > 0:
                managed.inference_fps = 1.0 / dt
        managed.last_completed_wall = now
        managed.completed_frames += 1
        managed.last_inference_ms = prediction.inference_ms
        managed.last_processing_ms = prediction.processing_ms
        managed.active_tracks = len(prediction.objects)
        managed.state = SourceLifecycleState.PROCESSING

        if events:
            await self._persist_events(managed, events, frame_rgb=rgb)

        await self._broadcast(managed, prediction.model_dump(mode="json"))
        for ev in events:
            await self._broadcast(managed, ev.model_dump(mode="json"))

    async def _persist_events(
        self,
        managed: ManagedSession,
        events: list[TemporalEventContract],
        frame_rgb: np.ndarray | None,
    ) -> None:
        expires_at = datetime.now(UTC) + timedelta(days=settings.event_retention_days)
        async with AsyncSessionLocal() as db:
            for ev in events:
                row = TemporalEvent(
                    id=str(ev.event_id),
                    stream_id=str(ev.stream_id),
                    session_id=str(ev.session_id),
                    source_name=managed.source_name,
                    track_id=ev.track_id,
                    event_type=ev.event_type.value,
                    object_class=ev.object_class,
                    first_observed_us=ev.first_observed_us,
                    last_observed_us=ev.last_observed_us,
                    confirmation_us=ev.confirmation_us,
                    committed_at=ev.committed_at,
                    hit_count=ev.hit_count,
                    confidence_mean=ev.confidence_mean,
                    confidence_max=ev.confidence_max,
                    rule_revision=ev.rule_revision,
                    model_id=ev.model_id,
                    model_version=ev.model_version,
                    geometry_id=ev.geometry_id,
                    geometry_name=ev.geometry_name,
                    coverage_status=ev.coverage_status.value,
                    gap_flag=ev.gap_flag,
                    reason=ev.reason,
                    idempotency_key=ev.idempotency_key,
                    expires_at=expires_at,
                )
                db.add(row)
                try:
                    await db.flush()
                except IntegrityError:
                    await db.rollback()
                    continue

                if managed.save_evidence and frame_rgb is not None:
                    await self._save_keyframe_evidence(db, managed, ev, frame_rgb)

            await db.commit()

    async def _save_keyframe_evidence(
        self,
        db: Any,
        managed: ManagedSession,
        ev: TemporalEventContract,
        frame_rgb: np.ndarray,
    ) -> None:
        settings.evidence_dir.mkdir(parents=True, exist_ok=True)
        # Check current storage quota
        current_bytes = sum(p.stat().st_size for p in settings.evidence_dir.rglob("*") if p.is_file())
        if current_bytes >= settings.max_evidence_bytes:
            return

        bgr = rgb_to_bgr(frame_rgb)
        ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 88])
        if not ok:
            return
        raw_bytes = buf.tobytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        ev_id = str(uuid4())
        rel_key = f"{managed.session_id}/{ev_id}.jpg"
        dest = settings.evidence_dir / rel_key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw_bytes)

        h, w = frame_rgb.shape[:2]
        caption = f"{ev.object_class} {ev.event_type.value} ({ev.confidence_max:.0%}) on {managed.source_name}"
        evidence = EventEvidence(
            id=ev_id,
            event_id=str(ev.event_id),
            kind="keyframe",
            status="ready",
            storage_key=rel_key,
            sha256=digest,
            size_bytes=len(raw_bytes),
            mime_type="image/jpeg",
            width=w,
            height=h,
            caption=caption,
            expires_at=datetime.now(UTC) + timedelta(days=settings.evidence_retention_days),
        )
        db.add(evidence)

    async def _broadcast_health(self, managed: ManagedSession, message: str = "") -> None:
        payload = StreamHealthContract(
            type="status",
            stream_id=managed.stream_id,
            session_id=managed.session_id,
            state=managed.state,
            inference_fps=managed.inference_fps,
            inference_ms=managed.last_inference_ms,
            dropped_frames=managed.dropped_frames,
            skipped_frames=managed.skipped_frames,
            active_tracks=managed.active_tracks,
            queue_depth=1 if managed.pending is not None else 0,
            message=message,
        ).model_dump(mode="json")
        await self._broadcast(managed, payload)

    async def _broadcast(self, managed: ManagedSession, payload: dict[str, Any]) -> None:
        if not managed.subscribers:
            return
        stale: list[WebSocket] = []
        for ws in list(managed.subscribers):
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)
        for ws in stale:
            managed.subscribers.discard(ws)

    async def shutdown_all(self) -> None:
        for sid in list(self._sessions.keys()):
            await self.stop_session(sid, reason="server_shutdown")


session_manager = SessionManager()
