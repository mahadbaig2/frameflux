"""Tests for D.4 traceable visual observations, padded crops, and failure handling."""
from __future__ import annotations

import hashlib
import shutil
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, inspect, select

from backend.app.database import AsyncSessionLocal, Recording, TemporalEvent, VideoSource, VisualObservation
from backend.app.main import app
from backend.app.media.archive import probe_segment
from backend.app.media.observations import (
    ObservationCandidate,
    UncorrelatedEventError,
    build_candidate_from_event,
    compute_padded_crop_bounds,
    persist_recording_observations,
    select_track_observations,
)
from backend.app.media.timestamps import TimestampMappingError


def test_alembic_d4_visual_observations_migration(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "d4_mig.sqlite"
    url = f"sqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("FRAMEFLUX_DATABASE_URL", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")

    eng = create_engine(url)
    insp = inspect(eng)
    assert "visual_observations" in set(insp.get_table_names())
    cols = {c["name"] for c in insp.get_columns("visual_observations")}
    assert {
        "id",
        "observation_key",
        "recording_id",
        "source_id",
        "epoch_id",
        "offset_us",
        "capture_at",
        "clock_quality",
        "crop_key",
        "crop_sha256",
        "crop_x1_px",
        "crop_y1_px",
        "crop_x2_px",
        "crop_y2_px",
        "model_id",
        "model_version",
        "pipeline_version",
    }.issubset(cols)
    eng.dispose()


def test_selection_policy_avoids_persisting_transient_frames() -> None:
    cands = [
        ObservationCandidate(offset_us=0, kind="crop", track_id="1", object_class="forklift", bbox_xyxy=(0.2, 0.2, 0.4, 0.5)),
        ObservationCandidate(offset_us=200_000, kind="crop", track_id="1", object_class="forklift", bbox_xyxy=(0.21, 0.2, 0.41, 0.5)),
        ObservationCandidate(offset_us=1_000_000, kind="crop", track_id="1", object_class="forklift", bbox_xyxy=(0.21, 0.2, 0.41, 0.5), zone_transition=True),
        ObservationCandidate(offset_us=2_000_000, kind="crop", track_id="1", object_class="pallet_truck", bbox_xyxy=(0.21, 0.2, 0.41, 0.5)),
        ObservationCandidate(offset_us=7_000_000, kind="crop", track_id="1", object_class="pallet_truck", bbox_xyxy=(0.21, 0.2, 0.41, 0.5)),
    ]
    sel = select_track_observations(cands, periodic_interval_us=5_000_000)
    assert [s.selection_reason for s in sel] == [
        "first_confirmed",
        "zone_transition",
        "appearance_change",
        "periodic_fallback",
    ]
    assert [s.candidate.offset_us for s in sel] == [0, 1_000_000, 2_000_000, 7_000_000]


