"""ML.3 timestamped frame/clip extraction and 50-sample playback/timestamp audit."""
from __future__ import annotations

import hashlib
import json
import random
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from backend.app.database.models import Recording
from backend.app.media.archive import compute_sha256, probe_segment
from backend.app.media.timestamps import (
    clock_basis_label,
    decode_frame_at_offset,
    ensure_utc,
    recording_offset_to_capture_at,
)
from vision.contracts import EventType

_SYNTHETIC_FOOTAGE_KINDS = frozenset(
    {"synthetic_3d_simulation", "synthetic_3d_simulation_crop", "synthetic_timestamp_mechanics"}
)


@dataclass(frozen=True, slots=True)
class ExtractedSample:
    """Immutable extracted frame/clip sample with full B.3/B.4 source & timestamp lineage."""

    sample_id: str
    revision_id: str
    source_id: str
    recording_id: str
    source_sha256: str
    source_pts_us: int
    recording_offset_us: int
    origin_pts_us: int
    playback_ref: str
    capture_at_utc: str
    clock_quality: str
    clock_basis: str
    synthetic: bool
    width: int
    height: int
    crop_transform: str | None
    clip_start_us: int
    clip_end_us: int
    split: str
    recording_group: str
    media_path: str
    trajectory_labels: list[str] = field(default_factory=list)
    coco_annotations: list[dict[str, Any]] = field(default_factory=list)
    valid: bool = True
    invalid_reason: str | None = None


@dataclass(frozen=True, slots=True)
class AuditReport:
    """Result of auditing extracted ML.3 samples against playable source media."""

    total_samples: int
    audited_count: int
    valid_count: int
    invalid_count: int
    max_timestamp_error_us: int
    frame_tolerance_us: int
    split_overlaps: int
    invalid_samples: list[dict[str, Any]]
    passed: bool


def _stable_revision_id(source_sha256: str, split: str, count: int) -> str:
    payload = f"ml3-v1:{source_sha256}:{split}:{count}".encode()
    return f"rev-{hashlib.sha256(payload).hexdigest()[:16]}"


def extract_samples_from_recording(
    recording: Recording,
    media_path: Path,
    *,
    num_samples: int = 16,
    clip_window_us: int = 2_000_000,
    split: str = "dev",
    recording_group: str = "grp_archive",
    crop_transform: str | None = None,
    synthetic: bool | None = None,
    revision_id: str | None = None,
    trajectory_labels: list[str] | None = None,
) -> list[ExtractedSample]:
    """Extract evenly spaced diverse samples from a finalized B.3 Recording."""
    if not media_path.is_file():
        raise FileNotFoundError(f"Recording media not found: {media_path}")
    probe = probe_segment(media_path)
    sha256 = recording.sha256 or compute_sha256(media_path)
    dur_us = max(1, recording.duration_us or probe.duration_us)
    is_synth = (
        synthetic
        if synthetic is not None
        else (recording.clock_quality == "synthetic_replay")
    )
    rev = revision_id or _stable_revision_id(sha256, split, num_samples)
    traj = list(trajectory_labels or [EventType.OBJECT_APPEARED.value, EventType.OBJECT_ENTERED_ZONE.value])

    samples: list[ExtractedSample] = []
    step_us = dur_us / max(1, num_samples)
    for i in range(num_samples):
        target_us = min(dur_us - 1, round(i * step_us))
        match = decode_frame_at_offset(media_path, target_us, origin_pts_us=recording.origin_pts_us)
        actual_us = max(0, min(dur_us, match.actual_offset_us))
        raw_pts_us = recording.origin_pts_us + actual_us
        cap_res = recording_offset_to_capture_at(recording, actual_us)
        half_win = clip_window_us // 2
        clip_start = max(0, actual_us - half_win)
        clip_end = min(dur_us, max(clip_start + 1, actual_us + half_win))

        samples.append(
            ExtractedSample(
                sample_id=f"{recording.id}:{i:04d}:{actual_us}",
                revision_id=rev,
                source_id=recording.source_id,
                recording_id=recording.id,
                source_sha256=sha256,
                source_pts_us=raw_pts_us,
                recording_offset_us=actual_us,
                origin_pts_us=recording.origin_pts_us,
                playback_ref=f"/api/v1/recordings/{recording.id}/frame?offset_us={actual_us}",
                capture_at_utc=cap_res.capture_at.isoformat(),
                clock_quality=cap_res.clock_quality,
                clock_basis=cap_res.clock_basis,
                synthetic=is_synth,
                width=match.width,
                height=match.height,
                crop_transform=crop_transform,
                clip_start_us=clip_start,
                clip_end_us=clip_end,
                split=split,
                recording_group=recording_group,
                media_path=media_path.as_posix(),
                trajectory_labels=traj,
                coco_annotations=[],
            )
        )
    return samples


