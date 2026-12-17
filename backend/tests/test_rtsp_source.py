"""Unit and API tests for B.2 RTSP FrameSource, admission policy, backoff, and redaction."""
from __future__ import annotations

import asyncio
import socket
from fractions import Fraction
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import av
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.media.contracts import (
    ClockQuality,
    FramePacket,
    FrameSource,
    SourceAdmissionError,
    SourceCancelledError,
    SourceInvalidFrameError,
    SourceTransientError,
)
from backend.app.streams.rtsp import (
    RtspAdmissionPolicy,
    RtspFrameSource,
    RtspSourceConfig,
    RtspSourceRunner,
    SourceConflictError,
    compute_backoff_delay,
    redact_rtsp_url,
    resolve_secret_ref,
    sanitize_error,
    validate_rtsp_target,
)
from backend.app.streams.worker import session_manager
from vision.contracts import SourceLifecycleState, TimeBase


class _FakeFrame:
    def __init__(
        self,
        pts: int | None,
        rgb: np.ndarray,
        time_base: Fraction = Fraction(1, 90000),
        rotation: int = 0,
    ) -> None:
        self.pts = pts
        self._rgb = rgb
        self.time_base = time_base
        self.rotation = rotation

    def to_ndarray(self, format: str = "rgb24") -> np.ndarray:
        assert format == "rgb24"
        return self._rgb


class _FakeContainer:
    def __init__(self, frames: list[Any], *, codec: str = "h264", fps: float = 24.0) -> None:
        self._frames = list(frames)
        self.streams = SimpleNamespace(
            video=[
                SimpleNamespace(
                    time_base=Fraction(1, 90000),
                    average_rate=Fraction(fps),
                    metadata={},
                    codec_context=SimpleNamespace(name=codec),
                )
            ]
        )
        self.closed = False

    def decode(self, _stream):
        for item in self._frames:
            if isinstance(item, BaseException):
                raise item
            yield item

    def close(self) -> None:
        self.closed = True


def _rgb_frame(w: int = 8, h: int = 4, val: int = 10) -> np.ndarray:
    arr = np.full((h, w, 3), val, dtype=np.uint8)
    arr[0, 0] = [255, 0, 0]
    return arr


def test_pts_nonzero_origin_and_vfr_conversion() -> None:
    tb = Fraction(1, 90000)
    # Nonzero initial PTS (450000 = 5.0s), then VFR (+3000 = 33.333ms, +6000 = 66.667ms)
    frames = [
        _FakeFrame(450000, _rgb_frame(val=1), time_base=tb),
        _FakeFrame(453000, _rgb_frame(val=2), time_base=tb),
        _FakeFrame(459000, _rgb_frame(val=3), time_base=tb),
    ]
    src = RtspFrameSource(
        uuid4(),
        "rtsp://127.0.0.1:8554/warehouse-test",
        synthetic_replay=True,
        container_factory=lambda *a, **kw: _FakeContainer(frames),
    )
    src.open()
    p1 = src.read()
    p2 = src.read()
    p3 = src.read()
    assert p1 is not None and p2 is not None and p3 is not None
    assert p1.origin_pts_us == 5_000_000
    assert p1.source_pts_us == 0
    assert p2.source_pts_us == 33_333
    assert p3.source_pts_us == 100_000
    assert p1.seq == 1 and p2.seq == 2 and p3.seq == 3
    assert p1.epoch_id == p2.epoch_id == p3.epoch_id
    assert p1.clock_quality == ClockQuality.SYNTHETIC_REPLAY
    assert p1.pts_missing is False
    src.close()


def test_missing_pts_and_discontinuity_new_epoch() -> None:
    tb = Fraction(1, 90000)
    ticks = iter([10.0, 10.05, 10.10, 10.15])
    frames = [
        _FakeFrame(90000, _rgb_frame(val=1), time_base=tb),
        _FakeFrame(None, _rgb_frame(val=2), time_base=tb),
        _FakeFrame(180000, _rgb_frame(val=3), time_base=tb),
        _FakeFrame(9000, _rgb_frame(val=4), time_base=tb),  # Backward PTS -> discontinuity!
    ]
    src = RtspFrameSource(
        uuid4(),
        "rtsp://127.0.0.1:8554/warehouse-test",
        container_factory=lambda *a, **kw: _FakeContainer(frames),
        clock=lambda: next(ticks, 10.2),
    )
    src.open()
    p1 = src.read()
    p2 = src.read()
    p3 = src.read()
    p4 = src.read()
    assert p1 is not None and p2 is not None and p3 is not None and p4 is not None

    assert p2.pts_missing is True
    assert p2.time_base == TimeBase.ARRIVAL
    assert p2.source_pts_us > p1.source_pts_us

    assert p3.epoch_id == p1.epoch_id
    assert p4.epoch_id != p1.epoch_id
    assert p4.seq == 1
    assert p4.source_pts_us == 0
    src.close()


