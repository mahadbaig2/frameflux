"""Tests for OP.4 perception provenance, additive migration, and two-config replay."""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import numpy as np
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text

from backend.app.database import (
    AsyncSessionLocal,
    Recording,
    StreamSession,
    TemporalEvent,
    VideoSource,
    VisualObservation,
)
from backend.app.main import app
from backend.app.media.archive import probe_segment
from backend.app.media.observations import build_candidate_from_event, persist_recording_observations
from vision.contracts import LineConfig, NormalizedPoint, TimeBase, ZoneConfig
from vision.detection import DetectorAdapter, RawPredictions
from vision.engine import VisionEngine
from vision.events import TemporalRuleConfig
from vision.processing import FrameInput
from vision.tracking import TrackerConfig


class _StubDetector(DetectorAdapter):
    model_id = "mobilenet-ssd"
    model_version = "caffe-52eed8be8052"
    device = "cpu"

    def load(self) -> None:
        return None

    def close(self) -> None:
        return None

    def predict(self, frame: FrameInput) -> RawPredictions:
        return RawPredictions(
            xyxy_px=np.array([[100.0, 120.0, 260.0, 340.0]], dtype=np.float32),
            confidences=np.array([0.88], dtype=np.float32),
            class_ids=np.array([1], dtype=np.int32),
            labels=["person"],
            inference_ms=2.0,
            model_id=self.model_id,
            model_version=self.model_version,
            device="cpu",
        )


