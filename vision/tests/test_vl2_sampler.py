"""Tests for VL.2 reusable ordered clip frame sampler."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import numpy as np

from backend.app.database.models import Recording
from vision.sampling import ClipSampleRequest, sample_clip_frames


class _FakeFrame:
    def __init__(self, pts: int | None, rgb: np.ndarray, time_base: Fraction, rotation: int = 0) -> None:
        self.pts = pts
        self._rgb = rgb
        self.time_base = time_base
        self.rotation = rotation

    def to_ndarray(self, format: str = "rgb24") -> np.ndarray:
        assert format == "rgb24"
        return self._rgb


class _FakeContainer:
    def __init__(self, items: list[Any], time_base: Fraction = Fraction(1, 90000)) -> None:
        self._items = items
        self.streams = SimpleNamespace(video=[SimpleNamespace(time_base=time_base, metadata={})])

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def decode(self, _stream):
        return iter(self._items)


def _make_rec(duration_us: int = 10_000_000, cq: str = "synthetic_replay") -> Recording:
    t0 = datetime(2026, 12, 18, 0, 0, 0, tzinfo=UTC)
    return Recording(
        id=str(uuid4()),
        source_id="src-1",
        epoch_id="ep-1",
        storage_key="src-1/ep-1/000000.mp4",
        capture_start=t0,
        capture_end=t0 + timedelta(microseconds=duration_us),
        origin_pts_us=0,
        duration_us=duration_us,
        clock_quality=cq,
        status="ready",
    )


def test_vl2_real_marker_clip_ordering_and_pixel_budget() -> None:
    fixture = Path(".models/warehouse/timestamp_marker.mp4")
    rec = _make_rec(duration_us=10_000_000)
    req = ClipSampleRequest(
        recording_id=rec.id,
        start_offset_us=1_000_000,
        end_offset_us=6_000_000,
        max_frames=6,
        max_pixels=500_000,
        sampling_policy="keyframe_endpoints",
        event_offsets_us=(3_500_000,),
    )
    res = sample_clip_frames(rec, fixture, req)
    assert 1 <= len(res.frames) <= 6
    assert res.total_pixels <= 500_000
    pts_list = [f.source_pts_us for f in res.frames]
    assert all(p is not None and 1_000_000 <= p < 6_000_000 for p in pts_list)
    assert pts_list == sorted(pts_list)
    assert all(f.recording_id == rec.id and "/frame?offset_us=" in f.playback_ref for f in res.frames)
    assert all(f.clock_quality == "synthetic_replay" and f.clock_basis == "synthetic_replay_utc" for f in res.frames)


def test_vl2_vfr_rotation_missing_frames_unresolved_pts_and_discontinuity() -> None:
    tb = Fraction(1, 1000)
    rgb = np.zeros((40, 80, 3), dtype=np.uint8)
    items = [
        _FakeFrame(0, rgb, tb, rotation=90),
        None,  # missing frame
        _FakeFrame(120, rgb, tb, rotation=90),  # VFR
        _FakeFrame(None, rgb, tb, rotation=90),  # unresolved PTS
        _FakeFrame(50, rgb, tb, rotation=90),  # backward PTS discontinuity!
    ]
    rec = _make_rec(duration_us=5_000_000, cq="receiver_estimate")
    req = ClipSampleRequest(
        recording_id=rec.id,
        start_offset_us=0,
        end_offset_us=2_000_000,
        max_frames=8,
        max_pixels=2_000_000,
    )
    res = sample_clip_frames(rec, Path("fake.mp4"), req, container_factory=lambda *a, **kw: _FakeContainer(items, tb))
    assert res.missing_frame_count == 1
    assert len(res.discontinuities) == 1
    assert res.discontinuities[0].reason == "backward_pts"
    assert len(res.frames) == 4
    # Rotation 90 swapped 80x40 -> 40x80
    assert all((f.width, f.height) == (40, 80) and f.rotation_applied_deg == 90 for f in res.frames)
    # Unresolved PTS preserved explicitly without fabrication
    unresolved = [f for f in res.frames if f.unresolved_timestamp]
    assert len(unresolved) == 1
    assert unresolved[0].source_pts_us is None
    assert unresolved[0].capture_at_utc is None