def test_marker_offset_and_warehouse_crop_roundtrip_and_duplicate_replay(tmp_path, monkeypatch) -> None:
    from backend.app.api import recordings as rec_api
    from backend.app.media import playback as playback_mod
    from scripts.generate_timestamp_marker import ensure_timestamp_marker

    marker_src = ensure_timestamp_marker(Path(".models/warehouse/timestamp_marker.mp4"))
    wh_src = Path(".models/warehouse/real-camera-026-0000.mp4")
    if not wh_src.exists():
        from fractions import Fraction

        import av
        import numpy as np

        wh_src = tmp_path / "synthetic_1080p.mp4"
        with av.open(str(wh_src), "w") as out:
            st = out.add_stream("libx264", rate=1, options={"preset": "ultrafast", "crf": "28"})
            st.codec_context.width = 1920
            st.codec_context.height = 1080
            st.pix_fmt = "yuv420p"
            blank = np.full((1080, 1920, 3), 96, dtype=np.uint8)
            for idx in range(42):
                vf = av.VideoFrame.from_ndarray(blank, format="rgb24")
                vf.pts = idx
                vf.time_base = Fraction(1, 1)
                for pkt in st.encode(vf):
                    out.mux(pkt)
            for pkt in st.encode():
                out.mux(pkt)
    assert marker_src.exists() and wh_src.exists()

    rec_dir = tmp_path / "recordings"
    ev_dir = tmp_path / "evidence"
    source_id = str(uuid4())
    epoch_id = str(uuid4())

    seg_dir = rec_dir / source_id / epoch_id
    seg_dir.mkdir(parents=True, exist_ok=True)
    marker_dst = seg_dir / "000000.mp4"
    wh_dst = seg_dir / "000001.mp4"
    shutil.copy2(marker_src, marker_dst)
    shutil.copy2(wh_src, wh_dst)

    m_info = probe_segment(marker_dst)
    w_info = probe_segment(wh_dst)
    t0 = datetime(2026, 12, 21, 0, 0, 0, tzinfo=UTC)

    monkeypatch.setattr(playback_mod, "settings", type("S", (), {"recordings_dir": rec_dir})())
    monkeypatch.setattr(rec_api, "settings", type("S", (), {"evidence_dir": ev_dir, "api_prefix": "/api/v1"})())

    with TestClient(app) as client:
        m_rec_id = str(uuid4())
        w_rec_id = str(uuid4())

        async def _seed() -> tuple[Recording, Recording]:
            async with AsyncSessionLocal() as db:
                db.add(VideoSource(id=source_id, name="WH Cam 026", source_type="rtsp"))
                await db.flush()
                m_rec = Recording(
                    id=m_rec_id,
                    source_id=source_id,
                    epoch_id=epoch_id,
                    storage_key=f"{source_id}/{epoch_id}/000000.mp4",
                    capture_start=t0,
                    capture_end=t0 + timedelta(microseconds=m_info.duration_us),
                    origin_pts_us=m_info.origin_pts_us,
                    duration_us=m_info.duration_us,
                    clock_quality="synthetic_replay",
                    status="ready",
                )
                w_rec = Recording(
                    id=w_rec_id,
                    source_id=source_id,
                    epoch_id=epoch_id,
                    storage_key=f"{source_id}/{epoch_id}/000001.mp4",
                    capture_start=t0 + timedelta(seconds=100),
                    capture_end=t0 + timedelta(seconds=100, microseconds=w_info.duration_us),
                    origin_pts_us=w_info.origin_pts_us,
                    duration_us=w_info.duration_us,
                    clock_quality="declared_file_origin",
                    status="ready",
                )
                db.add_all([m_rec, w_rec])
                await db.commit()
                await db.refresh(m_rec)
                await db.refresh(w_rec)
                return m_rec, w_rec

        m_rec, w_rec = client.portal.call(_seed)

        # 1. Timestamp marker at 4.5s (blue 4-6s marker)
        async def _run_marker() -> tuple[int, int]:
            async with AsyncSessionLocal() as db:
                res1 = await persist_recording_observations(
                    db,
                    m_rec,
                    [
                        ObservationCandidate(
                            offset_us=4_500_000,
                            kind="crop",
                            track_id="1",
                            object_class="forklift",
                            confidence=0.92,
                            bbox_xyxy=(0.25, 0.25, 0.75, 0.75),
                            model_id="mobilenet-ssd",
                            model_version="caffe-test",
                        )
                    ],
                    recordings_dir=rec_dir,
                    evidence_dir=ev_dir,
                )
                # Duplicate replay must skip without inserting
                res2 = await persist_recording_observations(
                    db,
                    m_rec,
                    [
                        ObservationCandidate(
                            offset_us=4_500_000,
                            kind="crop",
                            track_id="1",
                            object_class="forklift",
                            confidence=0.92,
                            bbox_xyxy=(0.25, 0.25, 0.75, 0.75),
                            model_id="mobilenet-ssd",
                            model_version="caffe-test",
                        )
                    ],
                    recordings_dir=rec_dir,
                    evidence_dir=ev_dir,
                )
                return len(res1.inserted), res2.skipped_duplicates

        ins_cnt, dup_cnt = client.portal.call(_run_marker)
        assert ins_cnt == 1
        assert dup_cnt == 1

        obs_list = client.get(f"/api/v1/recordings/{m_rec_id}/observations").json()
        assert len(obs_list) == 1
        obs_m = obs_list[0]
        assert obs_m["offset_us"] == 4_500_000
        assert obs_m["frame_width"] == 640 and obs_m["frame_height"] == 360
        crop_resp = client.get(obs_m["crop_url"])
        assert crop_resp.status_code == 200
        assert crop_resp.headers["cache-control"] == "private, no-store"
        assert hashlib.sha256(crop_resp.content).hexdigest() == obs_m["crop_sha256"]
        img_m = Image.open(BytesIO(crop_resp.content))
        r_px, _, b_px = img_m.getpixel((img_m.width // 2, img_m.height // 2))
        assert b_px > 180 and r_px < 80

        # 2. Approved warehouse footage (frame 1218 -> 40.6s) crop geometry verification
        gt_box = (0.48, 0.10, 0.57, 0.45)
        expected_bounds = compute_padded_crop_bounds(gt_box, 1920, 1080, padding_ratio=0.10)

        async def _run_wh() -> int:
            async with AsyncSessionLocal() as db:
                res = await persist_recording_observations(
                    db,
                    w_rec,
                    [
                        ObservationCandidate(
                            offset_us=40_600_000,
                            kind="crop",
                            track_id="5",
                            object_class="forklift",
                            confidence=0.88,
                            bbox_xyxy=gt_box,
                            model_id="warehouse-loco",
                            model_version="loco-test",
                        )
                    ],
                    recordings_dir=rec_dir,
                    evidence_dir=ev_dir,
                )
                return len(res.inserted)

        assert client.portal.call(_run_wh) == 1
        wh_obs = client.get(f"/api/v1/recordings/{w_rec_id}/observations").json()[0]
        assert wh_obs["frame_width"] == 1920 and wh_obs["frame_height"] == 1080
        assert tuple(wh_obs["crop_bounds_px"]) == expected_bounds
        wh_crop_resp = client.get(wh_obs["crop_url"])
        assert wh_crop_resp.status_code == 200
        wh_img = Image.open(BytesIO(wh_crop_resp.content))
        assert wh_img.size == (expected_bounds[2] - expected_bounds[0], expected_bounds[3] - expected_bounds[1])


def test_failures_invalid_tiny_partial_write_and_uncorrelated_live(tmp_path, monkeypatch) -> None:
    from scripts.generate_timestamp_marker import ensure_timestamp_marker

    marker_src = ensure_timestamp_marker(Path(".models/warehouse/timestamp_marker.mp4"))
    rec_dir = tmp_path / "recordings"
    ev_dir = tmp_path / "evidence"
    source_id = str(uuid4())
    epoch_id = str(uuid4())
    seg_dir = rec_dir / source_id / epoch_id
    seg_dir.mkdir(parents=True, exist_ok=True)
    seg_path = seg_dir / "000000.mp4"
    shutil.copy2(marker_src, seg_path)
    info = probe_segment(seg_path)
    t0 = datetime(2026, 12, 21, 0, 0, 0, tzinfo=UTC)

    with TestClient(app) as client:
        rec_ready_id = str(uuid4())
        rec_failed_id = str(uuid4())
        rec_unknown_clk_id = str(uuid4())

        async def _seed() -> tuple[Recording, Recording, Recording]:
            async with AsyncSessionLocal() as db:
                db.add(VideoSource(id=source_id, name="Fail Cam", source_type="rtsp"))
                await db.flush()
                r_ready = Recording(
                    id=rec_ready_id,
                    source_id=source_id,
                    epoch_id=epoch_id,
                    storage_key=f"{source_id}/{epoch_id}/000000.mp4",
                    capture_start=t0,
                    capture_end=t0 + timedelta(microseconds=info.duration_us),
                    duration_us=info.duration_us,
                    clock_quality="synthetic_replay",
                    status="ready",
                )
                r_failed = Recording(
                    id=rec_failed_id,
                    source_id=source_id,
                    epoch_id=epoch_id,
                    storage_key=f"{source_id}/{epoch_id}/missing.mp4",
                    capture_start=t0,
                    capture_end=t0 + timedelta(seconds=4),
                    duration_us=4_000_000,
                    clock_quality="synthetic_replay",
                    status="failed",
                )
                r_unknown = Recording(
                    id=rec_unknown_clk_id,
                    source_id=source_id,
                    epoch_id=epoch_id,
                    storage_key=f"{source_id}/{epoch_id}/000001.mp4",
                    capture_start=t0,
                    capture_end=t0 + timedelta(microseconds=info.duration_us),
                    duration_us=info.duration_us,
                    clock_quality="unknown",
                    status="ready",
                )
                db.add_all([r_ready, r_failed, r_unknown])
                await db.commit()
                return r_ready, r_failed, r_unknown

        r_ready, r_failed, r_unknown = client.portal.call(_seed)

        # Unavailable recording -> 409; unsupported clock -> TimestampMappingError
        async def _bad_recs() -> None:
            async with AsyncSessionLocal() as db:
                with pytest.raises(HTTPException) as exc_info:
                    await persist_recording_observations(
                        db, r_failed, [ObservationCandidate(offset_us=0, kind="scene")], recordings_dir=rec_dir, evidence_dir=ev_dir
                    )
                assert exc_info.value.status_code == 409

                with pytest.raises(TimestampMappingError):
                    await persist_recording_observations(
                        db, r_unknown, [ObservationCandidate(offset_us=0, kind="scene")], recordings_dir=rec_dir, evidence_dir=ev_dir
                    )

        client.portal.call(_bad_recs)

        # Invalid & tiny boxes rejected without writing crops
        async def _bad_boxes() -> dict[str, int]:
            async with AsyncSessionLocal() as db:
                res = await persist_recording_observations(
                    db,
                    r_ready,
                    [
                        ObservationCandidate(offset_us=1_000_000, kind="crop", track_id="1", bbox_xyxy=(1.1, 0.1, 1.2, 0.2)),
                        ObservationCandidate(offset_us=2_000_000, kind="crop", track_id="2", bbox_xyxy=(0.5, 0.5, 0.502, 0.502)),
                    ],
                    recordings_dir=rec_dir,
                    evidence_dir=ev_dir,
                    apply_selection=False,
                )
                assert len(res.inserted) == 0
                return res.dropped_reasons

        dropped = client.portal.call(_bad_boxes)
        assert dropped == {"invalid_box": 1, "tiny_crop": 1}
        assert list(ev_dir.rglob("*.jpg")) == []

        # Partial write failure: DB commit raises -> rolls back AND unlinks written crop JPEG (zero orphans)
        async def _partial_fail() -> None:
            async with AsyncSessionLocal() as db:
                async def _boom() -> None:
                    raise RuntimeError("simulated DB commit failure")

                monkeypatch.setattr(db, "commit", _boom)
                with pytest.raises(RuntimeError, match="simulated DB commit failure"):
                    await persist_recording_observations(
                        db,
                        r_ready,
                        [
                            ObservationCandidate(
                                offset_us=1_000_000,
                                kind="crop",
                                track_id="3",
                                bbox_xyxy=(0.2, 0.2, 0.6, 0.6),
                            )
                        ],
                        recordings_dir=rec_dir,
                        evidence_dir=ev_dir,
                    )

        client.portal.call(_partial_fail)
        assert list(ev_dir.rglob("*.jpg")) == []

        async def _count_obs() -> int:
            async with AsyncSessionLocal() as db:
                rows = (
                    await db.execute(select(VisualObservation).where(VisualObservation.recording_id == rec_ready_id))
                ).scalars().all()
                return len(rows)

        assert client.portal.call(_count_obs) == 0

        # Unresolved live event cannot be linked to an observation
        uncorrelated = TemporalEvent(
            id=str(uuid4()),
            stream_id=source_id,
            session_id=str(uuid4()),
            epoch_id=str(uuid4()),
            event_type="object_appeared",
            object_class="forklift",
            confirmation_us=500_000,
            recording_id=None,
            capture_at=None,
            clock_quality="receiver_estimate",
            idempotency_key=f"live-{uuid4()}",
        )
        with pytest.raises(UncorrelatedEventError):
            build_candidate_from_event(uncorrelated, r_ready)


def test_d3_second_segment_event_between_frames_and_mismatched_recording(tmp_path, monkeypatch) -> None:
    import av

    from backend.app.api import recordings as rec_api
    from backend.app.database import StreamSession
    from backend.app.media import playback as playback_mod
    from backend.app.streams.worker import ManagedSession, SessionManager
    from scripts.generate_timestamp_marker import ensure_timestamp_marker
    from vision.contracts import EventType, TemporalEventContract

    marker_src = ensure_timestamp_marker(Path(".models/warehouse/timestamp_marker.mp4"))
    rec_dir = tmp_path / "recordings"
    ev_dir = tmp_path / "evidence"
    source_id = str(uuid4())
    session_id = str(uuid4())
    epoch_id = str(uuid4())

    seg_dir = rec_dir / source_id / epoch_id
    seg_dir.mkdir(parents=True, exist_ok=True)
    seg0_path = seg_dir / "000000.mp4"
    seg1_path = seg_dir / "000001.mp4"

    with av.open(str(marker_src)) as src:
        in_stream = src.streams.video[0]
        tb = in_stream.time_base
        out0 = av.open(str(seg0_path), "w")
        st0 = out0.add_stream_from_template(in_stream)
        out1 = av.open(str(seg1_path), "w")
        st1 = out1.add_stream_from_template(in_stream)
        for pkt in src.demux(video=0):
            if pkt.dts is None or pkt.pts is None:
                continue
            pts_s = float(pkt.pts * tb)
            if pts_s < 6.0 - 1e-6:
                pkt.stream = st0
                out0.mux(pkt)
            else:
                pkt.stream = st1
                out1.mux(pkt)
        out0.close()
        out1.close()

    info0 = probe_segment(seg0_path)
    info1 = probe_segment(seg1_path)
    t0 = datetime(2026, 12, 21, 0, 0, 0, tzinfo=UTC)
    seg0_end = t0 + timedelta(microseconds=info0.duration_us)
    seg1_end = seg0_end + timedelta(microseconds=info1.duration_us)

    monkeypatch.setattr(playback_mod, "settings", type("S", (), {"recordings_dir": rec_dir})())
    monkeypatch.setattr(rec_api, "settings", type("S", (), {"evidence_dir": ev_dir, "api_prefix": "/api/v1"})())

    with TestClient(app) as client:
        seg0_id = str(uuid4())
        seg1_id = str(uuid4())

        async def _seed() -> tuple[Recording, Recording]:
            async with AsyncSessionLocal() as db:
                db.add(VideoSource(id=source_id, name="Seg2 Cam", source_type="rtsp"))
                await db.flush()
                db.add(StreamSession(id=session_id, source_id=source_id, status="running"))
                seg0 = Recording(
                    id=seg0_id,
                    source_id=source_id,
                    epoch_id=epoch_id,
                    storage_key=f"{source_id}/{epoch_id}/000000.mp4",
                    capture_start=t0,
                    capture_end=seg0_end,
                    origin_pts_us=info0.origin_pts_us,
                    duration_us=info0.duration_us,
                    clock_quality="synthetic_replay",
                    status="ready",
                )
                seg1 = Recording(
                    id=seg1_id,
                    source_id=source_id,
                    epoch_id=epoch_id,
                    storage_key=f"{source_id}/{epoch_id}/000001.mp4",
                    capture_start=seg0_end,
                    capture_end=seg1_end,
                    origin_pts_us=info1.origin_pts_us,
                    duration_us=info1.duration_us,
                    clock_quality="synthetic_replay",
                    status="ready",
                )
                db.add_all([seg0, seg1])
                await db.commit()
                await db.refresh(seg0)
                await db.refresh(seg1)
                return seg0, seg1

        seg0, seg1 = client.portal.call(_seed)

        class _DummyEngine:
            pass

        mgr = SessionManager()
        managed = ManagedSession(
            stream_id=uuid4(),
            session_id=uuid4(),
            source_name="Seg2 Cam",
            model_id="mobilenet-ssd",
            display_threshold=0.5,
            target_fps=5.0,
            save_evidence=False,
            engine=_DummyEngine(),  # type: ignore[arg-type]
            model_version="test",
            epoch_id=uuid4(),
            clock_quality="synthetic_replay",
        )
        # Align managed IDs with seeded source/session/epoch
        from uuid import UUID

        managed.stream_id = UUID(source_id)
        managed.session_id = UUID(session_id)
        managed.epoch_id = UUID(epoch_id)

        ev_contract = TemporalEventContract(
            event_id=uuid4(),
            stream_id=UUID(source_id),
            session_id=UUID(session_id),
            epoch_id=UUID(epoch_id),
            track_id="7",
            event_type=EventType.OBJECT_ENTERED_ZONE,
            object_class="forklift",
            first_observed_us=6_600_000,
            last_observed_us=7_000_000,
            confirmation_us=7_000_000,
            hit_count=2,
            confidence_mean=0.9,
            confidence_max=0.92,
            model_id="mobilenet-ssd",
            model_version="caffe-test",
            geometry_id="z1",
            geometry_name="Dock",
            geometry_revision=1,
            clock_quality="synthetic_replay",
            idempotency_key=f"{session_id}:seg2_ev",
        )
        client.portal.call(mgr._persist_events, managed, [ev_contract], None)

        async def _load_ev() -> TemporalEvent:
            async with AsyncSessionLocal() as db:
                row = await db.scalar(select(TemporalEvent).where(TemporalEvent.id == str(ev_contract.event_id)))
                assert row is not None
                return row

        ev_row = client.portal.call(_load_ev)
        assert ev_row.recording_id == seg1_id
        assert ev_row.confirmation_us == 7_000_000
        assert ev_row.capture_at is not None
        assert ev_row.capture_at.replace(tzinfo=UTC) == t0 + timedelta(seconds=7)

        # Mismatched recording ID must be rejected
        with pytest.raises(UncorrelatedEventError):
            build_candidate_from_event(ev_row, seg0)

        # Derived candidate seeks local offset 1.0s (7s - 6s), preserving ev_row.confirmation_us = 7s
        cand = build_candidate_from_event(ev_row, seg1, bbox_xyxy=(0.25, 0.25, 0.75, 0.75))
        assert cand.offset_us == 1_000_000
        assert ev_row.confirmation_us == 7_000_000

        # Also test a between-frame requested offset (1_015_000 us at 24 FPS)
        between_cand = ObservationCandidate(
            offset_us=1_015_000,
            kind="crop",
            track_id="8",
            object_class="pallet",
            confidence=0.85,
            bbox_xyxy=(0.25, 0.25, 0.75, 0.75),
            model_id="mobilenet-ssd",
            model_version="caffe-test",
        )

        async def _persist() -> tuple[list[VisualObservation], int]:
            async with AsyncSessionLocal() as db:
                res1 = await persist_recording_observations(
                    db, seg1, [cand, between_cand], recordings_dir=rec_dir, evidence_dir=ev_dir, apply_selection=False
                )
                res2 = await persist_recording_observations(
                    db, seg1, [cand, between_cand], recordings_dir=rec_dir, evidence_dir=ev_dir, apply_selection=False
                )
                return res1.inserted, res2.skipped_duplicates

        inserted, skipped = client.portal.call(_persist)
        assert len(inserted) == 2
        assert skipped == 2

        obs_ev, obs_between = inserted[0], inserted[1]
        assert obs_ev.recording_id == seg1_id
        assert obs_ev.offset_us == 1_000_000
        assert obs_ev.capture_at.replace(tzinfo=UTC) == t0 + timedelta(seconds=7)

        crop_resp = client.get(f"/api/v1/observations/{obs_ev.id}/crop")
        assert crop_resp.status_code == 200
        img = Image.open(BytesIO(crop_resp.content))
        r_px, g_px, b_px = img.getpixel((img.width // 2, img.height // 2))
        assert r_px > 180 and g_px > 180 and b_px < 80, f"Expected yellow 6-8s marker, got {(r_px, g_px, b_px)}"

        # Between-frame request: stored offset_us and capture_at describe the SAME decoded frame
        assert obs_between.offset_us != 1_015_000
        assert obs_between.capture_at.replace(tzinfo=UTC) == seg0_end + timedelta(microseconds=obs_between.offset_us)
