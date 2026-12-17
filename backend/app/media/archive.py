"""Atomic archive segment probing, publication, and crash reconciliation."""
from __future__ import annotations

import hashlib
import os
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

import av
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.models import CoverageInterval, Recording
from backend.app.media.contracts import ClockQuality

SUPPORTED_ARCHIVE_CODECS = frozenset({"h264", "hevc", "h265"})


class ArchiveError(RuntimeError):
    """Base error for archive segment operations."""


class SegmentProbeError(ArchiveError):
    """Raised when a staged segment is corrupt, empty, or unplayable."""


class UnsupportedCodecError(ArchiveError):
    """Raised when a segment codec is not supported by the archive policy."""


class DiskQuotaError(ArchiveError):
    """Raised when free disk space is below the configured threshold."""


@dataclass(frozen=True, slots=True)
class SegmentProbeInfo:
    """Verified media properties of a finalized segment."""

    codec: str
    width: int
    height: int
    fps: float
    duration_us: int
    origin_pts_us: int
    frame_count: int
    byte_size: int


def compute_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a finalized file."""
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def check_disk_space(root: Path, min_free_bytes: int) -> None:
    """Ensure target filesystem has at least `min_free_bytes` available."""
    root.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(root)
    if usage.free < min_free_bytes:
        raise DiskQuotaError(f"Insufficient disk space: {usage.free} < {min_free_bytes} bytes")


def resolve_storage_path(recordings_dir: Path, storage_key: str) -> Path:
    """Resolve a relative storage_key inside recordings_dir with path-containment check."""
    if Path(storage_key).is_absolute() or ".." in Path(storage_key).parts:
        raise ArchiveError(f"Unsafe storage_key: {storage_key}")
    base = recordings_dir.resolve()
    target = (base / storage_key).resolve()
    if not target.is_relative_to(base):
        raise ArchiveError(f"Path traversal rejected for storage_key: {storage_key}")
    return target


def probe_segment(
    path: Path,
    *,
    allowed_codecs: frozenset[str] = SUPPORTED_ARCHIVE_CODECS,
) -> SegmentProbeInfo:
    """Verify segment container, streams, codec, playability, and exact PTS duration."""
    if not path.is_file() or path.stat().st_size <= 0:
        raise SegmentProbeError(f"Segment missing or empty: {path.name}")

    byte_size = path.stat().st_size
    try:
        with av.open(str(path)) as container:
            video_streams = getattr(container.streams, "video", [])
            if not video_streams:
                raise SegmentProbeError(f"Segment has no video stream: {path.name}")
            stream = video_streams[0]
            codec = (getattr(stream.codec_context, "name", None) or "").lower()
            if not codec:
                raise SegmentProbeError(f"Unknown codec in segment: {path.name}")
            if codec not in allowed_codecs:
                raise UnsupportedCodecError(f"Unsupported archive codec '{codec}' in {path.name}")

            width = int(getattr(stream.codec_context, "width", 0) or 0)
            height = int(getattr(stream.codec_context, "height", 0) or 0)
            avg_rate = getattr(stream, "average_rate", None)
            fps = float(avg_rate) if avg_rate else 0.0

            tb = getattr(stream, "time_base", None)
            first_pts_us: int | None = None
            last_pts_us: int | None = None
            last_dur_us = 0
            frame_count = 0

            for frame in container.decode(stream):
                frame_count += 1
                if width <= 0 or height <= 0:
                    width = int(frame.width)
                    height = int(frame.height)
                if frame.pts is not None and tb is not None:
                    pts_us = round(Fraction(frame.pts) * Fraction(tb) * 1_000_000)
                    if first_pts_us is None:
                        first_pts_us = pts_us
                    last_pts_us = pts_us
                if getattr(frame, "duration", None) and tb is not None:
                    last_dur_us = max(last_dur_us, round(Fraction(frame.duration) * Fraction(tb) * 1_000_000))

            if frame_count == 0 or width <= 0 or height <= 0:
                raise SegmentProbeError(f"Segment contains no decodable video frames: {path.name}")

            duration_us = 0
            if first_pts_us is not None and last_pts_us is not None and last_pts_us > first_pts_us:
                frame_step = last_dur_us or (round(1_000_000 / fps) if fps > 0 else 41_667)
                duration_us = (last_pts_us - first_pts_us) + frame_step
            elif getattr(stream, "duration", None) and tb is not None:
                duration_us = round(Fraction(stream.duration) * Fraction(tb) * 1_000_000)
            elif getattr(container, "duration", None):
                duration_us = int(container.duration)
            elif fps > 0:
                duration_us = round(frame_count * 1_000_000 / fps)

            if duration_us <= 0:
                duration_us = max(1, round(frame_count * 1_000_000 / (fps or 24.0)))

            return SegmentProbeInfo(
                codec=codec,
                width=width,
                height=height,
                fps=round(fps, 3) if fps > 0 else 0.0,
                duration_us=int(duration_us),
                origin_pts_us=int(first_pts_us or 0),
                frame_count=frame_count,
                byte_size=byte_size,
            )
    except (SegmentProbeError, UnsupportedCodecError):
        raise
    except Exception as exc:
        raise SegmentProbeError(f"Failed to probe segment {path.name}: {exc}") from exc


def quarantine_staging_file(staging_path: Path, quarantine_dir: Path) -> Path | None:
    """Move an orphan or corrupt staging file into quarantine (never playable)."""
    if not staging_path.exists():
        return None
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    dest = quarantine_dir / f"{uuid4()}_{staging_path.name}"
    os.replace(staging_path, dest)
    return dest


async def publish_segment_atomically(
    db: AsyncSession,
    *,
    staging_path: Path,
    recordings_dir: Path,
    source_id: str,
    epoch_id: str,
    segment_index: int,
    capture_start: datetime,
    clock_quality: ClockQuality,
    min_free_bytes: int = 0,
    recording_id: str | None = None,
) -> Recording:
    """Probe, hash, atomically move, and transactionally persist a finalized segment."""
    if min_free_bytes > 0:
        check_disk_space(recordings_dir, min_free_bytes)

    probe = probe_segment(staging_path)
    sha256 = compute_sha256(staging_path)
    rec_id = recording_id or str(uuid4())
    storage_key = f"{source_id}/{epoch_id}/{segment_index:06d}_{rec_id}.mp4"
    dest_path = resolve_storage_path(recordings_dir, storage_key)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    # Idempotent check before moving file
    existing = await db.scalar(select(Recording).where(Recording.id == rec_id))
    if existing is not None and existing.status == "ready":
        if staging_path.exists():
            staging_path.unlink(missing_ok=True)
        return existing

    os.replace(staging_path, dest_path)
    capture_end = capture_start + timedelta(microseconds=probe.duration_us)

    row = Recording(
        id=rec_id,
        source_id=source_id,
        epoch_id=epoch_id,
        storage_key=storage_key,
        capture_start=capture_start,
        capture_end=capture_end,
        origin_pts_us=probe.origin_pts_us,
        duration_us=probe.duration_us,
        clock_quality=clock_quality.value,
        codec=probe.codec,
        width=probe.width,
        height=probe.height,
        fps=probe.fps,
        byte_size=probe.byte_size,
        sha256=sha256,
        status="ready",
    )
    interval = CoverageInterval(
        id=str(uuid4()),
        source_id=source_id,
        epoch_id=epoch_id,
        kind="recorded",
        start_at=capture_start,
        end_at=capture_end,
        status="available",
        reason="recorded_segment",
        recording_id=rec_id,
        canonical_key=f"rec:{rec_id}",
    )
    db.add(row)
    db.add(interval)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing_row = await db.scalar(select(Recording).where(Recording.id == rec_id))
        if existing_row is not None:
            return existing_row
        raise
    await db.refresh(row)
    return row


async def record_coverage_gap(
    db: AsyncSession,
    *,
    source_id: str,
    epoch_id: str,
    start_at: datetime,
    end_at: datetime,
    reason: str,
    canonical_key: str | None = None,
) -> CoverageInterval:
    """Persist an explicit recorded coverage gap without duplicate intervals."""
    if end_at <= start_at:
        end_at = start_at + timedelta(microseconds=1)
    key = canonical_key or f"gap:{source_id}:{epoch_id}:{int(start_at.timestamp() * 1_000_000)}"
    existing = await db.scalar(select(CoverageInterval).where(CoverageInterval.canonical_key == key))
    if existing is not None:
        return existing

    gap = CoverageInterval(
        id=str(uuid4()),
        source_id=source_id,
        epoch_id=epoch_id,
        kind="recorded",
        start_at=start_at,
        end_at=end_at,
        status="gap",
        reason=reason[:256],
        recording_id=None,
        canonical_key=key,
    )
    db.add(gap)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = await db.scalar(select(CoverageInterval).where(CoverageInterval.canonical_key == key))
        if existing is not None:
            return existing
        raise
    await db.refresh(gap)
    return gap


async def reconcile_archive(
    db: AsyncSession,
    *,
    recordings_dir: Path,
    staging_dir: Path,
    quarantine_dir: Path,
    grace_seconds: int = 30,
) -> dict[str, int]:
    """Reconcile DB rows and filesystem state after crashes or restarts."""
    summary = {"missing_marked": 0, "writing_failed": 0, "staging_quarantined": 0}
    now = datetime.now(UTC)

    # 1. Ready DB rows with missing files -> missing + gap
    ready_rows = (await db.execute(select(Recording).where(Recording.status == "ready"))).scalars().all()
    for row in ready_rows:
        try:
            path = resolve_storage_path(recordings_dir, row.storage_key)
            exists = path.is_file()
        except ArchiveError:
            exists = False
        if not exists:
            row.status = "missing"
            row.error_reason = "archive_file_missing"
            summary["missing_marked"] += 1
            cov = await db.scalar(
                select(CoverageInterval).where(CoverageInterval.recording_id == row.id)
            )
            if cov is not None:
                cov.status = "gap"
                cov.reason = "archive_file_missing"

    # 2. Incomplete writing rows left by crash -> failed + gap
    writing_rows = (await db.execute(select(Recording).where(Recording.status == "writing"))).scalars().all()
    for row in writing_rows:
        row.status = "failed"
        row.error_reason = "interrupted_by_restart"
        summary["writing_failed"] += 1
        end_at = row.capture_end or (row.capture_start + timedelta(microseconds=max(1, row.duration_us)))
        db.add(
            CoverageInterval(
                id=str(uuid4()),
                source_id=row.source_id,
                epoch_id=row.epoch_id,
                kind="recorded",
                start_at=row.capture_start,
                end_at=end_at,
                status="gap",
                reason="interrupted_write",
                recording_id=row.id,
                canonical_key=f"gap:writing:{row.id}",
            )
        )

    await db.commit()

    # 3. Orphan staging files older than grace_seconds -> quarantine
    if staging_dir.exists():
        cutoff = now.timestamp() - max(0, grace_seconds)
        for p in staging_dir.rglob("*"):
            if p.is_file() and p.stat().st_mtime <= cutoff:
                quarantine_staging_file(p, quarantine_dir)
                summary["staging_quarantined"] += 1

    return summary
