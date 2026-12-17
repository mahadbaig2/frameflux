"""Canonical FrameSource and FramePacket contracts for FrameFlux media ingestion."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

import numpy as np

from vision.contracts import TimeBase
from vision.processing import FrameInput


class ClockQuality(StrEnum):
    """Explicit capture clock provenance per Spec §4.1."""

    DECLARED_FILE_ORIGIN = "declared_file_origin"
    SYNCHRONIZED_CAMERA = "synchronized_camera"
    RECEIVER_ESTIMATE = "receiver_estimate"
    SYNTHETIC_REPLAY = "synthetic_replay"
    UNKNOWN = "unknown"


class SourceError(RuntimeError):
    """Base error for FrameSource operations."""


class SourceEndOfStream(SourceError):
    """Raised or signaled when a finite media source reaches EOF."""


class SourceTransientError(SourceError):
    """Recoverable transport or timeout failure eligible for reconnect backoff."""


class SourceInvalidFrameError(SourceError):
    """Malformed, corrupt, or invalid-dimension frame."""


class SourceCancelledError(SourceError):
    """Operation aborted due to explicit stop or cancellation."""


class SourceAdmissionError(ValueError):
    """Rejected source URI, host, subnet, port, or secret configuration."""


@dataclass(frozen=True, slots=True)
class FramePacket:
    """Normalized upright RGB frame packet emitted by a FrameSource.

    `source_pts_us` is epoch-relative integer microseconds derived from
    `(frame.pts - epoch_origin_pts) * time_base` when PTS is available, or
    receiver-monotonic delta when `pts_missing=True`.
    """

    source_id: UUID
    epoch_id: UUID
    seq: int
    source_pts_us: int
    capture_at: datetime
    clock_quality: ClockQuality
    frame_rgb: np.ndarray
    width: int
    height: int
    rotation: Literal[0, 90, 180, 270]
    received_monotonic: float
    time_base: TimeBase = TimeBase.LIVE_RELATIVE
    pts_missing: bool = False
    origin_pts_us: int | None = None

    def __post_init__(self) -> None:
        if self.seq < 1:
            raise ValueError(f"seq must be >= 1, got {self.seq}")
        if self.source_pts_us < 0:
            raise ValueError(f"source_pts_us must be >= 0, got {self.source_pts_us}")
        if self.capture_at.tzinfo is None:
            raise ValueError("capture_at must be timezone-aware UTC")
        if self.width <= 0 or self.height <= 0:
            raise ValueError(f"Invalid frame dimensions: {self.width}x{self.height}")
        if self.rotation not in (0, 90, 180, 270):
            raise ValueError(f"Unsupported rotation: {self.rotation}")
        if (
            not isinstance(self.frame_rgb, np.ndarray)
            or self.frame_rgb.dtype != np.uint8
            or self.frame_rgb.ndim != 3
            or self.frame_rgb.shape[2] != 3
        ):
            raise ValueError("frame_rgb must be an HxWx3 uint8 numpy array")
        if self.frame_rgb.shape[0] != self.height or self.frame_rgb.shape[1] != self.width:
            raise ValueError(
                f"frame_rgb shape {self.frame_rgb.shape[:2]} does not match {self.height}x{self.width}"
            )

    def to_frame_input(self, session_id: UUID) -> FrameInput:
        """Adapt this FramePacket to the downstream VisionEngine FrameInput."""
        return FrameInput(
            rgb=self.frame_rgb,
            width=self.width,
            height=self.height,
            frame_id=self.seq,
            source_us=self.source_pts_us,
            session_id=session_id,
            stream_id=self.source_id,
            time_base=self.time_base,
            rotation_applied_deg=self.rotation,
        )


@dataclass(frozen=True, slots=True)
class StreamProbeResult:
    """Sanitized result of a bounded RTSP connection-test probe."""

    ok: bool
    codec: str | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    clock_quality: ClockQuality = ClockQuality.UNKNOWN
    error: str | None = None
    latency_ms: float = 0.0


class FrameSource(ABC):
    """Explicit open/read/close contract for video frame sources."""

    @abstractmethod
    def open(self) -> None:
        """Open the underlying media stream or file."""

    @abstractmethod
    def read(self) -> FramePacket | None:
        """Read the next upright RGB FramePacket, or None on non-fatal poll timeout.

        Raises:
            SourceEndOfStream: on clean end of input.
            SourceTransientError: on transport drop or read deadline expiration.
            SourceInvalidFrameError: on corrupt or malformed frame.
            SourceCancelledError: if closed/cancelled.
        """

    @abstractmethod
    def close(self) -> None:
        """Release underlying reader resources idempotently."""

    def __enter__(self) -> FrameSource:
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
