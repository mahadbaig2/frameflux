"""Backend persistence, retry, B.4 provenance, and SKU47 replay tests for D.3."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import av
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import OperationalError

from backend.app.database import AsyncSessionLocal, Recording, StreamSession, TemporalEvent, VideoSource
from backend.app.main import app
from backend.app.streams.worker import ManagedSession, SessionManager
from vision.contracts import EventType, TemporalEventContract


def test_alembic_d3_upgrade_and_existing_rows(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "d3_mig.sqlite"
    url = f"sqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("FRAMEFLUX_DATABASE_URL", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    # Downgrade d3e4f5a6b7c8 to c2d3e4f5a6b7 so temporal_events has pre-D.3 schema
    command.downgrade(cfg, "c2d3e4f5a6b7")

    eng = create_engine(url)
    with eng.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO video_sources (id, owner_id, name, source_type, status, config_revision, config_json, created_at, updated_at) "
            "VALUES ('src1', 'op', 'Cam', 'demo', 'idle', 1, '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
        conn.exec_driver_sql(
            "INSERT INTO stream_sessions (id, source_id, config_revision, model_id, model_version, time_base, status, started_at) "
            "VALUES ('sess1', 'src1', 1, 'mobilenet-ssd', 'v1', 'file_pts', 'stopped', CURRENT_TIMESTAMP)"
        )
        conn.exec_driver_sql(
            "INSERT INTO temporal_events (id, stream_id, session_id, source_name, event_type, object_class, "
            "first_observed_us, last_observed_us, confirmation_us, committed_at, hit_count, confidence_mean, "
            "confidence_max, rule_revision, model_id, model_version, coverage_status, gap_flag, reason, idempotency_key) "
            "VALUES ('ev1', 'src1', 'sess1', 'Cam', 'object_appeared', 'pallet', 0, 0, 0, CURRENT_TIMESTAMP, "
            "1, 0.9, 0.9, 1, 'mobilenet-ssd', 'v1', 'covered', 0, 'legacy', 'k1')"
        )
    eng.dispose()

    command.upgrade(cfg, "head")
    eng2 = create_engine(url)
    insp = inspect(eng2)
    cols = {c["name"] for c in insp.get_columns("temporal_events")}
    assert {"epoch_id", "clock_quality", "capture_at", "recording_id"}.issubset(cols)
    with eng2.connect() as conn:
        row = conn.exec_driver_sql("SELECT epoch_id, clock_quality, capture_at, recording_id FROM temporal_events WHERE id='ev1'").fetchone()
        assert row == (None, "unknown", None, None)
    eng2.dispose()


def test_worker_retry_duplicate_and_b4_capture_provenance() -> None:
    with TestClient(app) as client:
        stream_id = uuid4()
        session_id = uuid4()
        epoch_mapped = uuid4()
        epoch_unmapped = uuid4()
        t0 = datetime(2026, 12, 21, 0, 0, 0, tzinfo=UTC)

        async def _setup() -> None:
            async with AsyncSessionLocal() as db:
                db.add(VideoSource(id=str(stream_id), name="Dock Cam", source_type="rtsp"))
                await db.flush()
                db.add(StreamSession(id=str(session_id), source_id=str(stream_id), status="running"))
                db.add(
                    Recording(
                        id=str(uuid4()),
                        source_id=str(stream_id),
                        epoch_id=str(epoch_mapped),
                        storage_key=f"{stream_id}/{epoch_mapped}/000000.mp4",
                        capture_start=t0,
                        capture_end=t0 + timedelta(seconds=10),
                        origin_pts_us=0,
                        duration_us=10_000_000,
                        clock_quality="synthetic_replay",
                        status="ready",
                    )
                )
                await db.commit()

        client.portal.call(_setup)

        class _DummyEngine:
            pass

        mgr = SessionManager()
        managed = ManagedSession(
            stream_id=stream_id,
            session_id=session_id,
            source_name="Dock Cam",
            model_id="mobilenet-ssd",
            display_threshold=0.5,
            target_fps=5.0,
            save_evidence=False,
            engine=_DummyEngine(),  # type: ignore[arg-type]
            model_version="test",
            epoch_id=epoch_mapped,
            clock_quality="synthetic_replay",
        )

        ev_mapped = TemporalEventContract(
            event_id=uuid4(),
            stream_id=stream_id,
            session_id=session_id,
            epoch_id=epoch_mapped,
            track_id="0",
            event_type=EventType.OBJECT_ENTERED_ZONE,
            object_class="pallet",
            first_observed_us=1_000_000,
            last_observed_us=1_400_000,
            confirmation_us=1_400_000,
            hit_count=2,
            confidence_mean=0.8,
            confidence_max=0.85,
            model_id="mobilenet-ssd",
            model_version="test",
            geometry_id="z1",
            geometry_name="Receiving",
            geometry_revision=2,
            clock_quality="synthetic_replay",
            reason="zone_entry",
            idempotency_key=f"{session_id}:r1:0:z1@g2:object_entered_zone:1",
        )

        # Simulate transient OperationalError on first write attempt -> retry succeeds
        orig_write = mgr._write_events
        calls = {"n": 0}

        async def _flaky_write(m, evs, frame_rgb):
            calls["n"] += 1
            if calls["n"] == 1:
                raise OperationalError("sqlite lock", {}, Exception("locked"))
            return await orig_write(m, evs, frame_rgb)

        mgr._write_events = _flaky_write  # type: ignore[method-assign]
        client.portal.call(mgr._persist_events, managed, [ev_mapped], None)
        assert managed.persistence_retries == 1
        assert managed.lost_events == 0

        # Duplicate replay of same event -> idempotently skipped
        client.portal.call(mgr._persist_events, managed, [ev_mapped], None)

        # Unmapped epoch event -> capture_at=None, recording_id=None, confirmation_us preserved
        managed.epoch_id = epoch_unmapped
        managed.clock_quality = "receiver_estimate"
        ev_unmapped = TemporalEventContract(
            event_id=uuid4(),
            stream_id=stream_id,
            session_id=session_id,
            epoch_id=epoch_unmapped,
            track_id="0",
            event_type=EventType.OBJECT_APPEARED,
            object_class="forklift",
            first_observed_us=200_000,
            last_observed_us=200_000,
            confirmation_us=200_000,
            hit_count=1,
            confidence_mean=0.9,
            confidence_max=0.9,
            model_id="mobilenet-ssd",
            model_version="test",
            clock_quality="receiver_estimate",
            reason="confirmed_hit",
            idempotency_key=f"{session_id}:e2:0:none:object_appeared:1",
        )
        client.portal.call(mgr._persist_events, managed, [ev_unmapped], None)

        async def _verify() -> list[TemporalEvent]:
            async with AsyncSessionLocal() as db:
                rows = (
                    await db.execute(
                        select(TemporalEvent).where(TemporalEvent.session_id == str(session_id)).order_by(TemporalEvent.confirmation_us.desc())
                    )
                ).scalars().all()
                return list(rows)

        rows = client.portal.call(_verify)
        assert len(rows) == 2
        r_mapped, r_unmapped = rows[0], rows[1]
        assert r_mapped.geometry_revision == 2
        assert r_mapped.epoch_id == str(epoch_mapped)
        assert r_mapped.recording_id is not None
        assert r_mapped.clock_quality == "synthetic_replay"
        assert r_mapped.capture_at is not None
        assert r_mapped.capture_at.replace(tzinfo=UTC) == t0 + timedelta(microseconds=1_400_000)

        assert r_unmapped.epoch_id == str(epoch_unmapped)
        assert r_unmapped.recording_id is None
        assert r_unmapped.capture_at is None
        assert r_unmapped.clock_quality == "receiver_estimate"
        assert r_unmapped.confirmation_us == 200_000


def test_sku47_replay_no_match_sku48_and_range_playback(tmp_path, monkeypatch) -> None:
    from backend.app.api import sources as sources_api

    clip_path = tmp_path / "sku_clip.mp4"
    with av.open("public/demo.mp4") as src, av.open(str(clip_path), "w") as dst:
        st = dst.add_stream_from_template(src.streams.video[0])
        for i, pkt in enumerate(src.demux(video=0)):
            if i >= 30:
                break
            if pkt.dts is not None:
                pkt.stream = st
                dst.mux(pkt)

    monkeypatch.setattr(sources_api, "settings", type("S", (), {"uploads_dir": tmp_path, "max_upload_bytes": 10_000_000})())

    with TestClient(app) as client:
        upload = client.post("/api/v1/uploads", files={"file": ("sku_clip.mp4", clip_path.read_bytes(), "video/mp4")})
        assert upload.status_code == 201
        upload_id = upload.json()["upload_id"]

        source_id = str(uuid4())
        session_id = str(uuid4())

        async def _seed() -> str:
            from backend.app.database.models import SessionMedia

            entry = TemporalEvent(
                id=str(uuid4()),
                session_id=session_id,
                stream_id=source_id,
                source_name="Receiving",
                event_type="object_entered_zone",
                object_class="pallet",
                track_id="7",
                geometry_id="A",
                geometry_name="Receiving",
                geometry_revision=1,
                confirmation_us=2_000_000,
                idempotency_key=f"{session_id}:r1:7:A@g1:object_entered_zone:1",
                coverage_status="covered",
                gap_flag=False,
            )
            exit_ev = TemporalEvent(
                id=str(uuid4()),
                session_id=session_id,
                stream_id=source_id,
                source_name="Receiving",
                event_type="object_exited_zone",
                object_class="pallet",
                track_id="7",
                geometry_id="A",
                geometry_name="Receiving",
                geometry_revision=1,
                confirmation_us=6_000_000,
                idempotency_key=f"{session_id}:r1:7:A@g1:object_exited_zone:1",
                coverage_status="covered",
                gap_flag=False,
            )
            arrival = TemporalEvent(
                id=str(uuid4()),
                session_id=session_id,
                stream_id=source_id,
                source_name="Receiving",
                event_type="object_entered_zone",
                object_class="pallet",
                track_id="7",
                geometry_id="B",
                geometry_name="Staging",
                geometry_revision=1,
                confirmation_us=12_000_000,
                idempotency_key=f"{session_id}:r1:7:B@g1:object_entered_zone:1",
                coverage_status="covered",
                gap_flag=False,
            )
            async with AsyncSessionLocal() as db:
                db.add(VideoSource(id=source_id, name="Receiving", source_type="file"))
                await db.flush()
                db.add(StreamSession(id=session_id, source_id=source_id, status="stopped"))
                await db.flush()
                db.add(SessionMedia(session_id=session_id, kind="file", upload_id=upload_id, fps=5.0, threshold=0.55))
                db.add_all([entry, exit_ev, arrival])
                await db.commit()
            return entry.id

        entry_id = client.portal.call(_seed)
        csv_body = f"scan_id,sku,unit_id,entry_event_id\n{source_id}-1,sku47,PALLET-12,{entry_id}\n"
        assert client.post("/api/v1/warehouse/scans", files={"file": ("scans.csv", csv_body, "text/csv")}).json() == {
            "imported": 1,
            "repeated": 0,
        }
        assert client.post("/api/v1/warehouse/scans", files={"file": ("scans.csv", csv_body, "text/csv")}).json() == {
            "imported": 0,
            "repeated": 1,
        }

        res47 = client.post(
            "/api/v1/warehouse/movements",
            json={"source_id": source_id, "from_zone_id": "A", "to_zone_id": "B", "question": "When did the SKU47 items move?"},
        ).json()
        assert len(res47["matches"]) == 1
        assert res47["matches"][0]["unit_id"] == "PALLET-12"
        play_url = res47["matches"][0]["clip"]["url"]
        range_resp = client.get(play_url, headers={"Range": "bytes=0-31"})
        assert range_resp.status_code == 206
        assert len(range_resp.content) == 32

        res48 = client.post(
            "/api/v1/warehouse/movements",
            json={"source_id": source_id, "from_zone_id": "A", "to_zone_id": "B", "question": "When did the SKU48 items move?"},
        ).json()
        assert res48["matches"] == []


def test_event_to_recording_segment_bounds_gaps_and_live_epoch_mismatch(tmp_path, monkeypatch) -> None:
    from io import BytesIO
    from pathlib import Path

    from PIL import Image

    from backend.app.media import playback as playback_mod
    from backend.app.media.archive import probe_segment
    from scripts.generate_timestamp_marker import ensure_timestamp_marker

    marker_path = ensure_timestamp_marker(Path(".models/warehouse/timestamp_marker.mp4"))
    assert marker_path.exists(), "timestamp_marker.mp4 fixture required"

    stream_id = uuid4()
    session_id = uuid4()
    archive_epoch = uuid4()
    live_epoch = uuid4()

    rec_dir = tmp_path / "recordings"
    seg_dir = rec_dir / str(stream_id) / str(archive_epoch)
    seg_dir.mkdir(parents=True, exist_ok=True)
    seg0_path = seg_dir / "000000.mp4"
    seg1_path = seg_dir / "000001.mp4"

    # Split timestamp_marker.mp4 into two 4.0s segments: [0..4s) and [4..8s)
    with av.open(str(marker_path)) as src:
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

    monkeypatch.setattr(
        playback_mod,
        "settings",
        type("S", (), {"recordings_dir": rec_dir})(),
    )

    with TestClient(app) as client:
        seg0_id = str(uuid4())
        seg1_id = str(uuid4())
        gap_epoch = uuid4()
        unavail_epoch = uuid4()

        async def _seed() -> None:
            async with AsyncSessionLocal() as db:
                db.add(VideoSource(id=str(stream_id), name="Marker Cam", source_type="rtsp"))
                await db.flush()
                db.add(StreamSession(id=str(session_id), source_id=str(stream_id), status="running"))
                db.add_all([
                    Recording(
                        id=seg0_id,
                        source_id=str(stream_id),
                        epoch_id=str(archive_epoch),
                        storage_key=f"{stream_id}/{archive_epoch}/000000.mp4",
                        capture_start=t0,
                        capture_end=seg0_end,
                        origin_pts_us=info0.origin_pts_us,
                        duration_us=info0.duration_us,
                        clock_quality="synthetic_replay",
                        status="ready",
                    ),
                    Recording(
                        id=seg1_id,
                        source_id=str(stream_id),
                        epoch_id=str(archive_epoch),
                        storage_key=f"{stream_id}/{archive_epoch}/000001.mp4",
                        capture_start=seg0_end,
                        capture_end=seg1_end,
                        origin_pts_us=info1.origin_pts_us,
                        duration_us=info1.duration_us,
                        clock_quality="synthetic_replay",
                        status="ready",
                    ),
                    # Gap epoch: seg0 [0..4s), missing [4..8s), seg2 [8..12s)
                    Recording(
                        id=str(uuid4()),
                        source_id=str(stream_id),
                        epoch_id=str(gap_epoch),
                        storage_key=f"{stream_id}/{gap_epoch}/000000.mp4",
                        capture_start=t0,
                        capture_end=t0 + timedelta(seconds=4),
                        duration_us=4_000_000,
                        clock_quality="synthetic_replay",
                        status="ready",
                    ),
                    Recording(
                        id=str(uuid4()),
                        source_id=str(stream_id),
                        epoch_id=str(gap_epoch),
                        storage_key=f"{stream_id}/{gap_epoch}/000002.mp4",
                        capture_start=t0 + timedelta(seconds=8),
                        capture_end=t0 + timedelta(seconds=12),
                        duration_us=4_000_000,
                        clock_quality="synthetic_replay",
                        status="ready",
                    ),
                    # Unavailable segment (status='failed')
                    Recording(
                        id=str(uuid4()),
                        source_id=str(stream_id),
                        epoch_id=str(unavail_epoch),
                        storage_key=f"{stream_id}/{unavail_epoch}/000000.mp4",
                        capture_start=t0,
                        capture_end=t0 + timedelta(seconds=4),
                        duration_us=4_000_000,
                        clock_quality="synthetic_replay",
                        status="failed",
                    ),
                ])
                await db.commit()

        client.portal.call(_seed)

        class _DummyEngine:
            pass

        mgr = SessionManager()
        managed = ManagedSession(
            stream_id=stream_id,
            session_id=session_id,
            source_name="Marker Cam",
            model_id="mobilenet-ssd",
            display_threshold=0.5,
            target_fps=5.0,
            save_evidence=False,
            engine=_DummyEngine(),  # type: ignore[arg-type]
            model_version="test",
            epoch_id=archive_epoch,
            clock_quality="synthetic_replay",
        )

        # 1. Event in 2nd ready segment (7.0s -> inside [6.0s, 10.0s) -> yellow 6-8s marker)
        ev_seg1 = TemporalEventContract(
            event_id=uuid4(),
            stream_id=stream_id,
            session_id=session_id,
            epoch_id=archive_epoch,
            track_id="1",
            event_type=EventType.OBJECT_APPEARED,
            object_class="forklift",
            first_observed_us=7_000_000,
            last_observed_us=7_000_000,
            confirmation_us=7_000_000,
            hit_count=1,
            confidence_mean=0.9,
            confidence_max=0.9,
            model_id="mobilenet-ssd",
            model_version="test",
            clock_quality="synthetic_replay",
            idempotency_key=f"{session_id}:seg1",
        )
        # 2. Event exactly on segment boundary (info0.duration_us -> half-open assigns to seg1 at offset 0)
        ev_boundary = TemporalEventContract(
            event_id=uuid4(),
            stream_id=stream_id,
            session_id=session_id,
            epoch_id=archive_epoch,
            track_id="2",
            event_type=EventType.OBJECT_APPEARED,
            object_class="pallet",
            first_observed_us=info0.duration_us,
            last_observed_us=info0.duration_us,
            confirmation_us=info0.duration_us,
            hit_count=1,
            confidence_mean=0.9,
            confidence_max=0.9,
            model_id="mobilenet-ssd",
            model_version="test",
            clock_quality="synthetic_replay",
            idempotency_key=f"{session_id}:boundary",
        )
        # 3a. Event in gap [4s, 8s) -> unresolved
        ev_gap = TemporalEventContract(
            event_id=uuid4(),
            stream_id=stream_id,
            session_id=session_id,
            epoch_id=gap_epoch,
            track_id="3",
            event_type=EventType.OBJECT_APPEARED,
            object_class="pallet",
            first_observed_us=5_000_000,
            last_observed_us=5_000_000,
            confirmation_us=5_000_000,
            hit_count=1,
            confidence_mean=0.9,
            confidence_max=0.9,
            model_id="mobilenet-ssd",
            model_version="test",
            clock_quality="synthetic_replay",
            idempotency_key=f"{session_id}:gap",
        )
        # 3b. Event in unavailable (status='failed') segment -> unresolved
        ev_unavail = TemporalEventContract(
            event_id=uuid4(),
            stream_id=stream_id,
            session_id=session_id,
            epoch_id=unavail_epoch,
            track_id="4",
            event_type=EventType.OBJECT_APPEARED,
            object_class="pallet",
            first_observed_us=1_000_000,
            last_observed_us=1_000_000,
            confirmation_us=1_000_000,
            hit_count=1,
            confidence_mean=0.9,
            confidence_max=0.9,
            model_id="mobilenet-ssd",
            model_version="test",
            clock_quality="synthetic_replay",
            idempotency_key=f"{session_id}:unavail",
        )
        # 4. Live event whose inference epoch_id differs from archive_epoch -> unresolved
        ev_live_mismatch = TemporalEventContract(
            event_id=uuid4(),
            stream_id=stream_id,
            session_id=session_id,
            epoch_id=live_epoch,
            track_id="5",
            event_type=EventType.OBJECT_APPEARED,
            object_class="forklift",
            first_observed_us=1_000_000,
            last_observed_us=1_000_000,
            confirmation_us=1_000_000,
            hit_count=1,
            confidence_mean=0.9,
            confidence_max=0.9,
            model_id="mobilenet-ssd",
            model_version="test",
            clock_quality="synthetic_replay",
            idempotency_key=f"{session_id}:live_mismatch",
        )

        client.portal.call(
            mgr._persist_events,
            managed,
            [ev_seg1, ev_boundary, ev_gap, ev_unavail, ev_live_mismatch],
            None,
        )

        async def _fetch() -> dict[str, TemporalEvent]:
            async with AsyncSessionLocal() as db:
                rows = (
                    await db.execute(select(TemporalEvent).where(TemporalEvent.session_id == str(session_id)))
                ).scalars().all()
                return {r.idempotency_key: r for r in rows}

        by_key = client.portal.call(_fetch)

        r_seg1 = by_key[f"{session_id}:seg1"]
        assert r_seg1.recording_id == seg1_id
        assert r_seg1.capture_at is not None
        assert r_seg1.capture_at.replace(tzinfo=UTC) == t0 + timedelta(microseconds=7_000_000)

        # Verify decoded frame from seg1 at resolved capture_at shows the yellow (6-8s) marker
        frame_resp = client.get(
            f"/api/v1/recordings/{seg1_id}/frame",
            params={"capture_at": r_seg1.capture_at.replace(tzinfo=UTC).isoformat()},
        )
        assert frame_resp.status_code == 200
        img = Image.open(BytesIO(frame_resp.content))
        r_px, g_px, b_px = img.getpixel((320, 180))
        assert r_px > 180 and g_px > 180 and b_px < 80, f"Expected yellow 6-8s marker, got {(r_px, g_px, b_px)}"

        r_bound = by_key[f"{session_id}:boundary"]
        assert r_bound.recording_id == seg1_id
        assert r_bound.capture_at is not None
        assert r_bound.capture_at.replace(tzinfo=UTC) == seg0_end

        for key, expected_us in [
            (f"{session_id}:gap", 5_000_000),
            (f"{session_id}:unavail", 1_000_000),
            (f"{session_id}:live_mismatch", 1_000_000),
        ]:
            row = by_key[key]
            assert row.recording_id is None
            assert row.capture_at is None
            assert row.confirmation_us == expected_us
            assert row.clock_quality == "synthetic_replay"


def test_later_segment_without_epoch_origin_stays_unresolved_and_explicit_origin_maps() -> None:
    stream_id = uuid4()
    session_id = uuid4()
    later_only_epoch = uuid4()
    later_seg_id = str(uuid4())
    t0 = datetime(2026, 12, 21, 0, 0, 0, tzinfo=UTC)

    with TestClient(app) as client:
        async def _seed() -> None:
            async with AsyncSessionLocal() as db:
                db.add(VideoSource(id=str(stream_id), name="Later Seg Cam", source_type="rtsp"))
                await db.flush()
                db.add(StreamSession(id=str(session_id), source_id=str(stream_id), status="running"))
                # Only segment 1 (000001.mp4) exists; segment 0 and any earlier coverage row are absent.
                db.add(
                    Recording(
                        id=later_seg_id,
                        source_id=str(stream_id),
                        epoch_id=str(later_only_epoch),
                        storage_key=f"{stream_id}/{later_only_epoch}/000001.mp4",
                        capture_start=t0 + timedelta(seconds=6),
                        capture_end=t0 + timedelta(seconds=10),
                        duration_us=4_000_000,
                        clock_quality="synthetic_replay",
                        status="ready",
                    )
                )
                await db.commit()

        client.portal.call(_seed)

        class _DummyEngine:
            pass

        mgr = SessionManager()
        managed = ManagedSession(
            stream_id=stream_id,
            session_id=session_id,
            source_name="Later Seg Cam",
            model_id="mobilenet-ssd",
            display_threshold=0.5,
            target_fps=5.0,
            save_evidence=False,
            engine=_DummyEngine(),  # type: ignore[arg-type]
            model_version="test",
            epoch_id=later_only_epoch,
            epoch_origin_utc=None,
            clock_quality="synthetic_replay",
        )

        # Without a verified epoch origin, a small epoch-relative offset (1.0s) must NOT resolve to seg1.
        ev_unanchored = TemporalEventContract(
            event_id=uuid4(),
            stream_id=stream_id,
            session_id=session_id,
            epoch_id=later_only_epoch,
            track_id="1",
            event_type=EventType.OBJECT_APPEARED,
            object_class="forklift",
            first_observed_us=1_000_000,
            last_observed_us=1_000_000,
            confirmation_us=1_000_000,
            hit_count=1,
            confidence_mean=0.9,
            confidence_max=0.9,
            model_id="mobilenet-ssd",
            model_version="test",
            clock_quality="synthetic_replay",
            idempotency_key=f"{session_id}:unanchored_small",
        )
        client.portal.call(mgr._persist_events, managed, [ev_unanchored], None)

        # With an explicit epoch origin (t0), 1.0s (prior to [6s, 10s)) stays unresolved, while 7.0s maps to seg1.
        managed.epoch_origin_utc = t0
        ev_explicit_early = TemporalEventContract(
            event_id=uuid4(),
            stream_id=stream_id,
            session_id=session_id,
            epoch_id=later_only_epoch,
            track_id="2",
            event_type=EventType.OBJECT_APPEARED,
            object_class="pallet",
            first_observed_us=1_000_000,
            last_observed_us=1_000_000,
            confirmation_us=1_000_000,
            hit_count=1,
            confidence_mean=0.9,
            confidence_max=0.9,
            model_id="mobilenet-ssd",
            model_version="test",
            clock_quality="synthetic_replay",
            idempotency_key=f"{session_id}:explicit_early",
        )
        ev_explicit_seg1 = TemporalEventContract(
            event_id=uuid4(),
            stream_id=stream_id,
            session_id=session_id,
            epoch_id=later_only_epoch,
            track_id="3",
            event_type=EventType.OBJECT_APPEARED,
            object_class="forklift",
            first_observed_us=7_000_000,
            last_observed_us=7_000_000,
            confirmation_us=7_000_000,
            hit_count=1,
            confidence_mean=0.9,
            confidence_max=0.9,
            model_id="mobilenet-ssd",
            model_version="test",
            clock_quality="synthetic_replay",
            idempotency_key=f"{session_id}:explicit_seg1",
        )
        client.portal.call(mgr._persist_events, managed, [ev_explicit_early, ev_explicit_seg1], None)

        async def _fetch() -> dict[str, TemporalEvent]:
            async with AsyncSessionLocal() as db:
                rows = (
                    await db.execute(select(TemporalEvent).where(TemporalEvent.session_id == str(session_id)))
                ).scalars().all()
                return {r.idempotency_key: r for r in rows}

        by_key = client.portal.call(_fetch)
        r_unanchored = by_key[f"{session_id}:unanchored_small"]
        assert r_unanchored.recording_id is None
        assert r_unanchored.capture_at is None
        assert r_unanchored.confirmation_us == 1_000_000
        assert r_unanchored.clock_quality == "synthetic_replay"

        r_early = by_key[f"{session_id}:explicit_early"]
        assert r_early.recording_id is None
        assert r_early.capture_at is None
        assert r_early.confirmation_us == 1_000_000

        r_seg1 = by_key[f"{session_id}:explicit_seg1"]
        assert r_seg1.recording_id == later_seg_id
        assert r_seg1.capture_at is not None
        assert r_seg1.capture_at.replace(tzinfo=UTC) == t0 + timedelta(seconds=7)