def test_rotation_rgb_and_invalid_corrupt_frames() -> None:
    rgb = np.zeros((2, 4, 3), dtype=np.uint8)
    rgb[0, 0] = [255, 0, 0]
    frames = [
        _FakeFrame(0, rgb, rotation=90),
        _FakeFrame(3000, np.zeros((2, 4), dtype=np.uint8)),  # Invalid 2D shape
        av.error.InvalidDataError(1, "corrupt"),
    ]
    src = RtspFrameSource(
        uuid4(),
        "rtsp://127.0.0.1:8554/warehouse-test",
        container_factory=lambda *a, **kw: _FakeContainer(frames),
    )
    src.open()
    p1 = src.read()
    assert p1 is not None
    assert (p1.width, p1.height) == (2, 4)
    assert p1.rotation == 90
    np.testing.assert_array_equal(p1.frame_rgb, np.rot90(rgb, -1))

    with pytest.raises(SourceInvalidFrameError):
        src.read()
    with pytest.raises(SourceInvalidFrameError):
        src.read()
    src.close()


def test_read_timeout_raises_transient_error() -> None:
    src = RtspFrameSource(
        uuid4(),
        "rtsp://127.0.0.1:8554/warehouse-test",
        container_factory=lambda *a, **kw: _FakeContainer([TimeoutError("read timed out")]),
    )
    src.open()
    with pytest.raises(SourceTransientError):
        src.read()
    src.close()


def test_admission_policy_and_credential_redaction(monkeypatch) -> None:
    pol = RtspAdmissionPolicy(
        allowed_ports=(554, 8554),
        loopback_ports=(8554,),
        allow_loopback_fixture=True,
        allowed_cidrs=("10.20.0.0/16",),
    )
    # Allowed loopback fixture on 8554
    host, port, ips = validate_rtsp_target("rtsp://127.0.0.1:8554/warehouse-test", pol)
    assert (host, port, ips) == ("127.0.0.1", 8554, ("127.0.0.1",))

    # Disallowed loopback port
    with pytest.raises(SourceAdmissionError):
        validate_rtsp_target("rtsp://127.0.0.1:554/warehouse-test", pol)

    # Disallowed scheme
    with pytest.raises(SourceAdmissionError):
        validate_rtsp_target("http://127.0.0.1:8554/warehouse-test", pol)

    # Metadata host forbidden
    with pytest.raises(SourceAdmissionError):
        validate_rtsp_target("rtsp://169.254.169.254:554/latest", pol)

    # Allowed camera subnet via fake resolver
    def fake_res(h, p):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.20.1.55", p))]
    _, _, cam_ips = validate_rtsp_target("rtsp://cam1.local:554/stream1", pol, resolver=fake_res)
    assert cam_ips == ("10.20.1.55",)

    # Unapproved subnet rejected
    def bad_res(h, p):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", p))]
    with pytest.raises(SourceAdmissionError):
        validate_rtsp_target("rtsp://evil.example:554/stream1", pol, resolver=bad_res)

    # Secret ref & redaction
    monkeypatch.setenv("MY_CAM_SECRET", "cam_user:top_secret_pass")
    assert resolve_secret_ref("env:MY_CAM_SECRET") == ("cam_user", "top_secret_pass")
    assert redact_rtsp_url("rtsp://cam_user:top_secret_pass@10.20.1.55:554/s1") == "rtsp://***:***@10.20.1.55:554/s1"
    cleaned = sanitize_error("Failed rtsp://cam_user:top_secret_pass@10.20.1.55:554/s1", "top_secret_pass")
    assert "top_secret_pass" not in cleaned


