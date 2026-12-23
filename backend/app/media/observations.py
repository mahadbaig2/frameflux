"""Traceable observation selection, padded crop extraction, and persistence for D.4."""
from __future__ import annotations

import hashlib
import math
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from uuid import uuid4

import cv2
import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import settings
from backend.app.database.models import Recording, TemporalEvent, VisualObservation
from backend.app.media.archive import resolve_storage_path
from backend.app.media.playback import validate_playable_recording
from backend.app.media.timestamps import (
    TimestampMappingError,
    capture_at_to_recording_offset,
    decode_frame_at_offset,
    recording_offset_to_capture_at,
)
from vision.processing import rgb_to_bgr

DEFAULT_CROP_PADDING_RATIO = 0.10
DEFAULT_MIN_CROP_PX = 16
DEFAULT_PERIODIC_INTERVAL_US = 5_000_000
DEFAULT_APPEARANCE_SHIFT = 0.35


class ObservationExtractionError(RuntimeError):
    """Base error for observation validation, decoding, or crop extraction."""


class InvalidObservationBoxError(ObservationExtractionError):
    """Raised when a normalized bounding box is malformed or out of bounds."""


class TinyCropRejectedError(ObservationExtractionError):
    """Raised when a padded crop falls below minimum pixel dimensions."""


class UncorrelatedEventError(ObservationExtractionError):
    """Raised when attempting to link an observation to an uncorrelated live event."""


@dataclass(frozen=True, slots=True)
class ObservationCandidate:
    """Candidate observation to be filtered, decoded, cropped, and persisted."""

    offset_us: int
    kind: Literal["crop", "event", "scene"]
    track_id: str | None = None
    object_class: str | None = None
    confidence: float | None = None
    bbox_xyxy: tuple[float, float, float, float] | None = None
    event_id: str | None = None
    session_id: str | None = None
    segment_id: str | None = None
    zone_transition: bool = False
    model_id: str = "mobilenet-ssd"
    model_version: str = "unknown"
    pipeline_version: str = "d4-v1"
    tracker_config_hash: str | None = None
    rule_revision: int | None = None
    geometry_revision: int | None = None
    detector_release_id: str | None = None


@dataclass(frozen=True, slots=True)
class SelectedObservation:
    """Candidate paired with its explicit selection reason."""

    candidate: ObservationCandidate
    selection_reason: str


@dataclass(frozen=True, slots=True)
class ObservationBatchResult:
    """Outcome summary of persisting observations for a recording."""

    inserted: list[VisualObservation]
    skipped_duplicates: int
    dropped_reasons: dict[str, int]


def make_observation_key(
    *,
    recording_id: str,
    offset_us: int,
    kind: str,
    track_id: str | None,
    model_id: str,
    model_version: str,
    pipeline_version: str,
    tracker_config_hash: str | None = None,
    rule_revision: int | None = None,
    geometry_revision: int | None = None,
) -> str:
    """Build a stable idempotency key for a visual observation."""
    base = (
        f"{recording_id}:{offset_us}:{kind}:{track_id or 'none'}:"
        f"{model_id}@{model_version}:{pipeline_version}"
    )
    if tracker_config_hash is None:
        return base
    suffix = f":{tracker_config_hash[:12]}"
    if rule_revision is not None:
        suffix += f":r{rule_revision}"
    if geometry_revision is not None:
        suffix += f":g{geometry_revision}"
    return f"{base}{suffix}"


