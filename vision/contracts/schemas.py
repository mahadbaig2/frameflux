"""Versioned data contracts for FrameFlux real-time vision and control planes."""
from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TimeBase(StrEnum):
    """Explicit clock semantics for source timestamps."""

    FILE_PTS = "file_pts"
    LIVE_RELATIVE = "live_relative"
    ARRIVAL = "arrival"


class SourceLifecycleState(StrEnum):
    """Stream lifecycle states per PRD §17 and prompt §12.5."""

    IDLE = "idle"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    STARTING = "starting"
    RUNNING = "running"
    PROCESSING = "processing"
    PAUSED = "paused"
    RECONNECTING = "reconnecting"
    OFFLINE = "offline"
    DEGRADED = "degraded"
    DISCONNECTED = "disconnected"
    FAILED = "failed"
    STOPPED = "stopped"


class EventType(StrEnum):
    """Canonical temporal event types."""

    OBJECT_APPEARED = "object_appeared"
    OBJECT_VISIBILITY_LOST = "object_visibility_lost"
    OBJECT_ENTERED_ZONE = "object_entered_zone"
    OBJECT_EXITED_ZONE = "object_exited_zone"
    OBJECT_CROSSED_LINE = "object_crossed_line"
    OBJECT_COUNT_CHANGED = "object_count_changed"
    OBJECT_STATIONARY = "object_stationary"
    OBJECT_MOVEMENT_RESUMED = "object_movement_resumed"
    SCENE_ACTIVITY_CHANGED = "scene_activity_changed"
    STREAM_DISCONNECTED = "stream_disconnected"
    STREAM_RECOVERED = "stream_recovered"
    COVERAGE_INTERRUPTED = "coverage_interrupted"


class CoverageStatus(StrEnum):
    """Coverage state for temporal events."""

    COVERED = "covered"
    INTERRUPTED = "interrupted"
    DEGRADED = "degraded"


class Detection(BaseModel):
    """Single normalized object detection in upright source coordinates [0, 1]."""

    model_config = ConfigDict(frozen=True)

    class_id: int = Field(ge=0)
    label: str = Field(min_length=1, max_length=120)
    confidence: float = Field(ge=0.0, le=1.0)
    xyxy: tuple[float, float, float, float]
    track_id: str | None = None

    @field_validator("xyxy")
    @classmethod
    def validate_xyxy(cls, v: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        x1, y1, x2, y2 = v
        if not (0.0 <= x1 <= x2 <= 1.0 and 0.0 <= y1 <= y2 <= 1.0):
            raise ValueError(f"xyxy must be normalized [0,1] with x1<=x2 and y1<=y2, got {v}")
        return v


class PredictionMessage(BaseModel):
    """Versioned real-time prediction payload (PRD §27)."""

    model_config = ConfigDict(frozen=True)

    v: Literal[1] = 1
    type: Literal["prediction"] = "prediction"
    stream_id: UUID
    session_id: UUID
    frame_id: int = Field(ge=0)
    source_us: int = Field(ge=0)
    time_base: TimeBase
    processed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    inference_ms: float = Field(ge=0.0)
    processing_ms: float = Field(ge=0.0)
    worker_age_ms: float = Field(default=0.0, ge=0.0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    rotation_applied_deg: Literal[0, 90, 180, 270] = 0
    model_id: str = Field(min_length=1)
    model_version: str = Field(min_length=1)
    device: str = Field(default="cpu")
    config_revision: int = Field(default=1, ge=1)
    objects: list[Detection] = Field(default_factory=list)


class TemporalEventContract(BaseModel):
    """Persisted and streamed temporal event contract (PRD §20, prompt §16.3)."""

    model_config = ConfigDict(frozen=True)

    v: Literal[1] = 1
    type: Literal["event"] = "event"
    event_id: UUID
    stream_id: UUID
    session_id: UUID
    track_id: str | None = None
    event_type: EventType
    object_class: str = Field(min_length=1)
    first_observed_us: int = Field(ge=0)
    last_observed_us: int = Field(ge=0)
    confirmation_us: int = Field(ge=0)
    committed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    hit_count: int = Field(default=1, ge=0)
    confidence_mean: float = Field(ge=0.0, le=1.0)
    confidence_max: float = Field(ge=0.0, le=1.0)
    rule_revision: int = Field(default=1, ge=1)
    model_id: str = Field(min_length=1)
    model_version: str = Field(min_length=1)
    geometry_id: str | None = None
    geometry_name: str | None = None
    coverage_status: CoverageStatus = CoverageStatus.COVERED
    gap_flag: bool = False
    reason: str = ""
    idempotency_key: str = Field(min_length=1)


class StreamHealthContract(BaseModel):
    """Stream health, metrics, and error status message."""

    model_config = ConfigDict(frozen=True)

    v: Literal[1] = 1
    type: Literal["status", "metrics", "heartbeat", "coverage_gap"]
    stream_id: UUID
    session_id: UUID
    state: SourceLifecycleState
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    input_fps: float = Field(default=0.0, ge=0.0)
    inference_fps: float = Field(default=0.0, ge=0.0)
    inference_ms: float = Field(default=0.0, ge=0.0)
    dropped_frames: int = Field(default=0, ge=0)
    skipped_frames: int = Field(default=0, ge=0)
    active_tracks: int = Field(default=0, ge=0)
    queue_depth: int = Field(default=0, ge=0)
    message: str = ""


class NormalizedPoint(BaseModel):
    """2D normalized coordinate in [0, 1]."""

    model_config = ConfigDict(frozen=True)

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)


class ZoneConfig(BaseModel):
    """Polygon zone in normalized [0, 1] coordinates."""

    id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=100)
    points: list[NormalizedPoint] = Field(min_length=3)
    classes: list[str] = Field(default_factory=list)
    min_dwell_ms: int = Field(default=0, ge=0)


class LineConfig(BaseModel):
    """Counting line in normalized [0, 1] coordinates."""

    id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=100)
    start: NormalizedPoint
    end: NormalizedPoint
    direction: Literal["any", "in", "out"] = "any"
    classes: list[str] = Field(default_factory=list)