def test_backoff_cap_reset_slow_consumer_and_cancellation() -> None:
    # Deterministic backoff sequence capped at 30s
    delays = [compute_backoff_delay(i, rng=lambda lo, hi: hi) for i in range(8)]
    assert delays == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0, 30.0]

    async def _run() -> None:
        now = [0.0]
        sleeps: list[float] = []
        states: list[SourceLifecycleState] = []
        attempt_num = [0]

        class _FlakySource(FrameSource):
            def __init__(self) -> None:
                self.idx = 0
                self.closed = False

            def open(self) -> None:
                attempt_num[0] += 1
                if attempt_num[0] in (1, 2):
                    raise SourceTransientError("rtsp://ff_read:secret_pw@127.0.0.1:8554/warehouse-test 404")

            def read(self) -> FramePacket | None:
                if self.closed:
                    raise SourceCancelledError("closed")
                self.idx += 1
                if attempt_num[0] == 3 and self.idx <= 3:
                    now[0] += 6.0  # > stable_reset_s (10s) after 2 frames
                    return FramePacket(
                        source_id=src_id,
                        epoch_id=uuid4(),
                        seq=self.idx,
                        source_pts_us=self.idx * 40_000,
                        capture_at=__import__("datetime").datetime.now(__import__("datetime").UTC),
                        clock_quality=ClockQuality.RECEIVER_ESTIMATE,
                        frame_rgb=_rgb_frame(),
                        width=8,
                        height=4,
                        rotation=0,
                        received_monotonic=now[0],
                    )
                raise SourceTransientError("transient drop")

            def close(self) -> None:
                self.closed = True

        src_id = uuid4()

        async def _fake_sleep(d: float) -> None:
            sleeps.append(d)
            if len(sleeps) >= 3:
                await asyncio.sleep(0.05)
            await asyncio.sleep(0)

        runner = RtspSourceRunner(
            source_id=src_id,
            config=RtspSourceConfig(url="rtsp://127.0.0.1:8554/warehouse-test"),
            reader_factory=_FlakySource,
            clock=lambda: now[0],
            sleep_fn=_fake_sleep,
            rng=lambda lo, hi: hi,
            stable_reset_s=10.0,
            offline_after_failures=2,
            on_state_change=lambda st, _err: states.append(st),
        )
        await runner.start()
        with pytest.raises(SourceConflictError):
            await runner.start()  # Duplicate start rejected

        for _ in range(50):
            if runner.decoded_frames >= 3 and len(sleeps) >= 3:
                break
            await asyncio.sleep(0.01)

        assert runner.decoded_frames >= 3
        # Slow consumer never consumed: 3 packets into 1-slot buffer -> 2 dropped
        assert runner.dropped_frames == 2
        assert runner.status_dict()["queue_depth"] == 1
        assert SourceLifecycleState.OFFLINE in states
        assert SourceLifecycleState.RUNNING in states
        assert "secret_pw" not in (runner.last_error or "")
        # Backoff reset after stable reception: 3rd sleep is back to 1.0s!
        assert sleeps[0] == 1.0 and sleeps[1] == 2.0 and sleeps[2] == 1.0

        await runner.stop()
        assert runner.state == SourceLifecycleState.STOPPED
        # Idempotent stop
        await runner.stop()

    asyncio.run(_run())


def test_manager_duplicate_start_and_api_probe_redaction() -> None:
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/sources",
            json={
                "name": "Warehouse RTSP",
                "source_type": "rtsp",
                "uri": "rtsp://ff_read:ff_local_read_dev@127.0.0.1:8554/warehouse-test",
                "config": {"secret_ref": "dev_mediamtx_reader", "synthetic_replay": True},
            },
        )
        assert created.status_code == 201, created.text
        src = created.json()
        assert "ff_local_read_dev" not in str(src)
        assert "***:***" in (src["uri"] or "")

        # Rejected port 5432
        bad = client.post(
            "/api/v1/sources",
            json={
                "name": "Bad RTSP",
                "source_type": "rtsp",
                "uri": "rtsp://127.0.0.1:5432/postgres",
            },
        )
        assert bad.status_code == 422

        # Connection test when MediaMTX is not running returns ok=False with sanitized error
        probe = client.post(f"/api/v1/sources/{src['id']}/connection-test")
        assert probe.status_code == 200
        pdata = probe.json()
        assert pdata["ok"] is False
        assert "ff_local_read_dev" not in (pdata["error"] or "")

        assert client.delete(f"/api/v1/sources/{src['id']}").status_code == 204


def test_session_submit_packet_resets_epoch_state() -> None:
    with TestClient(app) as client:
        source_id = client.get("/api/v1/sources").json()[0]["id"]
        sid = client.post(f"/api/v1/sources/{source_id}/sessions", json={}).json()["session_id"]

        async def _submit() -> None:
            e1, e2 = uuid4(), uuid4()
            rgb = np.zeros((32, 32, 3), dtype=np.uint8)
            p1 = FramePacket(
                source_id=uuid4(),
                epoch_id=e1,
                seq=1,
                source_pts_us=100_000,
                capture_at=__import__("datetime").datetime.now(__import__("datetime").UTC),
                clock_quality=ClockQuality.RECEIVER_ESTIMATE,
                frame_rgb=rgb,
                width=32,
                height=32,
                rotation=0,
                received_monotonic=1.0,
            )
            r1 = await session_manager.submit_packet(sid, p1)
            assert r1["accepted"] is True
            assert r1["epoch_id"] == str(e1)

            # New epoch resets last_source_us so source_pts_us=0 is accepted!
            p2 = FramePacket(
                source_id=uuid4(),
                epoch_id=e2,
                seq=1,
                source_pts_us=0,
                capture_at=__import__("datetime").datetime.now(__import__("datetime").UTC),
                clock_quality=ClockQuality.RECEIVER_ESTIMATE,
                frame_rgb=rgb,
                width=32,
                height=32,
                rotation=0,
                received_monotonic=2.0,
            )
            r2 = await session_manager.submit_packet(sid, p2)
            assert r2["accepted"] is True
            assert r2["epoch_id"] == str(e2)

        asyncio.run(_submit())
        assert client.delete(f"/api/v1/sessions/{sid}").status_code == 200
