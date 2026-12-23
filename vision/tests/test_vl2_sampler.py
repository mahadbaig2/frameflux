"""Tests for VL.2 reusable ordered clip frame sampler."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import av
import numpy as np

from backend.app.database.models import Recording
from backend.app.media.archive import probe_segment
from backend.app.media.timestamps import decode_frame_at_offset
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
    # Unresolved PTS preserved explicitly without fabrication or fake frame URL
    unresolved = [f for f in res.frames if f.unresolved_timestamp]
    assert len(unresolved) == 1
    assert unresolved[0].source_pts_us is None
    assert unresolved[0].recording_offset_us is None
    assert unresolved[0].capture_at_utc is None
    assert unresolved[0].playback_ref is None


def test_vl2_bounded_frame_materialization_and_memory_budget() -> None:
    tb = Fraction(1, 1000)
    materialize_calls = 0

    class _CountingFrame:
        def __init__(self, pts: int, idx: int) -> None:
            self.pts = pts
            self.time_base = tb
            self.rotation = 0
            self._idx = idx

        def to_ndarray(self, format: str = "rgb24") -> np.ndarray:
            nonlocal materialize_calls
            assert format == "rgb24"
            materialize_calls += 1
            arr = np.zeros((240, 320, 3), dtype=np.uint8)
            arr[:, :, 0] = self._idx % 255
            return arr

    # 200 frames over 10 seconds (50 ms each); small output budget: max_frames=4, max_pixels=80_000
    items = [_CountingFrame(i * 50, i) for i in range(200)]
    rec = _make_rec(duration_us=10_000_000, cq="receiver_estimate")
    req = ClipSampleRequest(
        recording_id=rec.id,
        start_offset_us=0,
        end_offset_us=10_000_000,
        max_frames=4,
        max_pixels=80_000,
        sampling_policy="keyframe_endpoints",
        event_offsets_us=(2_500_000,),
    )
    res = sample_clip_frames(
        rec,
        Path("long_fake.mp4"),
        req,
        container_factory=lambda *a, **kw: _FakeContainer(items, tb),
    )
    assert materialize_calls <= 4, f"Expected <=4 materialized frames, got {materialize_calls}"
    assert len(res.frames) == 4
    assert res.total_pixels <= 80_000
    assert res.truncated_by_budget is True
    indices = [f.frame_index for f in res.frames]
    assert indices[0] == 0 and indices[-1] == 199
    assert any(f.recording_offset_us == 2_500_000 for f in res.frames)


def test_vl2_nonzero_origin_pts_and_playback_ref_roundtrip(tmp_path: Path) -> None:
    mp4_path = tmp_path / "nonzero_origin.mp4"
    origin_ticks = 450_000  # 5.0 seconds at 90kHz -> origin_pts_us = 5_000_000
    step_ticks = 9_000      # 0.1 seconds per frame
    with av.open(str(mp4_path), mode="w") as container:
        stream = container.add_stream("libx264", rate=10)
        stream.width = 64
        stream.height = 64
        stream.pix_fmt = "yuv420p"
        stream.time_base = Fraction(1, 90000)
        for i in range(10):
            arr = np.full((64, 64, 3), fill_value=20 + i * 20, dtype=np.uint8)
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
        source_id="src-nonzero",
        epoch_id="ep-nonzero",
        storage_key=mp4_path.as_posix(),
        capture_start=t0,
        capture_end=t0 + timedelta(microseconds=probe.duration_us),
        origin_pts_us=probe.origin_pts_us,
        duration_us=probe.duration_us,
        clock_quality="declared_file_origin",
        status="ready",
    )
    req = ClipSampleRequest(
        recording_id=rec.id,
        start_offset_us=0,
        end_offset_us=probe.duration_us,
        max_frames=4,
        max_pixels=1_000_000,
    )
    res = sample_clip_frames(rec, mp4_path, req)
    assert len(res.frames) == 4
    for f in res.frames:
        assert f.source_pts_us is not None and f.recording_offset_us is not None
        assert f.source_pts_us == rec.origin_pts_us + f.recording_offset_us
        assert f.source_pts_us != f.recording_offset_us
        assert f.playback_ref == f"/api/v1/recordings/{rec.id}/frame?offset_us={f.recording_offset_us}"
        parsed_offset = int(parse_qs(urlparse(f.playback_ref).query)["offset_us"][0])
        match = decode_frame_at_offset(mp4_path, parsed_offset, origin_pts_us=rec.origin_pts_us)
        assert match.actual_offset_us == f.recording_offset_us
        assert abs(int(match.rgb[32, 32, 0]) - int(f.rgb[32, 32, 0])) <= 4