def select_track_observations(
    candidates: Sequence[ObservationCandidate],
    *,
    periodic_interval_us: int = DEFAULT_PERIODIC_INTERVAL_US,
    appearance_shift_threshold: float = DEFAULT_APPEARANCE_SHIFT,
) -> list[SelectedObservation]:
    """Select representative observations rather than persisting every transient box."""
    ordered = sorted(candidates, key=lambda c: c.offset_us)
    selected: list[SelectedObservation] = []
    last_state: dict[str, tuple[int, str | None, tuple[float, float, float, float] | None]] = {}

    for cand in ordered:
        if cand.kind == "scene" or cand.track_id is None:
            reason = "event_keyframe" if cand.kind == "event" else "periodic_scene"
            selected.append(SelectedObservation(candidate=cand, selection_reason=reason))
            continue

        prev = last_state.get(cand.track_id)
        if prev is None:
            selected.append(SelectedObservation(candidate=cand, selection_reason="first_confirmed"))
            last_state[cand.track_id] = (cand.offset_us, cand.object_class, cand.bbox_xyxy)
            continue

        prev_us, prev_cls, prev_box = prev
        if cand.zone_transition:
            selected.append(SelectedObservation(candidate=cand, selection_reason="zone_transition"))
            last_state[cand.track_id] = (cand.offset_us, cand.object_class, cand.bbox_xyxy)
            continue

        appearance_changed = cand.object_class != prev_cls
        if not appearance_changed and cand.bbox_xyxy is not None and prev_box is not None:
            pw = max(1e-6, prev_box[2] - prev_box[0])
            ph = max(1e-6, prev_box[3] - prev_box[1])
            cw = max(1e-6, cand.bbox_xyxy[2] - cand.bbox_xyxy[0])
            ch = max(1e-6, cand.bbox_xyxy[3] - cand.bbox_xyxy[1])
            area_ratio = abs((cw * ch) - (pw * ph)) / max(1e-6, pw * ph)
            cx_shift = abs(((cand.bbox_xyxy[0] + cand.bbox_xyxy[2]) - (prev_box[0] + prev_box[2])) * 0.5) / pw
            cy_shift = abs(((cand.bbox_xyxy[1] + cand.bbox_xyxy[3]) - (prev_box[1] + prev_box[3])) * 0.5) / ph
            if max(area_ratio, cx_shift, cy_shift) >= appearance_shift_threshold:
                appearance_changed = True

        if appearance_changed:
            selected.append(SelectedObservation(candidate=cand, selection_reason="appearance_change"))
            last_state[cand.track_id] = (cand.offset_us, cand.object_class, cand.bbox_xyxy)
            continue

        if (cand.offset_us - prev_us) >= periodic_interval_us:
            selected.append(SelectedObservation(candidate=cand, selection_reason="periodic_fallback"))
            last_state[cand.track_id] = (cand.offset_us, cand.object_class, cand.bbox_xyxy)

    return selected


def compute_padded_crop_bounds(
    bbox_xyxy: tuple[float, float, float, float],
    frame_width: int,
    frame_height: int,
    *,
    padding_ratio: float = DEFAULT_CROP_PADDING_RATIO,
    min_crop_px: int = DEFAULT_MIN_CROP_PX,
) -> tuple[int, int, int, int]:
    """Validate normalized bbox, apply padding, clamp to frame bounds, and reject tiny crops."""
    if frame_width <= 0 or frame_height <= 0:
        raise InvalidObservationBoxError(f"Invalid frame dimensions: {frame_width}x{frame_height}")
    x1, y1, x2, y2 = bbox_xyxy
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2)):
        raise InvalidObservationBoxError(f"Non-finite bbox coordinates: {bbox_xyxy}")
    if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
        raise InvalidObservationBoxError(f"Normalized bbox must satisfy 0<=x1<x2<=1 and 0<=y1<y2<=1, got {bbox_xyxy}")

    bw = (x2 - x1) * frame_width
    bh = (y2 - y1) * frame_height
    pad_x = bw * padding_ratio
    pad_y = bh * padding_ratio

    cx1 = max(0, math.floor(x1 * frame_width - pad_x))
    cy1 = max(0, math.floor(y1 * frame_height - pad_y))
    cx2 = min(frame_width, math.ceil(x2 * frame_width + pad_x))
    cy2 = min(frame_height, math.ceil(y2 * frame_height + pad_y))

    if (cx2 - cx1) < min_crop_px or (cy2 - cy1) < min_crop_px:
        raise TinyCropRejectedError(
            f"Padded crop {(cx2 - cx1)}x{(cy2 - cy1)}px below minimum {min_crop_px}px"
        )
    return cx1, cy1, cx2, cy2


