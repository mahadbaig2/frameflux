"""SQLAlchemy 2 ORM models for FrameFlux persistence."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _uuid_str() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    """Declarative base for all FrameFlux models."""


class VideoSource(Base):
    """Registered video source (demo, file, webcam, screen, rtsp, rtmp)."""

    __tablename__ = "video_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    owner_id: Mapped[str] = mapped_column(String(64), default="local-operator", index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)  # demo, file, webcam, screen, rtsp, rtmp
    uri: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="idle")
    config_revision: Mapped[int] = mapped_column(Integer, default=1)
    config_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    sessions: Mapped[list[StreamSession]] = relationship(back_populates="source", cascade="all, delete-orphan")


class StreamSession(Base):
    """Execution session for a video source."""

    __tablename__ = "stream_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    source_id: Mapped[str] = mapped_column(ForeignKey("video_sources.id", ondelete="CASCADE"), index=True)
    predecessor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    config_revision: Mapped[int] = mapped_column(Integer, default=1)
    model_id: Mapped[str] = mapped_column(String(64), default="mobilenet-ssd")
    model_version: Mapped[str] = mapped_column(String(64), default="unknown")
    tracker_config_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rule_config_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detector_release_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    time_base: Mapped[str] = mapped_column(String(32), default="file_pts")
    status: Mapped[str] = mapped_column(String(32), default="starting")
    termination_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    source: Mapped[VideoSource] = relationship(back_populates="sessions")
    events: Mapped[list[TemporalEvent]] = relationship(back_populates="session", cascade="all, delete-orphan")


class SessionMedia(Base):
    """Immutable input identity and analysis settings for event review."""

    __tablename__ = "session_media"
    session_id: Mapped[str] = mapped_column(
        ForeignKey("stream_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(16))
    upload_id: Mapped[str | None] = mapped_column(String(36))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fps: Mapped[float] = mapped_column(Float)
    threshold: Mapped[float] = mapped_column(Float)


class TemporalEvent(Base):
    """Persisted temporal intelligence event with idempotency key."""

    __tablename__ = "temporal_events"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_temporal_event_idempotency"),
        Index("ix_events_session_seq", "session_id", "confirmation_us"),
        Index("ix_events_type_committed", "event_type", "committed_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    stream_id: Mapped[str] = mapped_column(String(36), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("stream_sessions.id", ondelete="CASCADE"), index=True)
    epoch_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    source_name: Mapped[str] = mapped_column(String(200), default="Unknown")
    track_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_class: Mapped[str] = mapped_column(String(120), nullable=False)
    first_observed_us: Mapped[int] = mapped_column(BigInteger, default=0)
    last_observed_us: Mapped[int] = mapped_column(BigInteger, default=0)
    confirmation_us: Mapped[int] = mapped_column(BigInteger, default=0)
    committed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=1)
    confidence_mean: Mapped[float] = mapped_column(Float, default=0.0)
    confidence_max: Mapped[float] = mapped_column(Float, default=0.0)
    rule_revision: Mapped[int] = mapped_column(Integer, default=1)
    model_id: Mapped[str] = mapped_column(String(64), default="mobilenet-ssd")
    model_version: Mapped[str] = mapped_column(String(64), default="unknown")
    tracker_config_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detector_release_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    geometry_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    geometry_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    geometry_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    coverage_status: Mapped[str] = mapped_column(String(32), default="covered")
    gap_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    clock_quality: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    capture_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recording_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reason: Mapped[str] = mapped_column(String(256), default="")
    idempotency_key: Mapped[str] = mapped_column(String(256), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    session: Mapped[StreamSession] = relationship(back_populates="events")
    evidence: Mapped[list[EventEvidence]] = relationship(back_populates="event", cascade="all, delete-orphan")


class WarehouseScan(Base):
    """Operator-confirmed association between a scan and an observed zone entry."""

    __tablename__ = "warehouse_scans"
    scan_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    entry_event_id: Mapped[str] = mapped_column(
        ForeignKey("temporal_events.id", ondelete="CASCADE"), unique=True
    )
    sku: Mapped[str] = mapped_column(String(80), index=True)
    unit_id: Mapped[str] = mapped_column(String(80))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EventEvidence(Base):
    """Private visual evidence (keyframe or clip) linked to a TemporalEvent."""

    __tablename__ = "event_evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    event_id: Mapped[str] = mapped_column(ForeignKey("temporal_events.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32), default="keyframe")  # keyframe | clip
    status: Mapped[str] = mapped_column(String(32), default="ready")  # pending | ready | failed | deleting
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    mime_type: Mapped[str] = mapped_column(String(64), default="image/jpeg")
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    caption: Mapped[str] = mapped_column(Text, default="")
    embedding_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    embedding_json: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    event: Mapped[TemporalEvent] = relationship(back_populates="evidence")


class PipelinePreset(Base):
    """Saved versioned pipeline configuration."""

    __tablename__ = "pipeline_presets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    config_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AutomationRule(Base):
    """Structured trigger-condition-action automation rule."""

    __tablename__ = "automation_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_class: Mapped[str | None] = mapped_column(String(120), nullable=True)
    action_type: Mapped[str] = mapped_column(String(32), default="internal_notification")  # internal_notification | webhook | save_evidence
    destination: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cooldown_sec: Mapped[int] = mapped_column(Integer, default=10)
    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivery_count: Mapped[int] = mapped_column(Integer, default=0)
    last_status: Mapped[str] = mapped_column(String(64), default="idle")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Recording(Base):
    """Finalized or staging archive video segment independent of AI inference."""

    __tablename__ = "recordings"
    __table_args__ = (
        CheckConstraint(
            "(status != 'ready') OR (capture_end > capture_start AND duration_us > 0)",
            name="ck_recordings_ready_bounds",
        ),
        Index("ix_recordings_source_start", "source_id", "capture_start"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    source_id: Mapped[str] = mapped_column(ForeignKey("video_sources.id", ondelete="CASCADE"), index=True)
    epoch_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    storage_key: Mapped[str] = mapped_column(String(500), unique=True, nullable=False)
    capture_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    capture_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    origin_pts_us: Mapped[int] = mapped_column(BigInteger, default=0)
    duration_us: Mapped[int] = mapped_column(BigInteger, default=0)
    clock_quality: Mapped[str] = mapped_column(String(32), default="receiver_estimate")
    codec: Mapped[str] = mapped_column(String(32), default="h264")
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    fps: Mapped[float] = mapped_column(Float, default=0.0)
    byte_size: Mapped[int] = mapped_column(BigInteger, default=0)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="writing", index=True)
    error_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CoverageInterval(Base):
    """Canonical half-open recorded/indexed interval or explicit gap."""

    __tablename__ = "coverage_intervals"
    __table_args__ = (
        Index("ix_coverage_source_kind_start", "source_id", "kind", "start_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    source_id: Mapped[str] = mapped_column(ForeignKey("video_sources.id", ondelete="CASCADE"), index=True)
    epoch_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), default="recorded")
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="available")
    reason: Mapped[str] = mapped_column(String(256), default="")
    recording_id: Mapped[str | None] = mapped_column(
        ForeignKey("recordings.id", ondelete="SET NULL"), nullable=True
    )
    index_version: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    canonical_key: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class IndexVersion(Base):
    """Registered embedding/sampling index version with single-active cutover state."""

    __tablename__ = "index_versions"
    __table_args__ = (
        CheckConstraint("dimension > 0", name="ck_index_versions_dim_pos"),
        Index(
            "uq_index_versions_single_active",
            "status",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
    )

    index_version: Mapped[str] = mapped_column(String(128), primary_key=True)
    model_key: Mapped[str] = mapped_column(
        String(128), ForeignKey("embedding_models.model_key", ondelete="RESTRICT"), nullable=False
    )
    checkpoint_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    preprocess_revision: Mapped[str] = mapped_column(String(200), nullable=False)
    tokenizer_revision: Mapped[str] = mapped_column(String(200), nullable=False)
    normalization: Mapped[str] = mapped_column(String(32), nullable=False, default="l2")
    sampling_config_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="candidate", index=True)
    previous_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rolled_back_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class IndexCutoverAudit(Base):
    """Append-only audit trail for E.4 index activation and rollback transitions."""

    __tablename__ = "index_cutover_audit"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    action: Mapped[str] = mapped_column(String(32), nullable=False)  # activate | rollback
    from_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    to_version: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    checks_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class EmbeddingModelRecord(Base):
    """Registered dual-encoder model metadata for vector namespace isolation."""

    __tablename__ = "embedding_models"
    __table_args__ = (CheckConstraint("dimension > 0", name="ck_embedding_models_dim_positive"),)

    model_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    architecture: Mapped[str] = mapped_column(String(64), nullable=False)
    pretrained_id: Mapped[str] = mapped_column(String(200), nullable=False)
    checkpoint_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    normalization: Mapped[str] = mapped_column(String(32), nullable=False, default="l2")
    preprocess_revision: Mapped[str] = mapped_column(String(200), nullable=False)
    tokenizer_revision: Mapped[str] = mapped_column(String(200), nullable=False)
    license_ref: Mapped[str] = mapped_column(String(200), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class VisualSegment(Base):
    """Fixed-window half-open archive segment for E.2 periodic scene indexing."""

    __tablename__ = "visual_segments"
    __table_args__ = (
        UniqueConstraint(
            "recording_id",
            "start_offset_us",
            "end_offset_us",
            "index_version",
            name="uq_visual_segments_window",
        ),
        CheckConstraint(
            "start_offset_us >= 0 AND end_offset_us > start_offset_us",
            name="ck_visual_segments_offsets_pos",
        ),
        CheckConstraint("capture_end > capture_start", name="ck_visual_segments_capture_pos"),
        Index("ix_visual_segments_source_capture", "source_id", "capture_start"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    segment_key: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    recording_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("recordings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("video_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    epoch_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    start_offset_us: Mapped[int] = mapped_column(BigInteger, nullable=False)
    end_offset_us: Mapped[int] = mapped_column(BigInteger, nullable=False)
    capture_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    capture_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    index_version: Mapped[str] = mapped_column(String(128), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    expected_observations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    committed_observations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class VisualVectorV1(Base):
    """Fixed 512-dim pgvector store for E.1/E.2/E.3 semantic observations."""

    __tablename__ = "visual_vectors_v1"
    __table_args__ = (
        Index("ix_visual_vectors_v1_source_capture", "source_id", "capture_at"),
        Index("ix_visual_vectors_v1_model_avail_capture", "model_key", "is_available", "capture_at"),
    )

    observation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("visual_observations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    model_key: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("embedding_models.model_key", ondelete="RESTRICT"),
        primary_key=True,
    )
    source_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("video_sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    segment_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("visual_segments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    recording_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("recordings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    capture_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    checkpoint_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    preprocess_revision: Mapped[str] = mapped_column(String(200), nullable=False)
    tokenizer_revision: Mapped[str] = mapped_column(String(200), nullable=False)
    embedding: Mapped[Any] = mapped_column(
        Vector(512).with_variant(JSON(), "sqlite"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class IndexJob(Base):
    """Durable, lease-fenced archive indexing job keyed by (recording_id, pipeline_version)."""

    __tablename__ = "index_jobs"
    __table_args__ = (
        CheckConstraint("cursor_us >= 0", name="ck_index_jobs_cursor_nonneg"),
        CheckConstraint("attempt_count >= 0", name="ck_index_jobs_attempts_nonneg"),
        CheckConstraint("max_attempts >= 1", name="ck_index_jobs_max_attempts_pos"),
        Index("ix_index_jobs_claim_due", "status", "available_at", "lease_expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("video_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    recording_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("recordings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    pipeline_version: Mapped[str] = mapped_column(String(128), nullable=False, default="warehouse-v1")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    cursor_us: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class VisualObservation(Base):
    """Traceable visual observation and optional padded crop anchored to a finalized recording."""

    __tablename__ = "visual_observations"
    __table_args__ = (
        CheckConstraint("offset_us >= 0", name="ck_visual_observations_offset_nonneg"),
        CheckConstraint("frame_width > 0 AND frame_height > 0", name="ck_visual_observations_dims_pos"),
        Index("ix_visual_observations_recording_offset", "recording_id", "offset_us"),
        Index("ix_visual_observations_source_capture", "source_id", "capture_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    observation_key: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    recording_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("recordings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("video_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    epoch_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    session_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("stream_sessions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    event_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("temporal_events.id", ondelete="SET NULL"), nullable=True, index=True
    )
    segment_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # crop | event | scene
    selection_reason: Mapped[str] = mapped_column(String(64), nullable=False)
    offset_us: Mapped[int] = mapped_column(BigInteger, nullable=False)
    capture_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    clock_quality: Mapped[str] = mapped_column(String(32), nullable=False)
    track_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    object_class: Mapped[str | None] = mapped_column(String(120), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    bbox_x1: Mapped[float | None] = mapped_column(Float, nullable=True)
    bbox_y1: Mapped[float | None] = mapped_column(Float, nullable=True)
    bbox_x2: Mapped[float | None] = mapped_column(Float, nullable=True)
    bbox_y2: Mapped[float | None] = mapped_column(Float, nullable=True)
    frame_width: Mapped[int] = mapped_column(Integer, nullable=False)
    frame_height: Mapped[int] = mapped_column(Integer, nullable=False)
    crop_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    crop_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    crop_x1_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    crop_y1_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    crop_x2_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    crop_y2_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    crop_padding_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_id: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    pipeline_version: Mapped[str] = mapped_column(String(64), nullable=False, default="d4-v1")
    tracker_config_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rule_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    geometry_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detector_release_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)


class SourceZone(Base):
    """Stable source-scoped zone identity whose geometry is tracked via immutable revisions."""

    __tablename__ = "source_zones"
    __table_args__ = (
        UniqueConstraint("source_id", "name", name="uq_source_zones_source_name"),
        CheckConstraint("current_revision >= 1", name="ck_source_zones_revision_pos"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("video_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="general")
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    revisions: Mapped[list[SourceZoneRevision]] = relationship(
        back_populates="zone", cascade="all, delete-orphan", order_by="SourceZoneRevision.revision"
    )


class SourceZoneRevision(Base):
    """Immutable geometry revision for a source-scoped zone."""

    __tablename__ = "source_zone_revisions"
    __table_args__ = (
        UniqueConstraint("zone_id", "revision", name="uq_source_zone_revisions_zone_rev"),
        CheckConstraint("revision >= 1", name="ck_source_zone_revisions_rev_pos"),
        CheckConstraint("min_dwell_ms >= 0", name="ck_source_zone_revisions_dwell_nonneg"),
        CheckConstraint("confirm_samples >= 1", name="ck_source_zone_revisions_confirm_pos"),
        Index("ix_source_zone_revisions_source_zone", "source_id", "zone_id", "revision"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    zone_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_zones.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("video_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="general")
    points_json: Mapped[list[dict[str, float]]] = mapped_column(JSON, nullable=False)
    classes_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    min_dwell_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    confirm_samples: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    anchor_policy: Mapped[str] = mapped_column(String(32), nullable=False, default="bottom_center")
    boundary_policy: Mapped[str] = mapped_column(String(32), nullable=False, default="inclusive_edge")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    geometry_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    zone: Mapped[SourceZone] = relationship(back_populates="revisions")


class User(Base):
    """Authenticated principal account with explicit RBAC role."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'operator', 'investigator')", name="ck_users_role"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="operator")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    camera_permissions: Mapped[list[CameraPermission]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    sessions: Mapped[list[AuthSession]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class CameraPermission(Base):
    """Explicit camera/source grant for non-admin principals."""

    __tablename__ = "camera_permissions"
    __table_args__ = (
        UniqueConstraint("user_id", "source_id", name="uq_camera_permission_user_source"),
        Index("ix_camera_permissions_user_source", "user_id", "source_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("video_sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    granted_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    user: Mapped[User] = relationship(back_populates="camera_permissions")


class AuthSession(Base):
    """Opaque server-side session with SHA-256 token hash, CSRF secret, expiry, and revocation."""

    __tablename__ = "auth_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    csrf_token: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)

    user: Mapped[User] = relationship(back_populates="sessions")


class AuditLog(Base):
    """Security audit log for auth, permission changes, and access denials (no secrets/footage)."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_actor_created", "actor_user_id", "created_at"),
        Index("ix_audit_logs_action_created", "action", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    actor_username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    detail: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)


class UploadAsset(Base):
    """Tracks ownership and expiry of uploaded MP4 assets for scoped access."""

    __tablename__ = "upload_assets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    uploaded_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    filename: Mapped[str] = mapped_column(String(200), nullable=False, default="upload.mp4")
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