def extract_samples_from_fixture(
    fixture: dict[str, Any],
    *,
    num_samples: int = 20,
    clip_window_us: int = 2_000_000,
    revision_id: str | None = None,
) -> list[ExtractedSample]:
    """Extract timestamped samples from an A.3 manifest fixture entry."""
    media_path = Path(fixture["local_path"])
    if not media_path.is_file():
        raise FileNotFoundError(f"Fixture media missing: {media_path}")
    sha256 = compute_sha256(media_path)
    expected_sha = fixture.get("sha256")
    if expected_sha and sha256 != expected_sha:
        raise ValueError(f"SHA-256 mismatch for {fixture['id']}: {sha256} != {expected_sha}")

    probe = probe_segment(media_path)
    origin_str = fixture.get("source_time_origin_utc")
    if origin_str:
        t0 = ensure_utc(datetime.fromisoformat(origin_str.replace("Z", "+00:00")))
        cq = "declared_file_origin"
    else:
        t0 = datetime(2026, 12, 18, 0, 0, 0, tzinfo=UTC)
        cq = "receiver_estimate"

    is_synth = fixture.get("footage_kind", "") in _SYNTHETIC_FOOTAGE_KINDS
    if is_synth and not origin_str:
        cq = "synthetic_replay"

    rec = Recording(
        id=str(uuid4()),
        source_id=fixture["id"],
        epoch_id=fixture.get("recording_group", "grp_fixture"),
        storage_key=media_path.as_posix(),
        capture_start=t0,
        capture_end=t0 + timedelta(microseconds=probe.duration_us),
        origin_pts_us=probe.origin_pts_us,
        duration_us=probe.duration_us,
        clock_quality=cq,
        codec=probe.codec,
        width=probe.width,
        height=probe.height,
        fps=probe.fps,
        byte_size=probe.byte_size,
        sha256=sha256,
        status="ready",
    )
    return extract_samples_from_recording(
        rec,
        media_path,
        num_samples=num_samples,
        clip_window_us=clip_window_us,
        split=fixture.get("split", "dev"),
        recording_group=fixture.get("recording_group", "grp_fixture"),
        crop_transform=fixture.get("transform"),
        synthetic=is_synth,
        revision_id=revision_id,
        trajectory_labels=[
            EventType.OBJECT_APPEARED.value,
            EventType.OBJECT_ENTERED_ZONE.value,
            EventType.OBJECT_CROSSED_LINE.value,
        ],
    )


def audit_extracted_samples(
    samples: list[ExtractedSample],
    *,
    sample_size: int = 50,
    seed: int = 42,
    frame_tolerance_us: int = 42_000,
) -> AuditReport:
    """Audit up to `sample_size` random samples + all invalid records against source media."""
    rng = random.Random(seed)
    group_splits: dict[str, set[str]] = {}
    for s in samples:
        group_splits.setdefault(s.recording_group, set()).add(s.split)
    split_overlaps = sum(1 for sp in group_splits.values() if len(sp) > 1)

    chosen = samples if len(samples) <= sample_size else rng.sample(samples, sample_size)
    # Always include any pre-flagged invalid samples in the review
    chosen_ids = {s.sample_id for s in chosen}
    for s in samples:
        if not s.valid and s.sample_id not in chosen_ids:
            chosen.append(s)

    max_err = 0
    invalid_records: list[dict[str, Any]] = []
    valid_count = 0

    for s in chosen:
        reason = s.invalid_reason
        err_us = 0
        if not s.valid:
            reason = reason or "marked_invalid"
        elif s.width <= 0 or s.height <= 0:
            reason = f"invalid_dimensions:{s.width}x{s.height}"
        elif s.clip_end_us <= s.clip_start_us:
            reason = f"invalid_clip_bounds:[{s.clip_start_us},{s.clip_end_us})"
        elif not s.revision_id or not s.source_sha256:
            reason = "missing_lineage_or_revision"
        elif s.clock_basis != clock_basis_label(s.clock_quality):
            reason = "clock_basis_mismatch"
        elif s.source_pts_us != s.origin_pts_us + s.recording_offset_us:
            reason = "pts_origin_offset_mismatch"
        else:
            p = Path(s.media_path)
            if not p.is_file():
                reason = f"missing_media:{s.media_path}"
            else:
                match = decode_frame_at_offset(p, s.recording_offset_us, origin_pts_us=s.origin_pts_us)
                err_us = abs(match.offset_error_us)
                max_err = max(max_err, err_us)
                if err_us > frame_tolerance_us:
                    reason = f"timestamp_error_exceeded:{err_us}>{frame_tolerance_us}"

        if reason:
            invalid_records.append(
                {
                    "sample_id": s.sample_id,
                    "split": s.split,
                    "source_id": s.source_id,
                    "reason": reason,
                    "error_us": err_us,
                }
            )
        else:
            valid_count += 1

    return AuditReport(
        total_samples=len(samples),
        audited_count=len(chosen),
        valid_count=valid_count,
        invalid_count=len(invalid_records),
        max_timestamp_error_us=max_err,
        frame_tolerance_us=frame_tolerance_us,
        split_overlaps=split_overlaps,
        invalid_samples=invalid_records,
        passed=(len(invalid_records) == 0 and split_overlaps == 0 and len(chosen) > 0),
    )


def export_manifest_json(samples: list[ExtractedSample], audit: AuditReport, out_path: Path) -> None:
    """Write immutable ML.3 sample manifest + audit summary to JSON."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "milestone": "ML.3",
        "created_at": datetime.now(UTC).isoformat(),
        "audit": asdict(audit),
        "samples": [asdict(s) for s in samples],
    }
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
