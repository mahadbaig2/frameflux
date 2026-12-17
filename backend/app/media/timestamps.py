"""Rational PTS-to-UTC timestamp mapping and exact frame seeking for archived media."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

import av
import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.models import CoverageInterval, Recording


class TimestampMappingError(ValueError):
    """Raised when capture time or PTS cannot be mapped to a valid media offset."""


_CLOCK_BASIS_LABELS = {
    "declared_file_origin": "declared_file_origin_utc",
    "synchronized_camera": "synchronized_camera_utc",
    "receiver_estimate": "receiver_estimated_utc",
    "synthetic_replay": "synthetic_replay_utc",
    "unknown": "unknown_clock_basis",
}


def ensure_utc(dt: datetime) -> datetime:
    """Normalize naive SQLite datetimes or aware datetimes to UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def clock_basis_label(clock_quality: str | None) -> str:
    """Return an explicit human/API label for the recording's clock provenance."""
    key = (clock_quality or "unknown").lower()
    return _CLOCK_BASIS_LABELS.get(key, "unknown_clock_basis")


def is_estimated_clock(clock_quality: str | None) -> bool:
    """Return True unless the stream carries a verified synchronized camera or declared file clock."""
    return (clock_quality or "unknown").lower() not in ("synchronized_camera", "declared_file_origin")


def pts_to_offset_us(pts: int | None, time_base: Fraction | None, origin_pts_us: int = 0) -> int:
    """Convert raw stream PTS to epoch/segment-relative integer microseconds using Fraction math."""
    if pts is None or time_base is None:
        raise TimestampMappingError("Missing PTS or time_base for rational timestamp conversion")
    raw_us = round(Fraction(pts) * Fraction(time_base) * 1_000_000)
    offset_us = raw_us - origin_pts_us
    if offset_us < 0:
        raise TimestampMappingError(f"Negative offset_us={offset_us} for pts={pts}, origin_pts_us={origin_pts_us}")
    return offset_us


def offset_us_to_pts(offset_us: int, time_base: Fraction | None, origin_pts_us: int = 0) -> int:
    """Convert segment-relative integer microseconds back to raw stream PTS."""
    if offset_us < 0:
        raise TimestampMappingError(f"offset_us must be >= 0, got {offset_us}")
    if time_base is None or time_base <= 0:
        raise TimestampMappingError("Valid positive time_base required")
    return round(Fraction(origin_pts_us + offset_us, 1_000_000) / Fraction(time_base))


def timedelta_to_us(delta: timedelta) -> int:
    """Convert a timedelta to exact integer microseconds without float precision loss."""
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


@dataclass(frozen=True, slots=True)
class CaptureTimeResolution:
    """Result of mapping a recording offset_us back to UTC capture_at."""

    recording_id: str
    epoch_id: str
    offset_us: int
    capture_at: datetime
    clock_quality: str
    clock_basis: str
    estimated: bool


@dataclass(frozen=True, slots=True)
class PlaybackOffsetResolution:
    """Result of mapping a UTC capture_at timestamp to a playable recording offset."""

    recording_id: str
    epoch_id: str
    interval_id: str | None
    offset_us: int
    capture_at: datetime
    capture_start: datetime
    capture_end: datetime
    duration_us: int
    clock_quality: str
    clock_basis: str
    estimated: bool


def recording_offset_to_capture_at(recording: Recording, offset_us: int) -> CaptureTimeResolution:
    """Map a segment-relative offset_us to UTC capture_at with clock provenance."""
    if recording.status != "ready":
        raise TimestampMappingError(f"Recording {recording.id} is not ready (status={recording.status})")
    if offset_us < 0 or offset_us > recording.duration_us:
        raise TimestampMappingError(
            f"offset_us={offset_us} outside recording duration [0, {recording.duration_us}]"
        )
    start_utc = ensure_utc(recording.capture_start)
    cap_at = start_utc + timedelta(microseconds=offset_us)
    cq = recording.clock_quality or "unknown"
    return CaptureTimeResolution(
        recording_id=recording.id,
        epoch_id=recording.epoch_id,
        offset_us=offset_us,
        capture_at=cap_at,
        clock_quality=cq,
        clock_basis=clock_basis_label(cq),
        estimated=is_estimated_clock(cq),
    )


