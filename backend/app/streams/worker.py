"""Bounded asynchronous stream session manager and WebSocket broadcast hub."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any
from uuid import UUID, uuid4

import cv2
import numpy as np
from fastapi import WebSocket
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import settings
from backend.app.database import (
    AsyncSessionLocal,
    CoverageInterval,
    EventEvidence,
    Recording,
    StreamSession,
    TemporalEvent,
    VideoSource,
)
from backend.app.media.contracts import FramePacket
from backend.app.media.timestamps import (
    TimestampMappingError,
    ensure_utc,
    recording_offset_to_capture_at,
    timedelta_to_us,
)
from backend.app.memory import EMBEDDING_MODEL_ID, compute_image_embedding
from vision.contracts import (
    LineConfig,
    PredictionMessage,
    SourceLifecycleState,
    StreamHealthContract,
    TemporalEventContract,
    TimeBase,
    ZoneConfig,
)
from vision.processing import FrameInput, rgb_to_bgr

from .process import VisionProcess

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
    engine: VisionProcess
    model_version: str
    tracker_config_hash: str | None = None
    rule_config_hash: str | None = None
    detector_release_id: str | None = None
    state: SourceLifecycleState = SourceLifecycleState.STARTING
    pending: PendingFrame | None = None
    in_flight: bool = False
    last_source_us: int = -1
    epoch_id: UUID | None = None
    epoch_origin_utc: datetime | None = None
    clock_quality: str = "unknown"
    frame_seq: int = 0
    dropped_frames: int = 0
    skipped_frames: int = 0
    completed_frames: int = 0
    media_task: asyncio.Task | None = None
    cleanup: asyncio.Task | None = None
    media_kind: str = ""
    media_expires: datetime | None = None
    input_rate: float = 0.0
    queued_samples: int = 0
    persistence_retries: int = 0
    lost_events: int = 0
    queue_high_water: int = 0
    timings: deque = field(default_factory=lambda: deque(maxlen=150))
    position: float | None = None
    received_frames: int = 0
    last_heartbeat: float = field(default_factory=time.monotonic)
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
    _closed: bool = False


    def diagnostics(self) -> dict[str, Any]:
        samples = list(self.timings)
        input_rate = self.input_rate
        effective = 0.0
        p50 = p95 = age = 0.0
        if samples:
            p50, p95 = np.percentile([s[2] for s in samples], (50, 95))
            age = np.percentile([s[3] for s in samples], 95)
        if len(samples) >= 2:
            dt = max(0.001, samples[-1][0] - samples[0][0])
            effective = (len(samples) - 1) / dt
            if self.media_kind == "live":
                input_rate = (samples[-1][1] - samples[0][1]) / dt
        depth = int(self.pending is not None or self.position is not None or self.queued_samples > 0)
        self.queue_high_water = max(self.queue_high_water, depth)
        return {
            "transport": self.media_kind or "http",
            "input_fps": round(input_rate, 2),
            "effective_fps": round(effective, 2),
            "target_fps": self.target_fps,
            "inference_p50_ms": round(float(p50), 2),
            "inference_p95_ms": round(float(p95), 2),
            "worker_p95_ms": round(float(age), 2),
            "window_samples": len(samples),
            "queue_depth": depth,
            "queue_high_water": self.queue_high_water,
            "in_flight": self.in_flight,
            "failed_inferences": self.failed_inferences,
            "persistence_retries": self.persistence_retries,
            "lost_events": self.lost_events,
            "received_frames": self.received_frames,
            "completed_frames": self.completed_frames,
            "skipped_frames": self.skipped_frames,
            "dropped_frames": self.dropped_frames,
            "worker_alive": self.engine.process.is_alive(),
            "last_result_ms_ago": round((time.monotonic()-self.last_completed_wall)*1000)
                if self.last_completed_wall else None,
        }


class SessionManager:
    """Manages active bounded VisionEngine sessions and WebSocket subscribers."""

    def __init__(self) -> None:
        self._sessions: dict[str, ManagedSession] = {}
        self._lock = asyncio.Lock()
        self._idle: VisionProcess | None = None

    def prewarm(self):
        if self._idle is None or not self._idle.process.is_alive():
            self._idle = VisionProcess()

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
                **s.diagnostics(),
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
        use_roboflow_default = model_id is None and settings.detector_backend.strip().lower() == "roboflow"
        chosen_model = (
            f"roboflow:{settings.roboflow_model_id}"
            if use_roboflow_default
            else (model_id or settings.default_model_id)
        )
        extra: dict[str, Any] = {}
        if use_roboflow_default or chosen_model.lower() == "roboflow" or chosen_model.lower().startswith("roboflow:"):
            extra = {
                "backend": "roboflow",
                "endpoint": settings.roboflow_endpoint,
                "timeout_s": settings.roboflow_timeout_s,
                "api_key_env": settings.roboflow_api_key_env,
            }

        async with self._lock:
            if self._sessions:
                raise ValueError("Another session is active. Stop it before starting a new input.")
            self.prewarm()
            engine, self._idle = self._idle, None
            options = dict(
                model_id=chosen_model,
                device=settings.default_device,
                display_threshold=display_threshold,
                target_fps=target_fps,
                detector_release_id=settings.detector_release_id,
                stream_id=stream_id,
                session_id=sid,
                extra=extra,
            )
            try:
                load_meta = await asyncio.to_thread(engine.call, "load", options, zones, lines)
            except BaseException:
                await asyncio.to_thread(engine.kill)
                raise

            if isinstance(load_meta, dict):
                version = str(load_meta.get("model_version") or "unknown")
                tracker_config_hash = load_meta.get("tracker_config_hash")
                rule_config_hash = load_meta.get("rule_config_hash")
                detector_release_id = load_meta.get("detector_release_id")
            else:
                version = str(load_meta)
                tracker_config_hash = None
                rule_config_hash = None
                detector_release_id = settings.detector_release_id

            managed = ManagedSession(
                stream_id=stream_id,
                session_id=sid,
                source_name=source_name,
                model_id=chosen_model,
                display_threshold=display_threshold,
                target_fps=target_fps,
                save_evidence=save_evidence,
                engine=engine,
                model_version=version,
                tracker_config_hash=tracker_config_hash,
                rule_config_hash=rule_config_hash,
                detector_release_id=detector_release_id,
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
            if managed.media_task:
                managed.media_task.cancel()
                await asyncio.gather(managed.media_task, return_exceptions=True)
        managed.state = SourceLifecycleState.STOPPED
        managed._wake.set()
        if managed._task is not None:
            managed._task.cancel()
            try:
                await managed._task
            except asyncio.CancelledError:
                pass
        try:
            closed_events = await asyncio.wait_for(
                asyncio.to_thread(managed.engine.call, "close", max(0, managed.last_source_us)), 2)
            self._idle = managed.engine
        except (RuntimeError, TimeoutError, ValueError):
            await asyncio.to_thread(managed.engine.kill)
            closed_events = []
            reason = "worker_interrupted"
        if closed_events:
            await self._persist_events(managed, closed_events, frame_rgb=None)

        async with AsyncSessionLocal() as db:
            row = await db.get(StreamSession, session_id)
            if row is not None:
                source = await db.get(VideoSource, row.source_id)
                if source:
                    source.status = "idle"
                row.status = "interrupted" if "interrupt" in reason else SourceLifecycleState.STOPPED.value
                row.termination_reason = reason
                row.stopped_at = datetime.now(UTC)
                await db.commit()
        return True

    async def submit_packet(
        self,
        session_id: str,
        packet: FramePacket,
        threshold: float | None = None,
    ) -> dict[str, Any]:
        """Submit a FramePacket into the 1-slot replaceable buffer, resetting tracking on new epoch."""
        managed = self._sessions.get(session_id)
        if managed is None or managed._closed:
            raise KeyError(f"Session {session_id} not active")

        managed.last_heartbeat = time.monotonic()
        if threshold is not None:
            managed.display_threshold = threshold

        if managed.epoch_id != packet.epoch_id:
            if managed.epoch_id is not None:
                closed_events = await asyncio.to_thread(managed.engine.call, "reset_session", None)
                if closed_events:
                    await self._persist_events(managed, closed_events, frame_rgb=None)
            managed.epoch_id = packet.epoch_id
            managed.epoch_origin_utc = None
            managed.last_source_us = -1
            managed.frame_seq = 0

        if packet.source_pts_us <= managed.last_source_us:
            managed.skipped_frames += 1
            return {"accepted": False, "reason": "out_of_order_or_duplicate"}

        managed.last_source_us = packet.source_pts_us
        managed.frame_seq = packet.seq
        managed.clock_quality = packet.clock_quality.value
        frame_in = packet.to_frame_input(managed.session_id)

        if managed.pending is not None:
            managed.dropped_frames += 1

        managed.pending = PendingFrame(frame=frame_in, received_monotonic=packet.received_monotonic)
        managed._wake.set()
        return {
            "accepted": True,
            "epoch_id": str(packet.epoch_id),
            "frame_id": managed.frame_seq,
            "queue_depth": 1,
            "dropped_frames": managed.dropped_frames,
        }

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

        managed.last_heartbeat = time.monotonic()
        if managed.media_kind:
            raise ValueError("Session already owns a media input")
        if threshold is not None:
            managed.display_threshold = threshold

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

        managed.last_heartbeat = time.monotonic()
        if managed.media_kind:
            raise ValueError("Session already owns a media input")
        if managed.in_flight or managed.pending is not None:
            raise ValueError("One frame is already in flight")
        if threshold is not None:
            managed.display_threshold = threshold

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
            res = await loop.run_in_executor(None, partial(managed.engine.call, "frame", frame_in, managed.display_threshold))
        finally:
            managed.in_flight = False

        await self._handle_result(managed, res.prediction, res.events, rgb)
        return {
            "prediction": res.prediction.model_dump(mode="json"),
            "events": [e.model_dump(mode="json") for e in res.events],
            "changed": bool(res.events),
            "ms": round(res.prediction.processing_ms),
        }

    async def consume(self, managed: ManagedSession) -> None:
        live = managed.media_kind == "live"
        try:
            while not managed._closed:
                if managed.media_expires and datetime.now(UTC) >= managed.media_expires:
                    raise RuntimeError("Upload expired")
                if time.monotonic() - managed.last_heartbeat > 20:
                    raise RuntimeError("Monitor heartbeat expired")
                if not live and managed.position is None:
                    await asyncio.sleep(0.01)
                    continue
                position, managed.position = managed.position, None
                managed.in_flight = True
                try:
                    data = await asyncio.to_thread(managed.engine.call, "live" if live else "position",
                                                   position, managed.save_evidence)
                except RuntimeError:
                    managed.failed_inferences += 1
                    raise
                finally:
                    managed.in_flight = False
                if not data or managed._closed:
                    continue
                result, rgb, counters, age = data
                if counters:
                    managed.received_frames, managed.skipped_frames, managed.dropped_frames, managed.queued_samples = counters
                    if managed.dropped_frames:
                        managed.queue_high_water = 1
                else:
                    managed.received_frames = result.prediction.frame_id + managed.dropped_frames
                prediction = result.prediction.model_copy(update={"worker_age_ms": age})
                managed.last_source_us = prediction.source_us
                await self._handle_result(managed, prediction, result.events, rgb)
        except Exception as exc:
            logger.warning("Media session interrupted: %s", exc)
            managed.state = SourceLifecycleState.FAILED
            await self._broadcast_health(managed, "Media worker interrupted")
            managed.cleanup = asyncio.create_task(self.stop_session(str(managed.session_id), "media_interrupted"))

    async def _worker_loop(self, managed: ManagedSession) -> None:
        loop = asyncio.get_running_loop()
        while not managed._closed:
            try:
                await asyncio.wait_for(managed._wake.wait(), 5)
            except TimeoutError:
                if not managed.media_task and time.monotonic() - managed.last_heartbeat > 10:
                    managed.cleanup = asyncio.create_task(self.stop_session(str(managed.session_id), "idle_interrupted"))
                    return
                continue
            managed._wake.clear()
            while managed.pending is not None and not managed._closed:
                item = managed.pending
                managed.pending = None
                managed.in_flight = True
                try:
                    res = await loop.run_in_executor(None, partial(managed.engine.call, "frame", item.frame, managed.display_threshold))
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
        rgb: np.ndarray | None,
    ) -> None:
        now = time.monotonic()
        if managed.last_completed_wall > 0:
            dt = now - managed.last_completed_wall
            if dt > 0:
                managed.inference_fps = 1.0 / dt
        managed.last_completed_wall = now
        managed.completed_frames += 1
        managed.timings.append((now, managed.received_frames, prediction.inference_ms, prediction.worker_age_ms))
        managed.last_inference_ms = prediction.inference_ms
        managed.last_processing_ms = prediction.processing_ms
        managed.active_tracks = len(prediction.objects)
        managed.state = SourceLifecycleState.PROCESSING

        if events:
            await self._persist_events(managed, events, frame_rgb=rgb)

        await self._broadcast(managed, {**prediction.model_dump(mode="json"), "dropped_frames": managed.dropped_frames})
        for ev in events:
            await self._broadcast(managed, ev.model_dump(mode="json"))

    async def _persist_events(
        self,
        managed: ManagedSession,
        events: list[TemporalEventContract],
        frame_rgb: np.ndarray | None,
    ) -> None:
        for attempt in range(3):
            try:
                await self._write_events(managed, events, frame_rgb)
                return
            except OperationalError:
                if attempt == 2:
                    managed.lost_events += len(events)
                    managed.state = SourceLifecycleState.DEGRADED
                    logger.exception("Event writes exhausted retries for %s", managed.session_id)
                    await self._broadcast_health(managed, "History write failed. Coverage may be incomplete.")
                    return
                managed.persistence_retries += 1
                await asyncio.sleep(0.1 * 2**attempt)

    async def _resolve_epoch_origin(
        self,
        db: AsyncSession,
        managed: ManagedSession,
        stream_id: str,
        epoch_str: str,
        all_recs: list[Recording],
    ) -> datetime | None:
        """Return an explicit UTC epoch origin tied to the event's offset clock, or None if unverified."""
        if managed.epoch_origin_utc is not None and str(managed.epoch_id or "") == epoch_str:
            return ensure_utc(managed.epoch_origin_utc)

        # Persisted archive segment 0 (000000.mp4) or segment-0 gap row explicitly anchors archive epoch time zero.
        for rec in all_recs:
            if rec.storage_key.endswith("/000000.mp4"):
                return ensure_utc(rec.capture_start)

        seg0_gap = await db.scalar(
            select(CoverageInterval.start_at).where(
                CoverageInterval.source_id == stream_id,
                CoverageInterval.epoch_id == epoch_str,
                CoverageInterval.canonical_key == f"gap:{stream_id}:{epoch_str}:0",
            )
        )
        if seg0_gap is not None:
            return ensure_utc(seg0_gap)
        return None

    async def _resolve_capture_provenance(
        self,
        db: AsyncSession,
        managed: ManagedSession,
        ev: TemporalEventContract,
        epoch_str: str | None,
    ) -> tuple[datetime | None, str | None, str]:
        fallback_cq = ev.clock_quality if ev.clock_quality != "unknown" else managed.clock_quality
        if not epoch_str or ev.confirmation_us < 0:
            return None, None, fallback_cq

        all_recs = list(
            (
                await db.execute(
                    select(Recording)
                    .where(
                        Recording.source_id == str(ev.stream_id),
                        Recording.epoch_id == epoch_str,
                    )
                    .order_by(Recording.capture_start.asc())
                )
            ).scalars().all()
        )
        if not all_recs:
            return None, None, fallback_cq

        epoch_origin = await self._resolve_epoch_origin(db, managed, str(ev.stream_id), epoch_str, all_recs)
        if epoch_origin is None:
            return None, None, fallback_cq

        matches: list[tuple[Recording, int]] = []
        for rec in all_recs:
            if rec.status != "ready" or rec.capture_end is None or rec.duration_us <= 0:
                continue
            if (rec.clock_quality or "unknown") == "unknown":
                continue
            seg_start_us = timedelta_to_us(ensure_utc(rec.capture_start) - epoch_origin)
            seg_end_us = seg_start_us + rec.duration_us
            if seg_start_us <= ev.confirmation_us < seg_end_us:
                matches.append((rec, ev.confirmation_us - seg_start_us))

        if len(matches) != 1:
            return None, None, fallback_cq

        rec, seg_local_offset_us = matches[0]
        try:
            mapped = recording_offset_to_capture_at(rec, seg_local_offset_us)
        except TimestampMappingError:
            return None, None, fallback_cq
        return mapped.capture_at, mapped.recording_id, mapped.clock_quality

    async def _write_events(self, managed, events, frame_rgb):
        expires_at = datetime.now(UTC) + timedelta(days=settings.event_retention_days)
        async with AsyncSessionLocal() as db:
            for ev in events:
                epoch_str = (
                    str(ev.epoch_id)
                    if ev.epoch_id is not None
                    else (str(managed.epoch_id) if managed.epoch_id is not None else None)
                )
                cap_at, rec_id, cq = await self._resolve_capture_provenance(db, managed, ev, epoch_str)
                row = TemporalEvent(
                    id=str(ev.event_id),
                    stream_id=str(ev.stream_id),
                    session_id=str(ev.session_id),
                    epoch_id=epoch_str,
                    source_name=managed.source_name,
                    track_id=ev.track_id,
                    event_type=ev.event_type.value,
                    object_class=ev.object_class,
                    first_observed_us=ev.first_observed_us,
                    last_observed_us=ev.last_observed_us,
                    confirmation_us=ev.confirmation_us,
                    capture_at=cap_at,
                    recording_id=rec_id,
                    clock_quality=cq,
                    committed_at=ev.committed_at,
                    hit_count=ev.hit_count,
                    confidence_mean=ev.confidence_mean,
                    confidence_max=ev.confidence_max,
                    rule_revision=ev.rule_revision,
                    model_id=ev.model_id,
                    model_version=ev.model_version,
                    tracker_config_hash=ev.tracker_config_hash or managed.tracker_config_hash,
                    detector_release_id=ev.detector_release_id or managed.detector_release_id,
                    geometry_id=ev.geometry_id,
                    geometry_name=ev.geometry_name,
                    geometry_revision=ev.geometry_revision,
                    coverage_status=ev.coverage_status.value,
                    gap_flag=ev.gap_flag,
                    reason=ev.reason,
                    idempotency_key=ev.idempotency_key,
                    expires_at=expires_at,
                )
                try:
                    async with db.begin_nested():
                        db.add(row)
                        await db.flush()
                except IntegrityError:
                    duplicate = await db.scalar(select(TemporalEvent.id).where(
                        TemporalEvent.idempotency_key == ev.idempotency_key))
                    if not duplicate:
                        raise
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
        if current_bytes + len(raw_bytes) > settings.max_evidence_bytes:
            return
        ev_id = str(ev.event_id)
        rel_key = f"{managed.session_id}/{ev_id}.jpg"
        dest = settings.evidence_dir / rel_key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw_bytes)

        h, w = frame_rgb.shape[:2]
        caption = f"{ev.object_class} {ev.event_type.value} ({ev.confidence_max:.0%}) on {managed.source_name}"
        embedding = compute_image_embedding(bgr)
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
            embedding_model=EMBEDDING_MODEL_ID,
            embedding_json=embedding,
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
                await asyncio.wait_for(ws.send_json(payload), 0.5)
            except Exception:
                stale.append(ws)
        for ws in stale:
            managed.subscribers.discard(ws)

    async def shutdown_all(self) -> None:
        for sid in list(self._sessions.keys()):
            await self.stop_session(sid, reason="server_shutdown")
        if self._idle:
            await asyncio.to_thread(self._idle.kill)
            self._idle = None


session_manager = SessionManager()
