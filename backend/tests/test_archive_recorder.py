"""Unit, migration, and API tests for B.3 independent archive segment recorder."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import av
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.database import Base, CoverageInterval, Recording, VideoSource
from backend.app.main import app
from backend.app.media.archive import (
    SegmentProbeError,
    UnsupportedCodecError,
    compute_sha256,
    probe_segment,
    publish_segment_atomically,
    reconcile_archive,
)
from backend.app.media.contracts import ClockQuality
from backend.app.media.recorder import (
    _STATIC_DOCKER_SH,
    build_recorder_docker_command,
    build_recorder_ffmpeg_args,
)


def _make_sample_mp4(dest: Path, *, codec: str = "libx264", frames: int = 12, fps: int = 24) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(dest), "w") as container:
        stream = container.add_stream(codec, rate=fps)
        stream.width = 64
        stream.height = 48
        stream.pix_fmt = "yuv420p"
        for i in range(frames):
            img = np.full((48, 64, 3), (i * 15) % 255, dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(img, format="rgb24")
            frame.pts = i
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    return dest


def test_recorder_command_construction_and_docker_mount(tmp_path: Path) -> None:
    staging = tmp_path / "staging with spaces"
    staging.mkdir()
    url = "rtsp://ff_read:secret_pw@127.0.0.1:8554/warehouse-test"

    ff_args = build_recorder_ffmpeg_args(url, str(staging / "%06d.mp4"), segment_seconds=30)
    assert "-rtsp_transport" in ff_args and "tcp" in ff_args
    assert "-c:v" in ff_args and "copy" in ff_args
    assert "-segment_time" in ff_args and "30" in ff_args

    dcmd = build_recorder_docker_command(staging, url, segment_seconds=30, container_name="ff-rec-test")
    assert dcmd[0:3] == ["docker", "run", "--rm"]
    assert f"{staging.resolve()}:/staging:rw" in dcmd
    assert _STATIC_DOCKER_SH in dcmd
    assert "secret_pw" not in _STATIC_DOCKER_SH
    assert "rtsp://ff_read:secret_pw@host.docker.internal:8554/warehouse-test" in dcmd


def test_probe_segment_valid_corrupt_and_unsupported_codec(tmp_path: Path) -> None:
    valid_mp4 = _make_sample_mp4(tmp_path / "valid.mp4", codec="libx264", frames=12, fps=24)
    info = probe_segment(valid_mp4)
    assert info.codec == "h264"
    assert (info.width, info.height) == (64, 48)
    assert info.frame_count == 12
    assert info.duration_us >= 400_000

    # Unsupported codec policy check
    with pytest.raises(UnsupportedCodecError):
        probe_segment(valid_mp4, allowed_codecs=frozenset({"hevc"}))

    # Corrupt/empty file rejected
    bad = tmp_path / "corrupt.mp4"
    bad.write_bytes(b"not-an-mp4")
    with pytest.raises(SegmentProbeError):
        probe_segment(bad)


def test_atomic_publish_idempotency_and_crash_reconciliation(tmp_path: Path) -> None:
    db_file = tmp_path / "archive.db"
    rec_dir = tmp_path / "recordings"
    stg_dir = rec_dir / ".staging"
    q_dir = rec_dir / ".quarantine"

    async def _run() -> None:
        eng = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)

        src_id = str(uuid4())
        ep_id = str(uuid4())
        rec_id = str(uuid4())
        t0 = datetime(2026, 12, 18, 1, 0, 0, tzinfo=UTC)

        async with maker() as db:
            db.add(VideoSource(id=src_id, name="Cam 1", source_type="rtsp", uri="rtsp://127.0.0.1:8554/warehouse-test"))
            await db.commit()

            staged = _make_sample_mp4(stg_dir / src_id / ep_id / "000000.mp4")
            expected_sha = compute_sha256(staged)

            row1 = await publish_segment_atomically(
                db,
                staging_path=staged,
                recordings_dir=rec_dir,
                source_id=src_id,
                epoch_id=ep_id,
                segment_index=0,
                capture_start=t0,
                clock_quality=ClockQuality.SYNTHETIC_REPLAY,
                recording_id=rec_id,
            )
            assert row1.status == "ready"
            assert row1.sha256 == expected_sha
            assert not staged.exists()
            assert (rec_dir / row1.storage_key).is_file()

            # Repeated finalization with same recording_id is idempotent (no duplicate)
            staged_dup = _make_sample_mp4(stg_dir / src_id / ep_id / "000000_dup.mp4")
            row2 = await publish_segment_atomically(
                db,
                staging_path=staged_dup,
                recordings_dir=rec_dir,
                source_id=src_id,
                epoch_id=ep_id,
                segment_index=0,
                capture_start=t0,
                clock_quality=ClockQuality.SYNTHETIC_REPLAY,
                recording_id=rec_id,
            )
            assert row2.id == row1.id
            all_recs = (await db.execute(select(Recording))).scalars().all()
            assert len(all_recs) == 1

            # Simulate crash artifacts:
            # 1) writing row left in DB
            db.add(
                Recording(
                    id=str(uuid4()),
                    source_id=src_id,
                    epoch_id=ep_id,
                    storage_key=f"{src_id}/{ep_id}/000001_crashed.mp4",
                    capture_start=t0 + timedelta(seconds=10),
                    status="writing",
                )
            )
            # 2) orphan staging file
            orphan = stg_dir / src_id / ep_id / "000001.mp4"
            orphan.write_bytes(b"partial-moovless-data")
            # 3) missing finalized file
            (rec_dir / row1.storage_key).unlink()
            await db.commit()

            summary = await reconcile_archive(
                db,
                recordings_dir=rec_dir,
                staging_dir=stg_dir,
                quarantine_dir=q_dir,
                grace_seconds=0,
            )
            assert summary == {"missing_marked": 1, "writing_failed": 1, "staging_quarantined": 1}
            assert not orphan.exists()
            assert len(list(q_dir.iterdir())) == 1

            covs = (await db.execute(select(CoverageInterval))).scalars().all()
            assert all(c.status == "gap" for c in covs)

        await eng.dispose()

    asyncio.run(_run())


def test_alembic_bigint_migration_beyond_32bit(tmp_path: Path) -> None:
    db_file = tmp_path / "mig_test.db"
    env = dict(os.environ)
    env["FRAMEFLUX_DATABASE_URL"] = f"sqlite+aiosqlite:///{db_file}"

    # Create baseline schema at d182a20f91c4 first via ORM or alembic upgrade
    res_up1 = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "d182a20f91c4"],
        env=env,
        capture_output=True,
        text=True,
    )
    if res_up1.returncode != 0:
        # Base tables may not exist in empty SQLite before e405ea7bfb14; initialize Base then stamp d182a20f91c4
        eng = create_engine(f"sqlite:///{db_file}")
        Base.metadata.create_all(eng)
        eng.dispose()
        subprocess.run([sys.executable, "-m", "alembic", "stamp", "d182a20f91c4"], env=env, check=True)

    res_head = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res_head.returncode == 0, res_head.stderr

    # Insert > 2,147,483,647 microsecond values (5_000_000_000 us = 83.3 min)
    eng = create_engine(f"sqlite:///{db_file}")
    big_us = 5_000_000_000
    with eng.begin() as conn:
        src_id = str(uuid4())
        sess_id = str(uuid4())
        ev_id = str(uuid4())
        rec_id = str(uuid4())
        conn.execute(
            text("INSERT INTO video_sources (id, owner_id, name, source_type, status, config_revision, config_json, created_at, updated_at) VALUES (:id, 'op', 'cam', 'rtsp', 'idle', 1, '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"),
            {"id": src_id},
        )
        conn.execute(
            text("INSERT INTO stream_sessions (id, source_id, config_revision, model_id, model_version, time_base, status, started_at) VALUES (:id, :sid, 1, 'm', 'v', 'file_pts', 'stopped', CURRENT_TIMESTAMP)"),
            {"id": sess_id, "sid": src_id},
        )
        conn.execute(
            text("INSERT INTO temporal_events (id, stream_id, session_id, source_name, event_type, object_class, first_observed_us, last_observed_us, confirmation_us, committed_at, hit_count, confidence_mean, confidence_max, rule_revision, model_id, model_version, coverage_status, gap_flag, clock_quality, reason, idempotency_key) VALUES (:id, :sid, :sess, 'cam', 'object_appeared', 'forklift', :u1, :u2, :u3, CURRENT_TIMESTAMP, 1, 0.9, 0.9, 1, 'm', 'v', 'covered', 0, 'unknown', '', :ikey)"),
            {"id": ev_id, "sid": src_id, "sess": sess_id, "u1": big_us, "u2": big_us + 1000, "u3": big_us + 1000, "ikey": f"k-{ev_id}"},
        )
        conn.execute(
            text("INSERT INTO recordings (id, source_id, epoch_id, storage_key, capture_start, capture_end, origin_pts_us, duration_us, clock_quality, codec, width, height, fps, byte_size, status, created_at) VALUES (:id, :sid, :ep, :sk, '2026-12-18 00:00:00+00:00', '2026-12-18 01:23:20+00:00', :u1, :u1, 'receiver_estimate', 'h264', 640, 360, 24.0, 123456, 'ready', CURRENT_TIMESTAMP)"),
            {"id": rec_id, "sid": src_id, "ep": str(uuid4()), "sk": f"{src_id}/ep/000000.mp4", "u1": big_us},
        )
        got_ev = conn.execute(text("SELECT confirmation_us FROM temporal_events WHERE id = :id"), {"id": ev_id}).scalar_one()
        got_rec = conn.execute(text("SELECT duration_us FROM recordings WHERE id = :id"), {"id": rec_id}).scalar_one()
        assert got_ev == big_us + 1000
        assert got_rec == big_us
    eng.dispose()

    # Verify downgrade and re-upgrade succeed cleanly
    assert subprocess.run([sys.executable, "-m", "alembic", "downgrade", "d182a20f91c4"], env=env).returncode == 0
    assert subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env).returncode == 0


def test_recording_api_validation_and_sanitized_listing() -> None:
    with TestClient(app) as client:
        # Non-RTSP source rejected with 422
        demo_id = client.get("/api/v1/sources").json()[0]["id"]
        assert client.post(f"/api/v1/sources/{demo_id}/recording/start").status_code == 422

        created = client.post(
            "/api/v1/sources",
            json={
                "name": "Archive Cam",
                "source_type": "rtsp",
                "uri": "rtsp://ff_read:ff_local_read_dev@127.0.0.1:8554/warehouse-test",
                "config": {"secret_ref": "dev_mediamtx_reader", "synthetic_replay": True},
            },
        )
        assert created.status_code == 201
        src_id = created.json()["id"]

        listing = client.get(f"/api/v1/sources/{src_id}/recordings")
        assert listing.status_code == 200
        assert listing.json() == {"source_id": src_id, "recordings": [], "coverage_intervals": []}

        # Idempotent stop when idle
        stopped = client.post(f"/api/v1/sources/{src_id}/recording/stop")
        assert stopped.status_code == 200
        assert stopped.json()["state"] == "stopped"

        assert client.delete(f"/api/v1/sources/{src_id}").status_code == 204