def test_tracker_and_rule_config_hash_reproducibility() -> None:
    cfg_a = TrackerConfig(class_smoothing=False)
    cfg_b = TrackerConfig(class_smoothing=True)

    hash_a = cfg_a.config_hash(display_threshold=0.5, target_fps=5.0)
    hash_b = cfg_b.config_hash(display_threshold=0.5, target_fps=5.0)
    assert hash_a != hash_b
    assert len(hash_a) == 64

    reproduced = hashlib.sha256(
        json.dumps(
            cfg_a.canonical_payload(display_threshold=0.5, target_fps=5.0),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    assert reproduced == hash_a

    rule_1 = TemporalRuleConfig(rule_revision=1)
    rule_2 = TemporalRuleConfig(rule_revision=2)
    assert rule_1.config_hash() != rule_2.config_hash()
    assert TrackerConfig.hash_payload(cfg_a.canonical_payload(display_threshold=0.5, target_fps=5.0)) == hash_a


def test_op3_manifest_resolves_detector_release_id() -> None:
    from vision.detection import resolve_detector_release_id

    assert resolve_detector_release_id("mobilenet-ssd", "caffe-52eed8be8052") == "frameflux-detector-baseline-v1"
    assert (
        resolve_detector_release_id("roboflow:rfdetr-nano", "roboflow-1.10.2:coco/38:5362b72bfb9f")
        == "frameflux-detector-baseline-v1"
    )
    assert resolve_detector_release_id("warehouse-loco", "loco-3760e6c7dac8") == "frameflux-detector-baseline-v1"
    assert resolve_detector_release_id("unknown-model", "v0") is None

    engine = VisionEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        detector=_StubDetector(),
        display_threshold=0.5,
        target_fps=5.0,
    )
    assert engine.detector_release_id == "frameflux-detector-baseline-v1"


def test_op4_alembic_migration_and_legacy_rows_null(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "op4_mig.sqlite"
    url = f"sqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("FRAMEFLUX_DATABASE_URL", url)
    cfg = Config("alembic.ini")

    command.upgrade(cfg, "head")
    eng = create_engine(url)
    insp = inspect(eng)
    assert {
        "tracker_config_hash",
        "rule_config_hash",
        "detector_release_id",
    }.issubset({c["name"] for c in insp.get_columns("stream_sessions")})
    assert {
        "tracker_config_hash",
        "detector_release_id",
    }.issubset({c["name"] for c in insp.get_columns("temporal_events")})
    assert {
        "tracker_config_hash",
        "rule_revision",
        "geometry_revision",
        "detector_release_id",
    }.issubset({c["name"] for c in insp.get_columns("visual_observations")})

    # Downgrade to pre-OP.4 head and insert legacy rows with no OP.4 columns.
    command.downgrade(cfg, "e4a2b9d1c603")
    insp = inspect(eng)
    assert "tracker_config_hash" not in {c["name"] for c in insp.get_columns("stream_sessions")}
    assert "tracker_config_hash" not in {c["name"] for c in insp.get_columns("temporal_events")}
    assert "tracker_config_hash" not in {c["name"] for c in insp.get_columns("visual_observations")}

    src_id = str(uuid4())
    sess_id = str(uuid4())
    rec_id = str(uuid4())
    ev_id = str(uuid4())
    obs_id = str(uuid4())
    now = datetime.now(UTC).isoformat()

    with eng.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO video_sources (id, owner_id, name, source_type, uri, config_revision, config_json, status, created_at, updated_at) "
                "VALUES (:id, 'local-admin', 'legacy-cam', 'rtsp', 'rtsp://127.0.0.1/live', 1, '{}', 'idle', :ts, :ts)"
            ),
            {"id": src_id, "ts": now},
        )
        conn.execute(
            text(
                "INSERT INTO stream_sessions (id, source_id, config_revision, model_id, model_version, time_base, status, started_at) "
                "VALUES (:id, :src, 1, 'mobilenet-ssd', 'legacy-v1', 'file_pts', 'stopped', :ts)"
            ),
            {"id": sess_id, "src": src_id, "ts": now},
        )
        conn.execute(
            text(
                "INSERT INTO recordings (id, source_id, epoch_id, storage_key, status, capture_start, origin_pts_us, duration_us, clock_quality, codec, width, height, fps, byte_size, created_at) "
                "VALUES (:id, :src, :ep, :key, 'ready', :ts, 0, 1000000, 'ntp_synced', 'h264', 640, 480, 30.0, 1024, :ts)"
            ),
            {"id": rec_id, "src": src_id, "ep": str(uuid4()), "key": f"{src_id}/ep/000000.mp4", "ts": now},
        )
        conn.execute(
            text(
                "INSERT INTO temporal_events (id, stream_id, session_id, source_name, event_type, object_class, first_observed_us, last_observed_us, confirmation_us, committed_at, hit_count, confidence_mean, confidence_max, rule_revision, model_id, model_version, coverage_status, gap_flag, clock_quality, reason, idempotency_key) "
                "VALUES (:id, :src, :sess, 'legacy-cam', 'object_appeared', 'person', 0, 0, 0, :ts, 1, 0.8, 0.8, 1, 'mobilenet-ssd', 'legacy-v1', 'covered', 0, 'unknown', 'legacy', :ik)"
            ),
            {"id": ev_id, "src": src_id, "sess": sess_id, "ts": now, "ik": f"legacy:{ev_id}"},
        )
        conn.execute(
            text(
                "INSERT INTO visual_observations (id, observation_key, recording_id, source_id, epoch_id, kind, selection_reason, offset_us, capture_at, clock_quality, frame_width, frame_height, model_id, model_version, pipeline_version, created_at) "
                "VALUES (:id, :ok, :rec, :src, :ep, 'event', 'explicit', 0, :ts, 'ntp_synced', 640, 480, 'mobilenet-ssd', 'legacy-v1', 'd4-v1', :ts)"
            ),
            {"id": obs_id, "ok": f"legacy-obs:{obs_id}", "rec": rec_id, "src": src_id, "ep": str(uuid4()), "ts": now},
        )

    command.upgrade(cfg, "head")
    with eng.connect() as conn:
        s_row = conn.execute(
            text("SELECT tracker_config_hash, rule_config_hash, detector_release_id FROM stream_sessions WHERE id = :id"),
            {"id": sess_id},
        ).one()
        assert tuple(s_row) == (None, None, None)

        e_row = conn.execute(
            text("SELECT tracker_config_hash, detector_release_id FROM temporal_events WHERE id = :id"),
            {"id": ev_id},
        ).one()
        assert tuple(e_row) == (None, None)

        o_row = conn.execute(
            text(
                "SELECT tracker_config_hash, rule_revision, geometry_revision, detector_release_id "
                "FROM visual_observations WHERE id = :id"
            ),
            {"id": obs_id},
        ).one()
        assert tuple(o_row) == (None, None, None, None)

    eng.dispose()