def _atomic_write_jpeg(dest: Path, rgb_crop: np.ndarray) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    bgr = rgb_to_bgr(rgb_crop)
    ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ObservationExtractionError("Failed to JPEG-encode observation crop")
    raw = buf.tobytes()
    digest = hashlib.sha256(raw).hexdigest()
    tmp_path = dest.with_name(f".{dest.name}.{uuid4().hex[:8]}.tmp")
    try:
        tmp_path.write_bytes(raw)
        os.replace(tmp_path, dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return digest


def build_candidate_from_event(
    event: TemporalEvent,
    recording: Recording,
    *,
    bbox_xyxy: tuple[float, float, float, float] | None = None,
    pipeline_version: str = "d4-v1",
    tracker_config_hash: str | None = None,
    detector_release_id: str | None = None,
) -> ObservationCandidate:
    """Create an ObservationCandidate from a TemporalEvent using verified recording provenance.

    Derives the recording-local offset via B.4's inverse mapping from `event.capture_at`
    while leaving `event.confirmation_us` untouched on the TemporalEvent row.
    """
    if event.recording_id is None or event.capture_at is None:
        raise UncorrelatedEventError(
            f"Event {event.id} has uncorrelated epoch/recording provenance and cannot be linked"
        )
    if event.recording_id != recording.id or event.stream_id != recording.source_id:
        raise UncorrelatedEventError(
            f"Event {event.id} provenance ({event.stream_id}/{event.recording_id}) "
            f"does not match recording ({recording.source_id}/{recording.id})"
        )
    if event.epoch_id is not None and event.epoch_id != recording.epoch_id:
        raise UncorrelatedEventError(
            f"Event {event.id} epoch {event.epoch_id} does not match recording epoch {recording.epoch_id}"
        )
    if (recording.clock_quality or "unknown") == "unknown":
        raise TimestampMappingError(f"Recording {recording.id} has unsupported clock_quality='unknown'")

    mapped = capture_at_to_recording_offset(recording, event.capture_at)
    return ObservationCandidate(
        offset_us=mapped.offset_us,
        kind="event" if bbox_xyxy is None else "crop",
        track_id=event.track_id,
        object_class=event.object_class,
        confidence=event.confidence_max,
        bbox_xyxy=bbox_xyxy,
        event_id=event.id,
        session_id=event.session_id,
        zone_transition=event.event_type in ("object_entered_zone", "object_exited_zone"),
        model_id=event.model_id,
        model_version=event.model_version,
        pipeline_version=pipeline_version,
        tracker_config_hash=tracker_config_hash or event.tracker_config_hash,
        rule_revision=event.rule_revision,
        geometry_revision=event.geometry_revision,
        detector_release_id=detector_release_id or event.detector_release_id,
    )


async def persist_recording_observations(
    db: AsyncSession,
    recording: Recording,
    candidates: Sequence[ObservationCandidate],
    *,
    recordings_dir: Path | None = None,
    evidence_dir: Path | None = None,
    padding_ratio: float = DEFAULT_CROP_PADDING_RATIO,
    min_crop_px: int = DEFAULT_MIN_CROP_PX,
    periodic_interval_us: int = DEFAULT_PERIODIC_INTERVAL_US,
    apply_selection: bool = True,
    commit: bool = True,
) -> ObservationBatchResult:
    """Decode verified recording frames, extract padded crops, and persist observations atomically."""
    if (recording.clock_quality or "unknown") == "unknown" or recording.capture_end is None:
        raise TimestampMappingError(
            f"Recording {recording.id} lacks supported clock_quality/capture_end provenance"
        )
    media_path = validate_playable_recording(recording, recordings_dir=recordings_dir)
    ev_base = evidence_dir or settings.evidence_dir

    selected = (
        select_track_observations(candidates, periodic_interval_us=periodic_interval_us)
        if apply_selection
        else [SelectedObservation(candidate=c, selection_reason="explicit") for c in candidates]
    )

    inserted: list[VisualObservation] = []
    skipped_duplicates = 0
    dropped_reasons: dict[str, int] = {}
    written_files: list[Path] = []
    expires_at = datetime.now(UTC) + timedelta(days=settings.evidence_retention_days)

    try:
        for item in selected:
            cand = item.candidate
            obs_key = make_observation_key(
                recording_id=recording.id,
                offset_us=cand.offset_us,
                kind=cand.kind,
                track_id=cand.track_id,
                model_id=cand.model_id,
                model_version=cand.model_version,
                pipeline_version=cand.pipeline_version,
                tracker_config_hash=cand.tracker_config_hash,
                rule_revision=cand.rule_revision,
                geometry_revision=cand.geometry_revision,
            )
            existing = await db.scalar(
                select(VisualObservation.id).where(VisualObservation.observation_key == obs_key)
            )
            if existing is not None:
                skipped_duplicates += 1
                continue

            # Validate requested offset bounds before decoding, then compute capture_at from decoded actual_offset_us.
            recording_offset_to_capture_at(recording, cand.offset_us)
            decoded = decode_frame_at_offset(
                media_path, cand.offset_us, origin_pts_us=recording.origin_pts_us
            )
            mapped = recording_offset_to_capture_at(recording, decoded.actual_offset_us)

            obs_id = str(uuid4())
            crop_key: str | None = None
            crop_sha: str | None = None
            cx1 = cy1 = cx2 = cy2 = None
            pad_used: float | None = None

            if cand.bbox_xyxy is not None:
                try:
                    cx1, cy1, cx2, cy2 = compute_padded_crop_bounds(
                        cand.bbox_xyxy,
                        decoded.width,
                        decoded.height,
                        padding_ratio=padding_ratio,
                        min_crop_px=min_crop_px,
                    )
                except InvalidObservationBoxError:
                    dropped_reasons["invalid_box"] = dropped_reasons.get("invalid_box", 0) + 1
                    continue
                except TinyCropRejectedError:
                    dropped_reasons["tiny_crop"] = dropped_reasons.get("tiny_crop", 0) + 1
                    continue

                crop_rgb = decoded.rgb[cy1:cy2, cx1:cx2]
                crop_key = f"observations/{recording.source_id}/{recording.id}/{obs_id}.jpg"
                dest = resolve_storage_path(ev_base, crop_key)
                crop_sha = _atomic_write_jpeg(dest, crop_rgb)
                written_files.append(dest)
                pad_used = padding_ratio

            row = VisualObservation(
                id=obs_id,
                observation_key=obs_key,
                recording_id=recording.id,
                source_id=recording.source_id,
                epoch_id=recording.epoch_id,
                session_id=cand.session_id,
                event_id=cand.event_id,
                segment_id=cand.segment_id,
                kind=cand.kind,
                selection_reason=item.selection_reason,
                offset_us=decoded.actual_offset_us,
                capture_at=mapped.capture_at,
                clock_quality=mapped.clock_quality,
                track_id=cand.track_id,
                object_class=cand.object_class,
                confidence=cand.confidence,
                bbox_x1=cand.bbox_xyxy[0] if cand.bbox_xyxy else None,
                bbox_y1=cand.bbox_xyxy[1] if cand.bbox_xyxy else None,
                bbox_x2=cand.bbox_xyxy[2] if cand.bbox_xyxy else None,
                bbox_y2=cand.bbox_xyxy[3] if cand.bbox_xyxy else None,
                frame_width=decoded.width,
                frame_height=decoded.height,
                crop_key=crop_key,
                crop_sha256=crop_sha,
                crop_x1_px=cx1,
                crop_y1_px=cy1,
                crop_x2_px=cx2,
                crop_y2_px=cy2,
                crop_padding_ratio=pad_used,
                model_id=cand.model_id,
                model_version=cand.model_version,
                pipeline_version=cand.pipeline_version,
                tracker_config_hash=cand.tracker_config_hash,
                rule_revision=cand.rule_revision,
                geometry_revision=cand.geometry_revision,
                detector_release_id=cand.detector_release_id,
                expires_at=expires_at,
            )
            db.add(row)
            inserted.append(row)

        if commit:
            await db.commit()
        else:
            await db.flush()
    except Exception:
        if commit:
            await db.rollback()
        for path in written_files:
            path.unlink(missing_ok=True)
        raise

    if commit:
        for row in inserted:
            await db.refresh(row)

    return ObservationBatchResult(
        inserted=inserted,
        skipped_duplicates=skipped_duplicates,
        dropped_reasons=dropped_reasons,
    )