def capture_at_to_recording_offset(
    recording: Recording,
    capture_at: datetime,
    *,
    interval_id: str | None = None,
) -> PlaybackOffsetResolution:
    """Map a UTC capture_at inside [capture_start, capture_end) to an integer microsecond offset."""
    if recording.status != "ready" or recording.capture_end is None:
        raise TimestampMappingError(f"Recording {recording.id} is not playable (status={recording.status})")
    cap_utc = ensure_utc(capture_at)
    start_utc = ensure_utc(recording.capture_start)
    end_utc = ensure_utc(recording.capture_end)
    if cap_utc < start_utc or cap_utc >= end_utc:
        raise TimestampMappingError(
            f"capture_at={cap_utc.isoformat()} outside half-open [{start_utc.isoformat()}, {end_utc.isoformat()})"
        )
    offset_us = timedelta_to_us(cap_utc - start_utc)
    if offset_us >= recording.duration_us:
        offset_us = max(0, recording.duration_us - 1)
    cq = recording.clock_quality or "unknown"
    return PlaybackOffsetResolution(
        recording_id=recording.id,
        epoch_id=recording.epoch_id,
        interval_id=interval_id,
        offset_us=offset_us,
        capture_at=cap_utc,
        capture_start=start_utc,
        capture_end=end_utc,
        duration_us=recording.duration_us,
        clock_quality=cq,
        clock_basis=clock_basis_label(cq),
        estimated=is_estimated_clock(cq),
    )


async def resolve_capture_timestamp(
    db: AsyncSession,
    source_id: str,
    capture_at: datetime,
) -> PlaybackOffsetResolution:
    """Resolve a camera/source UTC timestamp to a ready Recording and coverage interval."""
    cap_utc = ensure_utc(capture_at)
    recs = (
        await db.execute(
            select(Recording)
            .where(Recording.source_id == source_id, Recording.status == "ready")
            .order_by(Recording.capture_start.asc())
        )
    ).scalars().all()

    for rec in recs:
        if rec.capture_end is None:
            continue
        start_utc = ensure_utc(rec.capture_start)
        end_utc = ensure_utc(rec.capture_end)
        if start_utc <= cap_utc < end_utc:
            cov = await db.scalar(
                select(CoverageInterval.id).where(
                    CoverageInterval.recording_id == rec.id,
                    CoverageInterval.status == "available",
                )
            )
            return capture_at_to_recording_offset(rec, cap_utc, interval_id=cov)

    raise TimestampMappingError(
        f"No ready recorded archive covers {cap_utc.isoformat()} for source {source_id}"
    )


@dataclass(frozen=True, slots=True)
class DecodedFrameMatch:
    """Exact decoded frame from an archive MP4 near a target offset_us."""

    rgb: np.ndarray
    width: int
    height: int
    target_offset_us: int
    actual_offset_us: int
    offset_error_us: int
    pts: int | None


def decode_frame_at_offset(path: Path, target_offset_us: int, origin_pts_us: int = 0) -> DecodedFrameMatch:
    """Seek preceding keyframe and decode forward to the frame closest to target_offset_us."""
    if target_offset_us < 0:
        raise TimestampMappingError(f"target_offset_us must be >= 0, got {target_offset_us}")
    with av.open(str(path)) as container:
        video_streams = getattr(container.streams, "video", [])
        if not video_streams:
            raise TimestampMappingError(f"No video stream in {path.name}")
        stream = video_streams[0]
        tb = Fraction(stream.time_base) if stream.time_base else None
        if tb is not None and target_offset_us > 0:
            seek_pts = offset_us_to_pts(target_offset_us, tb, origin_pts_us=origin_pts_us)
            try:
                container.seek(seek_pts, backward=True, any_frame=False, stream=stream)
            except Exception:
                container.seek(0, backward=True, stream=stream)

        best_frame: Any = None
        best_offset_us = 0
        best_err = 1 << 62
        best_pts: int | None = None
        fallback_idx = 0
        fps = float(stream.average_rate) if stream.average_rate else 24.0

        for frame in container.decode(stream):
            if frame.pts is not None and tb is not None:
                cur_offset = round(Fraction(frame.pts) * tb * 1_000_000) - origin_pts_us
            else:
                cur_offset = round(fallback_idx * 1_000_000 / fps)
            fallback_idx += 1

            err = abs(cur_offset - target_offset_us)
            if err < best_err:
                best_err = err
                best_frame = frame
                best_offset_us = cur_offset
                best_pts = frame.pts
            if cur_offset >= target_offset_us:
                break

        if best_frame is None:
            raise TimestampMappingError(f"No decodable frames in {path.name}")

        rgb = best_frame.to_ndarray(format="rgb24")
        return DecodedFrameMatch(
            rgb=rgb,
            width=int(rgb.shape[1]),
            height=int(rgb.shape[0]),
            target_offset_us=target_offset_us,
            actual_offset_us=best_offset_us,
            offset_error_us=best_offset_us - target_offset_us,
            pts=best_pts,
        )
