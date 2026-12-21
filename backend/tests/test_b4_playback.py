"""Unit and API tests for B.4 PTS/UTC mapping, coverage union, and range playback."""
from __future__ import annotations

import asyncio
import shutil
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.database import Base, CoverageInterval, Recording, VideoSource
from backend.app.main import app
from backend.app.media.coverage import query_source_coverage, union_interval_seconds
from backend.app.media.timestamps import (
    TimestampMappingError,
    capture_at_to_recording_offset,
    decode_frame_at_offset,
    offset_us_to_pts,
    pts_to_offset_us,
    recording_offset_to_capture_at,
)


def test_rational_pts_and_64bit_capture_roundtrip() -> None:
    tb = Fraction(1, 90000)
    origin_pts_us = 5_000_000  # 5.0s nonzero origin
    # PTS = 453750 -> 5.041667s -> offset = 41667 us
    off = pts_to_offset_us(453750, tb, origin_pts_us=origin_pts_us)
    assert off == 41_667
    assert offset_us_to_pts(off, tb, origin_pts_us=origin_pts_us) == 453750

    with pytest.raises(TimestampMappingError):
        pts_to_offset_us(None, tb)
    with pytest.raises(TimestampMappingError):
        pts_to_offset_us(90000, tb, origin_pts_us=5_000_000)  # negative offset

    # > 32-bit microsecond recording (83.3 minutes = 5_000_000_000 us)
    t0 = datetime(2026, 12, 18, 0, 0, 0, tzinfo=UTC)
    big_dur = 5_000_000_000
    rec = Recording(
        id=str(uuid4()),
        source_id=str(uuid4()),
        epoch_id=str(uuid4()),
        storage_key="s/e/000000.mp4",
        capture_start=t0,
        capture_end=t0 + timedelta(microseconds=big_dur),
        origin_pts_us=origin_pts_us,
        duration_us=big_dur,
        clock_quality="synthetic_replay",
        status="ready",
    )

    target_cap = t0 + timedelta(microseconds=3_500_000_123)
    mapped = capture_at_to_recording_offset(rec, target_cap)
    assert mapped.offset_us == 3_500_000_123
    assert mapped.clock_quality == "synthetic_replay"
    assert mapped.clock_basis == "synthetic_replay_utc"
    assert mapped.estimated is True

    back = recording_offset_to_capture_at(rec, mapped.offset_us)
    assert back.capture_at == target_cap

    # Half-open boundary: capture_start allowed, capture_end rejected
    assert capture_at_to_recording_offset(rec, t0).offset_us == 0
    with pytest.raises(TimestampMappingError):
        capture_at_to_recording_offset(rec, rec.capture_end)


def test_coverage_union_distinct_kinds_and_gaps(tmp_path: Path) -> None:
    t0 = datetime(2026, 12, 18, 1, 0, 0, tzinfo=UTC)
    # Union of overlapping intervals [0,10) and [5,15) -> 15.0s, not 20.0s
    assert union_interval_seconds([(t0, t0 + timedelta(seconds=10)), (t0 + timedelta(seconds=5), t0 + timedelta(seconds=15))]) == 15.0

    db_file = tmp_path / "cov.db"

    async def _run() -> None:
        eng = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)

        src_id = str(uuid4())
        ep1 = str(uuid4())
        r_ready = str(uuid4())
        r_missing = str(uuid4())

        async with maker() as db:
            db.add(VideoSource(id=src_id, name="Cam", source_type="rtsp", uri="rtsp://127.0.0.1:8554/warehouse-test"))
            db.add(Recording(id=r_ready, source_id=src_id, epoch_id=ep1, storage_key="s/e/0.mp4", capture_start=t0, capture_end=t0 + timedelta(seconds=10), duration_us=10_000_000, status="ready"))
            db.add(Recording(id=r_missing, source_id=src_id, epoch_id=ep1, storage_key="s/e/1.mp4", capture_start=t0 + timedelta(seconds=20), capture_end=t0 + timedelta(seconds=30), duration_us=10_000_000, status="missing"))

            # Recorded: [0,10) ready, [5,12) overlap ready, [12,20) gap, [20,30) missing recording
            db.add(CoverageInterval(id=str(uuid4()), source_id=src_id, epoch_id=ep1, kind="recorded", start_at=t0, end_at=t0 + timedelta(seconds=10), status="available", recording_id=r_ready, canonical_key="k1"))
            db.add(CoverageInterval(id=str(uuid4()), source_id=src_id, epoch_id=ep1, kind="recorded", start_at=t0 + timedelta(seconds=5), end_at=t0 + timedelta(seconds=12), status="available", recording_id=r_ready, canonical_key="k2"))
            db.add(CoverageInterval(id=str(uuid4()), source_id=src_id, epoch_id=ep1, kind="recorded", start_at=t0 + timedelta(seconds=12), end_at=t0 + timedelta(seconds=20), status="gap", reason="outage", canonical_key="k3"))
            db.add(CoverageInterval(id=str(uuid4()), source_id=src_id, epoch_id=ep1, kind="recorded", start_at=t0 + timedelta(seconds=20), end_at=t0 + timedelta(seconds=30), status="available", recording_id=r_missing, canonical_key="k4"))
            # Indexed: [0, 5) only
            db.add(CoverageInterval(id=str(uuid4()), source_id=src_id, epoch_id=ep1, kind="indexed", start_at=t0, end_at=t0 + timedelta(seconds=5), status="available", recording_id=r_ready, canonical_key="k5"))
            await db.commit()

            cov = await query_source_coverage(db, src_id, t0, t0 + timedelta(seconds=30))
            assert cov["requested_seconds"] == 30.0
            assert cov["recorded_seconds"] == 12.0  # [0, 12) union, missing & gap excluded!
            assert cov["indexed_seconds"] == 5.0
            assert cov["partial"] is True
            assert cov["coverage_state"] == "partial"
            assert len(cov["gaps"]) == 2

        await eng.dispose()

    asyncio.run(_run())


