"""Periodic half-open segment planning and sequential PyAV scene sampling for E.2."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

from backend.app.database.models import Recording
from backend.app.media.timestamps import (
    TimestampMappingError,
    pts_to_offset_us,
    recording_offset_to_capture_at,
)

DEFAULT_SEGMENT_WINDOW_US = 5_000_000
DEFAULT_SAMPLE_OFFSETS_IN_WINDOW_US = (0, 2_500_000)


@dataclass(frozen=True, slots=True)
class SegmentWindow:
    """Half-open [start_offset_us, end_offset_us) window within one recording and epoch."""

    segment_key: str
    recording_id: str
    source_id: str
    epoch_id: str
    start_offset_us: int
    end_offset_us: int
    capture_start: datetime
    capture_end: datetime
    index_version: str
    sample_offsets_us: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class DecodedSceneSample:
    """Sequential PyAV decoded RGB frame paired with requested and actual PTS-derived offsets."""

    requested_offset_us: int
    actual_offset_us: int
    rgb: np.ndarray
    width: int
    height: int


def make_segment_key(
    *,
    recording_id: str,
    start_offset_us: int,
    end_offset_us: int,
    index_version: str,
) -> str:
    """Canonical idempotency key for a visual segment window."""
    return f"{recording_id}:{start_offset_us}:{end_offset_us}:{index_version}"


def build_segment_windows(
    recording: Recording,
    *,
    window_us: int = DEFAULT_SEGMENT_WINDOW_US,
    sample_offsets_in_window_us: Sequence[int] = DEFAULT_SAMPLE_OFFSETS_IN_WINDOW_US,
    index_version: str = "e2-openclip-v1",
) -> list[SegmentWindow]:
    """Partition a finalized recording into half-open [start, end) windows clipped to duration_us."""
    if window_us <= 0:
        raise ValueError(f"window_us must be positive, got {window_us}")
    if recording.status != "ready":
        raise TimestampMappingError(f"Recording {recording.id} is not ready (status={recording.status})")
    if recording.duration_us <= 0 or recording.capture_end is None:
        raise TimestampMappingError(f"Recording {recording.id} lacks positive duration_us/capture_end")
    if (recording.clock_quality or "unknown") == "unknown":
        raise TimestampMappingError(f"Recording {recording.id} has unsupported clock_quality='unknown'")

    clean_offsets = sorted({off for off in sample_offsets_in_window_us if off >= 0})
    if not clean_offsets:
        clean_offsets = [0]

    windows: list[SegmentWindow] = []
    start_us = 0
    while start_us < recording.duration_us:
        end_us = min(recording.duration_us, start_us + window_us)
        planned = tuple(start_us + off for off in clean_offsets if (start_us + off) < end_us)
        if not planned:
            planned = (start_us,)
        cap_start = recording_offset_to_capture_at(recording, start_us).capture_at
        cap_end = recording_offset_to_capture_at(recording, end_us).capture_at
        windows.append(
            SegmentWindow(
                segment_key=make_segment_key(
                    recording_id=recording.id,
                    start_offset_us=start_us,
                    end_offset_us=end_us,
                    index_version=index_version,
                ),
                recording_id=recording.id,
                source_id=recording.source_id,
                epoch_id=recording.epoch_id,
                start_offset_us=start_us,
                end_offset_us=end_us,
                capture_start=cap_start,
                capture_end=cap_end,
                index_version=index_version,
                sample_offsets_us=planned,
            )
        )
        start_us = end_us
    return windows


def sample_segment_frames(
    media_path: Path,
    sample_offsets_us: Sequence[int],
    *,
    origin_pts_us: int = 0,
    window_start_us: int = 0,
    window_end_us: int | None = None,
) -> list[DecodedSceneSample]:
    """Decode planned scene frames in one sequential PyAV pass without repeated per-frame seeks."""
    targets = sorted(int(t) for t in sample_offsets_us)
    if not targets:
        return []

    samples: list[DecodedSceneSample] = []
    target_idx = 0
    last_in_window: tuple[int, np.ndarray, int, int] | None = None

    with av.open(str(media_path)) as container:
        if not container.streams.video:
            return []
        stream = container.streams.video[0]
        tb: Fraction | None = stream.time_base

        # Seek once near window_start_us when advancing deep into a long recording,
        # then iterate sequentially across all target offsets in the segment.
        if window_start_us > 0 and tb is not None and tb > 0:
            seek_pts = round(Fraction(origin_pts_us + window_start_us, 1_000_000) / Fraction(tb))
            try:
                container.seek(max(0, seek_pts), stream=stream, any_frame=False, backward=True)
            except av.error.FFmpegError:
                pass

        for frame in container.decode(stream):
            if frame.pts is None or tb is None:
                continue
            try:
                actual_us = pts_to_offset_us(frame.pts, tb, origin_pts_us=origin_pts_us)
            except TimestampMappingError:
                continue

            if actual_us < window_start_us:
                continue
            if window_end_us is not None and actual_us >= window_end_us:
                break

            rgb = frame.to_ndarray(format="rgb24")
            h, w = int(rgb.shape[0]), int(rgb.shape[1])
            last_in_window = (actual_us, rgb, w, h)

            while target_idx < len(targets) and actual_us >= targets[target_idx]:
                samples.append(
                    DecodedSceneSample(
                        requested_offset_us=targets[target_idx],
                        actual_offset_us=actual_us,
                        rgb=rgb,
                        width=w,
                        height=h,
                    )
                )
                target_idx += 1

            if target_idx >= len(targets):
                break

        # Partial EOF fallback: if a target fell after the last keyframe/frame inside the window,
        # still emit at least the last decoded frame in the window if no samples were captured yet.
        if not samples and last_in_window is not None:
            actual_us, rgb, w, h = last_in_window
            samples.append(
                DecodedSceneSample(
                    requested_offset_us=targets[0],
                    actual_offset_us=actual_us,
                    rgb=rgb,
                    width=w,
                    height=h,
                )
            )

    return samples