def test_op4_two_config_revisions_and_retry_idempotency(tmp_path) -> None:
    from scripts.generate_timestamp_marker import ensure_timestamp_marker

    rec_dir = tmp_path / "recordings"
    ev_dir = tmp_path / "evidence"

    sample_mp4 = ensure_timestamp_marker(Path(".models/warehouse/timestamp_marker.mp4"))

    source_id = uuid4()
    epoch_id = uuid4()
    rec_id = str(uuid4())
    storage_key = f"{source_id}/{epoch_id}/000000.mp4"
    dest_mp4 = rec_dir / storage_key
    dest_mp4.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(sample_mp4, dest_mp4)
    probe = probe_segment(dest_mp4)

    t0 = datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(microseconds=probe.duration_us)
    zone = ZoneConfig(
        id="zone-a",
        name="Loading Bay",
        revision=3,
        points=[
            NormalizedPoint(x=0.1, y=0.1),
            NormalizedPoint(x=0.9, y=0.1),
            NormalizedPoint(x=0.9, y=0.9),
            NormalizedPoint(x=0.1, y=0.9),
        ],
    )
    release_id = "frameflux-detector-baseline-v1"

    def _run_config(tracker_cfg: TrackerConfig, session_uuid):
        engine = VisionEngine(
            stream_id=source_id,
            session_id=session_uuid,
            detector=_StubDetector(),
            display_threshold=0.5,
            tracker_config=tracker_cfg,
            rule_config=TemporalRuleConfig(rule_revision=2, min_confirm_hits=1),
            detector_release_id=release_id,
            target_fps=5.0,
        )
        engine.event_engine.zones = [zone]
        engine.event_engine.lines = [
            LineConfig(
                id="line-1",
                name="Bay Gate",
                start=NormalizedPoint(x=0.05, y=0.5),
                end=NormalizedPoint(x=0.95, y=0.5),
            )
        ]
        rgb = np.zeros((480, 640, 3), dtype=np.uint8)
        events = []
        last_res = None
        for idx, src_us in ((1, 500_000), (2, 700_000)):
            frame = FrameInput(
                rgb=rgb,
                width=640,
                height=480,
                frame_id=idx,
                source_us=src_us,
                session_id=session_uuid,
                stream_id=source_id,
                time_base=TimeBase.FILE_PTS,
            )
            last_res = engine.process_frame(frame)
            events.extend(last_res.events)
        return engine, last_res, events

    sess_a_id = uuid4()
    sess_b_id = uuid4()
    eng_a, res_a, events_a = _run_config(TrackerConfig(class_smoothing=False), sess_a_id)
    eng_b, res_b, events_b = _run_config(TrackerConfig(class_smoothing=True), sess_b_id)

    assert eng_a.tracker_config_hash is not None
    assert eng_b.tracker_config_hash is not None
    assert eng_a.tracker_config_hash != eng_b.tracker_config_hash
    assert res_a.prediction.tracker_config_hash == eng_a.tracker_config_hash
    assert res_b.prediction.tracker_config_hash == eng_b.tracker_config_hash
    assert res_a.prediction.detector_release_id == release_id
    assert len(events_a) >= 1 and len(events_b) >= 1

    with TestClient(app) as client:
        async def _run_and_verify() -> None:
            async with AsyncSessionLocal() as db:
                src = VideoSource(
                    id=str(source_id),
                    name="op4-cam",
                    source_type="file",
                    uri=str(dest_mp4),
                )
                rec = Recording(
                    id=rec_id,
                    source_id=str(source_id),
                    epoch_id=str(epoch_id),
                    storage_key=storage_key,
                    status="ready",
                    capture_start=t0,
                    capture_end=t1,
                    origin_pts_us=probe.origin_pts_us,
                    duration_us=probe.duration_us,
                    clock_quality="ntp_synced",
                )
                db.add_all([src, rec])

                for sess_id, eng, ev_list in ((sess_a_id, eng_a, events_a), (sess_b_id, eng_b, events_b)):
                    db.add(
                        StreamSession(
                            id=str(sess_id),
                            source_id=str(source_id),
                            config_revision=1,
                            model_id="mobilenet-ssd",
                            model_version="caffe-52eed8be8052",
                            tracker_config_hash=eng.tracker_config_hash,
                            rule_config_hash=eng.rule_config_hash,
                            detector_release_id=eng.detector_release_id,
                            status="stopped",
                        )
                    )
                    for ev in ev_list:
                        db.add(
                            TemporalEvent(
                                id=str(ev.event_id),
                                stream_id=str(source_id),
                                session_id=str(sess_id),
                                epoch_id=str(epoch_id),
                                source_name="op4-cam",
                                track_id=ev.track_id,
                                event_type=ev.event_type.value,
                                object_class=ev.object_class,
                                first_observed_us=ev.first_observed_us,
                                last_observed_us=ev.last_observed_us,
                                confirmation_us=ev.confirmation_us,
                                capture_at=t0 + timedelta(microseconds=ev.confirmation_us),
                                recording_id=rec_id,
                                clock_quality="ntp_synced",
                                hit_count=ev.hit_count,
                                confidence_mean=ev.confidence_mean,
                                confidence_max=ev.confidence_max,
                                rule_revision=ev.rule_revision,
                                model_id=ev.model_id,
                                model_version=ev.model_version,
                                tracker_config_hash=ev.tracker_config_hash,
                                detector_release_id=ev.detector_release_id,
                                geometry_id="zone-a",
                                geometry_name="Loading Bay",
                                geometry_revision=3,
                                idempotency_key=ev.idempotency_key,
                            )
                        )
                await db.commit()

                ev_rows_a = (
                    await db.execute(select(TemporalEvent).where(TemporalEvent.session_id == str(sess_a_id)))
                ).scalars().all()
                ev_rows_b = (
                    await db.execute(select(TemporalEvent).where(TemporalEvent.session_id == str(sess_b_id)))
                ).scalars().all()
                assert all(r.tracker_config_hash == eng_a.tracker_config_hash for r in ev_rows_a)
                assert all(r.tracker_config_hash == eng_b.tracker_config_hash for r in ev_rows_b)
                assert all(r.detector_release_id == release_id for r in (*ev_rows_a, *ev_rows_b))

                cands_a = [build_candidate_from_event(r, rec, bbox_xyxy=(0.15, 0.25, 0.4, 0.7)) for r in ev_rows_a]
                cands_b = [build_candidate_from_event(r, rec, bbox_xyxy=(0.15, 0.25, 0.4, 0.7)) for r in ev_rows_b]

                res_obs_a = await persist_recording_observations(
                    db, rec, cands_a, recordings_dir=rec_dir, evidence_dir=ev_dir, apply_selection=False
                )
                res_obs_b = await persist_recording_observations(
                    db, rec, cands_b, recordings_dir=rec_dir, evidence_dir=ev_dir, apply_selection=False
                )
                assert len(res_obs_a.inserted) == len(ev_rows_a)
                assert len(res_obs_b.inserted) == len(ev_rows_b)
                assert res_obs_a.inserted[0].tracker_config_hash == eng_a.tracker_config_hash
                assert res_obs_b.inserted[0].tracker_config_hash == eng_b.tracker_config_hash
                assert res_obs_a.inserted[0].rule_revision == 2
                assert res_obs_a.inserted[0].geometry_revision == 3
                assert res_obs_a.inserted[0].detector_release_id == release_id

                # Retry revision A: must skip duplicates and preserve original provenance.
                retry_a = await persist_recording_observations(
                    db, rec, cands_a, recordings_dir=rec_dir, evidence_dir=ev_dir, apply_selection=False
                )
                assert retry_a.inserted == []
                assert retry_a.skipped_duplicates == len(ev_rows_a)

                total_obs = (
                    await db.execute(select(VisualObservation).where(VisualObservation.recording_id == rec_id))
                ).scalars().all()
                assert len(total_obs) == len(ev_rows_a) + len(ev_rows_b)

        client.portal.call(_run_and_verify)

        evs_resp = client.get(f"/api/v1/events?session_id={sess_a_id}")
        assert evs_resp.status_code == 200
        assert evs_resp.json()[0]["tracker_config_hash"] == eng_a.tracker_config_hash
        assert evs_resp.json()[0]["detector_release_id"] == release_id

        obs_resp = client.get(f"/api/v1/recordings/{rec_id}/observations")
        assert obs_resp.status_code == 200
        hashes = {item["tracker_config_hash"] for item in obs_resp.json()}
        assert hashes == {eng_a.tracker_config_hash, eng_b.tracker_config_hash}