def test_range_playback_errors_and_marker_frame_seek(tmp_path: Path, monkeypatch) -> None:
    from scripts.generate_timestamp_marker import ensure_timestamp_marker

    fixture = ensure_timestamp_marker(Path(".models/warehouse/timestamp_marker.mp4"))
    assert fixture.is_file()

    # Verify direct PyAV frame seek tolerance (<= 1 frame = 41,667 us at 24fps)
    m_1s = decode_frame_at_offset(fixture, 1_000_000)
    assert abs(m_1s.offset_error_us) <= 42_000
    m_7s = decode_frame_at_offset(fixture, 7_000_000)
    assert abs(m_7s.offset_error_us) <= 42_000

    # Prepare private recordings dir and test API routes
    rec_dir = tmp_path / "recordings"
    src_id = str(uuid4())
    ep_id = str(uuid4())
    rec_ready_id = str(uuid4())
    rec_writing_id = str(uuid4())
    rec_expired_id = str(uuid4())

    rel_key = f"{src_id}/{ep_id}/000000.mp4"
    dest = rec_dir / rel_key
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(fixture, dest)
    from backend.app.media import playback as playback_mod
    monkeypatch.setattr(playback_mod, "settings", SimpleNamespace(recordings_dir=rec_dir))

    t0 = datetime(2026, 12, 18, 2, 0, 0, tzinfo=UTC)

    with TestClient(app) as client:
        async def _seed() -> None:
            from backend.app.database import AsyncSessionLocal
            async with AsyncSessionLocal() as db:
                db.add(VideoSource(id=src_id, name="Marker Cam", source_type="rtsp", uri="rtsp://127.0.0.1:8554/warehouse-test"))
                db.add(Recording(id=rec_ready_id, source_id=src_id, epoch_id=ep_id, storage_key=rel_key, capture_start=t0, capture_end=t0 + timedelta(seconds=10), duration_us=10_000_000, clock_quality="synthetic_replay", width=640, height=360, fps=24.0, byte_size=dest.stat().st_size, status="ready"))
                db.add(Recording(id=rec_writing_id, source_id=src_id, epoch_id=ep_id, storage_key=f"{src_id}/{ep_id}/w.mp4", capture_start=t0 + timedelta(seconds=10), capture_end=t0 + timedelta(seconds=20), duration_us=10_000_000, status="writing"))
                db.add(Recording(id=rec_expired_id, source_id=src_id, epoch_id=ep_id, storage_key=f"{src_id}/{ep_id}/expired.mp4", capture_start=t0 + timedelta(seconds=20), capture_end=t0 + timedelta(seconds=30), duration_us=10_000_000, expires_at=datetime.now(UTC) - timedelta(seconds=60), status="ready"))
                db.add(CoverageInterval(id=str(uuid4()), source_id=src_id, epoch_id=ep_id, kind="recorded", start_at=t0, end_at=t0 + timedelta(seconds=10), status="available", recording_id=rec_ready_id, canonical_key=f"rec:{rec_ready_id}"))
                await db.commit()

        asyncio.run(_seed())

        # Resolve capture_at -> offset_us
        target_ts = (t0 + timedelta(seconds=5)).isoformat().replace("+00:00", "Z")
        res = client.get(f"/api/v1/sources/{src_id}/playback/resolve", params={"capture_at": target_ts})
        assert res.status_code == 200, res.text
        rdata = res.json()
        assert rdata["recording_id"] == rec_ready_id
        assert rdata["offset_us"] == 5_000_000
        assert rdata["clock_quality"] == "synthetic_replay"
        assert rdata["clock_basis"] == "synthetic_replay_utc"

        # Range 206 + provenance headers
        part = client.get(f"/api/v1/recordings/{rec_ready_id}/playback", headers={"Range": "bytes=0-31"})
        assert part.status_code == 206
        assert part.content == dest.read_bytes()[:32]
        assert part.headers["X-FrameFlux-Recording-Id"] == rec_ready_id
        assert part.headers["X-FrameFlux-Clock-Basis"] == "synthetic_replay_utc"

        # Invalid ranges -> 416
        assert client.get(f"/api/v1/recordings/{rec_ready_id}/playback", headers={"Range": "bytes=99999999-"}).status_code == 416
        assert client.get(f"/api/v1/recordings/{rec_ready_id}/playback", headers={"Range": "bytes=50-10"}).status_code == 416
        assert client.get(f"/api/v1/recordings/{rec_ready_id}/playback", headers={"Range": "bytes=invalid"}).status_code == 416

        # Non-ready -> 409, expired -> 410, missing -> 404
        assert client.get(f"/api/v1/recordings/{rec_writing_id}/playback").status_code == 409
        assert client.get(f"/api/v1/recordings/{rec_expired_id}/playback").status_code == 410
        assert client.get(f"/api/v1/recordings/{uuid4()}/playback").status_code == 404

        # Exact frame seek endpoint
        frame_resp = client.get(f"/api/v1/recordings/{rec_ready_id}/frame", params={"offset_us": 5_000_000})
        assert frame_resp.status_code == 200
        assert frame_resp.headers["content-type"] == "image/jpeg"
        assert abs(int(frame_resp.headers["X-FrameFlux-Offset-Error-Us"])) <= 42_000

        assert client.delete(f"/api/v1/sources/{src_id}").status_code == 204
