"""VL.2 reusable ordered clip frame sampler with bounded frame/pixel budgets and PTS/UTC lineage."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal

import av
import cv2
import numpy as np

from backend.app.database.models import Recording
from backend.app.media.timestamps import clock_basis_label, ensure_utc
from vision.processing import rotate_frame


@dataclass(frozen=True, slots=True)
class ClipSampleRequest:
    """Bounded clip sampling request anchored to a playable Recording."""

    recording_id: str
    start_offset_us: int
    end_offset_us: int
    max_frames: int = 8
    max_pixels: int = 4_000_000
    sampling_policy: Literal["uniform", "keyframe_endpoints"] = "keyframe_endpoints"
    event_offsets_us: tuple[int, ...] = ()
    crop_transform: tuple[float, float, float, float] | None = None  # normalized [x1, y1, x2, y2]

    def __post_init__(self) -> None:
        if self.start_offset_us < 0 or self.end_offset_us <= self.start_offset_us:
            raise ValueError(f"Invalid clip bounds [{self.start_offset_us}, {self.end_offset_us})")
        if not (1 <= self.max_frames <= 64):
            raise ValueError(f"max_frames must be in [1, 64], got {self.max_frames}")
        if self.max_pixels <= 0:
            raise ValueError(f"max_pixels must be > 0, got {self.max_pixels}")


@dataclass(frozen=True, slots=True)
class DiscontinuityRecord:
    """Explicit PTS discontinuity observed while scanning a clip."""

    frame_index: int
    prev_pts_us: int
    curr_pts_us: int
    reason: str


@dataclass(frozen=True, slots=True)
class SampledFrame:
    """Single ordered frame with explicit PTS/UTC lineage or unresolved-timestamp flag."""

    frame_index: int
    rgb: np.ndarray
    width: int
    height: int
    source_pts_us: int | None
    recording_offset_us: int | None
    capture_at_utc: datetime | None
    clock_quality: str
    clock_basis: str
    unresolved_timestamp: bool
    rotation_applied_deg: Literal[0, 90, 180, 270]
    crop_transform: tuple[float, float, float, float] | None
    recording_id: str
    playback_ref: str | None


@dataclass(frozen=True, slots=True)
class ClipSampleResult:
    """Ordered clip sampling output with budget and discontinuity metadata."""

    recording_id: str
    frames: list[SampledFrame]
    discontinuities: list[DiscontinuityRecord] = field(default_factory=list)
    missing_frame_count: int = 0
    total_pixels: int = 0
    truncated_by_budget: bool = False


def _norm_rot(raw: Any) -> Literal[0, 90, 180, 270]:
    try:
        deg = int(raw or 0) % 360
    except (TypeError, ValueError):
        return 0
    return deg if deg in (0, 90, 180, 270) else 0  # type: ignore[return-value]


def _apply_norm_crop(rgb: np.ndarray, crop: tuple[float, float, float, float] | None) -> np.ndarray:
    if crop is None:
        return rgb
    x1, y1, x2, y2 = crop
    if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
        raise ValueError(f"Invalid normalized crop_transform: {crop}")
    h, w = rgb.shape[:2]
    px1, px2 = max(0, round(x1 * w)), min(w, round(x2 * w))
    py1, py2 = max(0, round(y1 * h)), min(h, round(y2 * h))
    if px2 <= px1 or py2 <= py1:
        raise ValueError(f"Empty crop region for {w}x{h}: {crop}")
    return rgb[py1:py2, px1:px2].copy()


def _select_indices(
    candidates: list[tuple[int, int | None]],
    max_frames: int,
    policy: Literal["uniform", "keyframe_endpoints"],
    event_offsets_us: tuple[int, ...],
) -> list[int]:
    n = len(candidates)
    if n <= max_frames:
        return list(range(n))

    selected: set[int] = set()
    if policy == "keyframe_endpoints":
        selected.add(0)
        selected.add(n - 1)
        for ev_us in event_offsets_us:
            best_i = min(
                range(n),
                key=lambda i: abs((candidates[i][1] if candidates[i][1] is not None else -1) - ev_us),
            )
            selected.add(best_i)

    # Fill remaining slots uniformly across [0, n-1]
    remaining = max_frames - len(selected)
    if remaining > 0:
        for k in range(max_frames):
            idx = round(k * (n - 1) / max(1, max_frames - 1))
            selected.add(idx)
            if len(selected) >= max_frames:
                break

    return sorted(selected)[:max_frames]


def sample_clip_frames(
    recording: Recording,
    media_path: Path,
    request: ClipSampleRequest,
    *,
    container_factory: Callable[..., Any] | None = None,
    discontinuity_gap_us: int = 10_000_000,
) -> ClipSampleResult:
    """Sample ordered RGB frames from a Recording within frame and pixel budgets."""
    if recording.id != request.recording_id:
        raise ValueError(f"Recording ID mismatch: {recording.id} != {request.recording_id}")
    if recording.status != "ready":
        raise ValueError(f"Recording {recording.id} is not playable (status={recording.status})")
    if container_factory is None and not media_path.is_file():
        raise FileNotFoundError(f"Recording media missing: {media_path}")

    open_fn = container_factory or av.open
    start_utc = ensure_utc(recording.capture_start)
    cq = recording.clock_quality or "unknown"
    cb = clock_basis_label(cq)

    # Pass 1: Lightweight metadata & discontinuity scan without materializing RGB arrays.
    # Tuple fields: (orig_frame_idx, recording_offset_us, source_pts_us, rotation_deg)
    candidates: list[tuple[int, int | None, int | None, Literal[0, 90, 180, 270]]] = []
    discontinuities: list[DiscontinuityRecord] = []
    missing_frames = 0
    prev_offset_us: int | None = None

    with open_fn(str(media_path)) as container:
        streams = getattr(container.streams, "video", [])
        if not streams:
            raise ValueError(f"No video stream in {media_path}")
        stream = streams[0]
        stream_tb = getattr(stream, "time_base", None)
        stream_rot = _norm_rot((getattr(stream, "metadata", None) or {}).get("rotate"))

        for idx, frame in enumerate(container.decode(stream)):
            if frame is None:
                missing_frames += 1
                continue
            tb = getattr(frame, "time_base", None) or stream_tb
            if frame.pts is not None and tb is not None:
                raw_pts_us = round(Fraction(frame.pts) * Fraction(tb) * 1_000_000)
                offset_us = raw_pts_us - recording.origin_pts_us
                if offset_us < request.start_offset_us:
                    continue
                if offset_us >= request.end_offset_us:
                    break
                if prev_offset_us is not None:
                    if offset_us < prev_offset_us:
                        discontinuities.append(
                            DiscontinuityRecord(idx, prev_offset_us, offset_us, "backward_pts")
                        )
                    elif (offset_us - prev_offset_us) > discontinuity_gap_us:
                        discontinuities.append(
                            DiscontinuityRecord(idx, prev_offset_us, offset_us, "pts_jump")
                        )
                prev_offset_us = offset_us
            else:
                raw_pts_us = None
                offset_us = None  # Preserve unresolved timestamp explicitly!

            rot = _norm_rot(getattr(frame, "rotation", None)) or stream_rot
            candidates.append((idx, offset_us, raw_pts_us, rot))

    if not candidates:
        return ClipSampleResult(
            recording_id=recording.id,
            frames=[],
            discontinuities=discontinuities,
            missing_frame_count=missing_frames,
            total_pixels=0,
            truncated_by_budget=False,
        )

    chosen_indices = _select_indices(
        [(i, off) for i, off, _, _ in candidates],
        request.max_frames,
        request.sampling_policy,
        request.event_offsets_us,
    )
    chosen_meta_by_orig_idx = {candidates[pos][0]: candidates[pos] for pos in chosen_indices}
    max_target_idx = max(chosen_meta_by_orig_idx)

    per_frame_budget = max(1, request.max_pixels // max(1, len(chosen_indices)))
    sampled: list[SampledFrame] = []
    total_pixels = 0
    truncated_by_budget = len(candidates) > len(chosen_indices)

    # Pass 2: Materialize RGB arrays ONLY for the selected frame indices within budget.
    with open_fn(str(media_path)) as container:
        streams = getattr(container.streams, "video", [])
        if not streams:
            raise ValueError(f"No video stream in {media_path}")
        stream = streams[0]

        for idx, frame in enumerate(container.decode(stream)):
            if idx > max_target_idx:
                break
            meta = chosen_meta_by_orig_idx.get(idx)
            if meta is None or frame is None:
                continue

            orig_idx, offset_us, raw_pts_us, rot = meta
            rgb = frame.to_ndarray(format="rgb24")
            if rot != 0:
                rgb = rotate_frame(rgb, rot)
            rgb = _apply_norm_crop(rgb, request.crop_transform)

            h, w = rgb.shape[:2]
            if w * h > per_frame_budget:
                scale = (per_frame_budget / float(w * h)) ** 0.5
                nw = max(1, int(w * scale))
                nh = max(1, int(h * scale))
                rgb = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA)
                h, w = rgb.shape[:2]
                truncated_by_budget = True

            if total_pixels + (w * h) > request.max_pixels and sampled:
                truncated_by_budget = True
                break

            total_pixels += w * h
            unresolved = raw_pts_us is None or offset_us is None
            cap_utc = None if unresolved else (start_utc + timedelta(microseconds=max(0, offset_us)))
            playback_ref = (
                f"/api/v1/recordings/{recording.id}/frame?offset_us={offset_us}"
                if not unresolved
                else None
            )
            sampled.append(
                SampledFrame(
                    frame_index=orig_idx,
                    rgb=rgb,
                    width=w,
                    height=h,
                    source_pts_us=raw_pts_us,
                    recording_offset_us=offset_us,
                    capture_at_utc=cap_utc,
                    clock_quality=cq,
                    clock_basis=cb,
                    unresolved_timestamp=unresolved,
                    rotation_applied_deg=rot,
                    crop_transform=request.crop_transform,
                    recording_id=recording.id,
                    playback_ref=playback_ref,
                )
            )

    return ClipSampleResult(
        recording_id=recording.id,
        frames=sampled,
        discontinuities=discontinuities,
        missing_frame_count=missing_frames,
        total_pixels=total_pixels,
        truncated_by_budget=truncated_by_budget,
    )
