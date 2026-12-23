"""Versioned data contracts for FrameFlux real-time vision and control planes."""
from __future__ import annotations

import math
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
    tracker_config_hash: str | None = None
    detector_release_id: str | None = None
    objects: list[Detection] = Field(default_factory=list)


class TemporalEventContract(BaseModel):
    """Persisted and streamed temporal event contract (PRD §20, prompt §16.3)."""

    model_config = ConfigDict(frozen=True)

    v: Literal[1] = 1
    type: Literal["event"] = "event"
    event_id: UUID
    stream_id: UUID
    session_id: UUID
    epoch_id: UUID | None = None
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
    tracker_config_hash: str | None = None
    detector_release_id: str | None = None
    geometry_id: str | None = None
    geometry_name: str | None = None
    geometry_revision: int | None = Field(default=None, ge=1)
    coverage_status: CoverageStatus = CoverageStatus.COVERED
    gap_flag: bool = False
    clock_quality: str = "unknown"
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


ZoneKind = Literal["receiving", "staging", "aisle", "loading_bay", "dispatch", "emergency_exit", "general"]
AnchorPolicy = Literal["bottom_center", "center"]
BoundaryPolicy = Literal["inclusive_edge"]

_EPS = 1e-9


def _orient(ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> float:
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _on_segment(ax: float, ay: float, bx: float, by: float, px: float, py: float, eps: float = _EPS) -> bool:
    if abs(_orient(ax, ay, bx, by, px, py)) > eps:
        return False
    return (
        min(ax, bx) - eps <= px <= max(ax, bx) + eps
        and min(ay, by) - eps <= py <= max(ay, by) + eps
    )


def _segments_cross_or_touch(
    a1: tuple[float, float],
    a2: tuple[float, float],
    b1: tuple[float, float],
    b2: tuple[float, float],
) -> bool:
    o1 = _orient(a1[0], a1[1], a2[0], a2[1], b1[0], b1[1])
    o2 = _orient(a1[0], a1[1], a2[0], a2[1], b2[0], b2[1])
    o3 = _orient(b1[0], b1[1], b2[0], b2[1], a1[0], a1[1])
    o4 = _orient(b1[0], b1[1], b2[0], b2[1], a2[0], a2[1])
    if ((o1 > _EPS and o2 < -_EPS) or (o1 < -_EPS and o2 > _EPS)) and (
        (o3 > _EPS and o4 < -_EPS) or (o3 < -_EPS and o4 > _EPS)
    ):
        return True
    return (
        _on_segment(a1[0], a1[1], a2[0], a2[1], b1[0], b1[1])
        or _on_segment(a1[0], a1[1], a2[0], a2[1], b2[0], b2[1])
        or _on_segment(b1[0], b1[1], b2[0], b2[1], a1[0], a1[1])
        or _on_segment(b1[0], b1[1], b2[0], b2[1], a2[0], a2[1])
    )


def validate_polygon_points(points: list[NormalizedPoint]) -> list[NormalizedPoint]:
    """Validate >=3 distinct vertices, finite [0, 1] coords, positive area, and no self-intersection."""
    if len(points) < 3:
        raise ValueError("Polygon requires at least 3 vertices")
    coords: list[tuple[float, float]] = []
    for pt in points:
        if not (math.isfinite(pt.x) and math.isfinite(pt.y)):
            raise ValueError("Polygon coordinates must be finite")
        coords.append((pt.x, pt.y))

    distinct: list[tuple[float, float]] = []
    for x, y in coords:
        if not any(abs(x - dx) <= _EPS and abs(y - dy) <= _EPS for dx, dy in distinct):
            distinct.append((x, y))
    if len(distinct) < 3:
        raise ValueError("Polygon requires at least 3 distinct vertices")

    n = len(coords)
    for i in range(n):
        p1 = coords[i]
        p2 = coords[(i + 1) % n]
        if abs(p1[0] - p2[0]) <= _EPS and abs(p1[1] - p2[1]) <= _EPS:
            raise ValueError("Polygon must not contain consecutive duplicate vertices")

    area2 = sum(
        coords[i][0] * coords[(i + 1) % n][1] - coords[(i + 1) % n][0] * coords[i][1]
        for i in range(n)
    )
    if abs(area2) * 0.5 <= 1e-8:
        raise ValueError("Polygon area must be positive")

    for i in range(n):
        a1 = coords[i]
        a2 = coords[(i + 1) % n]
        for j in range(i + 1, n):
            if j == i or (j + 1) % n == i or (i + 1) % n == j:
                continue
            b1 = coords[j]
            b2 = coords[(j + 1) % n]
            if _segments_cross_or_touch(a1, a2, b1, b2):
                raise ValueError("Polygon edges must not self-intersect")

    return points


class ZoneConfig(BaseModel):
    """Polygon zone in normalized [0, 1] coordinates."""

    id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=100)
    kind: ZoneKind = "general"
    revision: int = Field(default=1, ge=1)
    enabled: bool = True
    points: list[NormalizedPoint] = Field(min_length=3)
    classes: list[str] = Field(default_factory=list)
    min_dwell_ms: int = Field(default=0, ge=0)
    confirm_samples: int = Field(default=1, ge=1, le=20)
    anchor_policy: AnchorPolicy = "bottom_center"
    boundary_policy: BoundaryPolicy = "inclusive_edge"

    @field_validator("points")
    @classmethod
    def check_polygon(cls, v: list[NormalizedPoint]) -> list[NormalizedPoint]:
        return validate_polygon_points(v)


class LineConfig(BaseModel):
    """Counting line in normalized [0, 1] coordinates."""

    id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=100)
    start: NormalizedPoint
    end: NormalizedPoint
    direction: Literal["any", "in", "out"] = "any"
    classes: list[str] = Field(default_factory=list)
