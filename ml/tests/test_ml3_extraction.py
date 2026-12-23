"""Tests for ML.3 timestamped extraction, lineage, immutable revisions, and 50-sample audit."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import av
import numpy as np
import pytest

from backend.app.database.models import Recording
from backend.app.media.archive import compute_sha256, probe_segment
from backend.app.media.timestamps import decode_frame_at_offset
from ml.datasets.preprocessing import (
    audit_extracted_samples,
    extract_samples_from_fixture,
    extract_samples_from_recording,
)
from ml.datasets.preprocessing.extract import export_manifest_json


def _approved_fixtures_provisioned(manifest: dict) -> bool:
    for f in manifest["fixtures"]:
        p = Path(f["local_path"])
        if not p.is_file():
            return False
        if f.get("sha256") and compute_sha256(p) != f["sha256"]:
            return False
    return True


def _write_test_mp4(path: Path, *, num_frames: int = 12, origin_ticks: int = 0) -> None:
    step_ticks = 9_000  # 0.1s at 90kHz
    with av.open(str(path), mode="w") as container:
        stream = container.add_stream("libx264", rate=10)
        stream.width = 64
        stream.height = 64
        stream.pix_fmt = "yuv420p"
        stream.time_base = Fraction(1, 90000)
        for i in range(num_frames):
            arr = np.full((64, 64, 3), fill_value=(15 + i * 7) % 255, dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            frame.pts = origin_ticks + i * step_ticks
            frame.time_base = Fraction(1, 90000)
            for pkt in stream.encode(frame):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)


def _recording_for_mp4(mp4_path: Path, *, source_id: str, cq: str = "synthetic_replay") -> Recording:
    probe = probe_segment(mp4_path)
    t0 = datetime(2026, 12, 18, 0, 0, 0, tzinfo=UTC)
    return Recording(
        id=str(uuid4()),
        source_id=source_id,
        epoch_id=f"ep-{source_id}",
        storage_key=mp4_path.as_posix(),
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
        sha256=compute_sha256(mp4_path),
        status="ready",
    )


def test_ml3_50_sample_extraction_and_audit_across_approved_fixtures() -> None:
    manifest = json.loads(Path("tests/fixtures/warehouse/manifest.json").read_text(encoding="utf-8"))
    if not _approved_fixtures_provisioned(manifest):
        pytest.skip("Separately provisioned approved A.3 fixtures with pinned manifest digests not present")
    samples = []
    # Extract >= 50 diverse samples across all available approved fixtures on disk
    for f in manifest["fixtures"]:
        samples.extend(extract_samples_from_fixture(f, num_samples=15))

    assert len(samples) >= 50, f"Expected >=50 samples, got {len(samples)}"
    # Verify synthetic fixtures are explicitly marked synthetic=True
    synth = [s for s in samples if s.source_id == "synthetic-timestamp-marker"]
    assert synth and all(s.synthetic is True for s in synth)
    # Verify crop transform lineage preserved for aisle-close crop
    crops = [s for s in samples if s.source_id == "taltech-aisle-close-crop"]
    assert crops and all(s.crop_transform and "crop[" in s.crop_transform for s in crops)

    audit = audit_extracted_samples(samples, sample_size=50, seed=42)
    assert audit.audited_count == 50
    assert audit.invalid_count == 0
    assert audit.split_overlaps == 0
    assert audit.max_timestamp_error_us <= 42_000
    assert audit.passed is True


def test_ml3_50_sample_audit_on_generated_mechanics_clip(tmp_path: Path) -> None:
    mp4_path = tmp_path / "mechanics_50.mp4"
    _write_test_mp4(mp4_path, num_frames=55, origin_ticks=0)
    rec = _recording_for_mp4(mp4_path, source_id="generated-mechanics-50")
    samples = extract_samples_from_recording(rec, mp4_path, num_samples=50, synthetic=True)
    assert len(samples) == 50
    audit = audit_extracted_samples(samples, sample_size=50, seed=42)
    assert audit.audited_count == 50
    assert audit.invalid_count == 0
    assert audit.max_timestamp_error_us <= 100_000
    assert audit.passed is True
    out_json = tmp_path / "ml3_manifest.json"
    export_manifest_json(samples, audit, out_json)
    assert out_json.is_file()


def test_ml3_audit_flags_invalid_records(tmp_path: Path) -> None:
    mp4_path = tmp_path / "invalid_check.mp4"
    _write_test_mp4(mp4_path, num_frames=8, origin_ticks=0)
    rec = _recording_for_mp4(mp4_path, source_id="generated-invalid-check")
    samples = extract_samples_from_recording(rec, mp4_path, num_samples=5, synthetic=True)
    bad = type(samples[0])(
        **{
            **{k: getattr(samples[0], k) for k in samples[0].__dataclass_fields__},
            "sample_id": "bad-001",
            "width": 0,
        }
    )
    audit = audit_extracted_samples([*samples, bad], sample_size=10)
    assert audit.passed is False
    assert audit.invalid_count == 1
    assert audit.invalid_samples[0]["sample_id"] == "bad-001"


def test_ml3_nonzero_origin_pts_distinct_offset_and_playback_ref(tmp_path: Path) -> None:
    mp4_path = tmp_path / "nonzero_ml3.mp4"
    origin_ticks = 450_000  # 5.0s at 90kHz -> origin_pts_us = 5_000_000
    step_ticks = 9_000
    with av.open(str(mp4_path), mode="w") as container:
        stream = container.add_stream("libx264", rate=10)
        stream.width = 64
        stream.height = 64
        stream.pix_fmt = "yuv420p"
        stream.time_base = Fraction(1, 90000)
        for i in range(12):
            arr = np.full((64, 64, 3), fill_value=15 + i * 15, dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            frame.pts = origin_ticks + i * step_ticks
            frame.time_base = Fraction(1, 90000)
            for pkt in stream.encode(frame):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)

    probe = probe_segment(mp4_path)
    assert probe.origin_pts_us > 0
    t0 = datetime(2026, 12, 18, 0, 0, 0, tzinfo=UTC)
    rec = Recording(
        id=str(uuid4()),
        source_id="src-ml3-nonzero",
        epoch_id="ep-ml3-nonzero",
        storage_key=mp4_path.as_posix(),
        capture_start=t0,
        capture_end=t0 + timedelta(microseconds=probe.duration_us),
        origin_pts_us=probe.origin_pts_us,
        duration_us=probe.duration_us,
        clock_quality="declared_file_origin",
        codec=probe.codec,
        width=probe.width,
        height=probe.height,
        fps=probe.fps,
        byte_size=probe.byte_size,
        sha256=compute_sha256(mp4_path),
        status="ready",
    )
    samples = extract_samples_from_recording(rec, mp4_path, num_samples=6)
    assert len(samples) == 6
    for s in samples:
        assert s.origin_pts_us == rec.origin_pts_us
        assert s.source_pts_us == s.origin_pts_us + s.recording_offset_us
        assert s.source_pts_us != s.recording_offset_us
        assert s.playback_ref == f"/api/v1/recordings/{rec.id}/frame?offset_us={s.recording_offset_us}"
        parsed_offset = int(parse_qs(urlparse(s.playback_ref).query)["offset_us"][0])
        match = decode_frame_at_offset(mp4_path, parsed_offset, origin_pts_us=s.origin_pts_us)
        assert match.actual_offset_us == s.recording_offset_us

    audit = audit_extracted_samples(samples, sample_size=6)
    assert audit.passed is True
    assert audit.max_timestamp_error_us == 0
