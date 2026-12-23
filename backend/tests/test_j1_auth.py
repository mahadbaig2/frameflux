"""J.1 authentication, RBAC, session lifecycle, and camera-scoped access tests."""
from __future__ import annotations

import asyncio
import hashlib
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.websockets import WebSocketDisconnect

from backend.app.auth import (
    check_search_job_access,
    login_rate_limiter,
    resolve_permitted_source_ids,
)
from backend.app.core import settings
from backend.app.database import (
    AuthSession,
    CoverageInterval,
    EventEvidence,
    Recording,
    StreamSession,
    TemporalEvent,
    User,
    VideoSource,
    VisualObservation,
)
from backend.app.database import session as db_session_mod
from backend.app.main import app
from backend.app.streams.worker import session_manager

pytestmark = pytest.mark.real_auth

MARKER_MP4 = Path(".models/warehouse/timestamp_marker.mp4")
DEMO_MP4 = Path("public/demo.mp4")


def _run_async(coro):
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            return runner.run(coro)
    return asyncio.run(coro)


def _setup_isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "j1_isolated.db"
    db_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    rec_dir = tmp_path / "recordings"
    ev_dir = tmp_path / "evidence"
    up_dir = tmp_path / "uploads"
    for d in (rec_dir, ev_dir, up_dir):
        d.mkdir(parents=True, exist_ok=True)

    restore_settings: list[tuple[object, str, object]] = []

    def _set_setting(attr: str, val: object) -> None:
        restore_settings.append((settings, attr, getattr(settings, attr)))
        object.__setattr__(settings, attr, val)

    monkeypatch.setenv("FRAMEFLUX_DATABASE_URL", db_url)
    _set_setting("database_url", db_url)
    _set_setting("recordings_dir", rec_dir)
    _set_setting("recordings_staging_dir", rec_dir / ".staging")
    _set_setting("recordings_quarantine_dir", rec_dir / ".quarantine")
    _set_setting("evidence_dir", ev_dir)
    _set_setting("uploads_dir", up_dir)
    _set_setting("bootstrap_secret", "j1-test-bootstrap-secret-value")
    _set_setting("login_rate_limit_attempts", 3)
    _set_setting("login_rate_limit_window_s", 60)

    test_engine = create_async_engine(db_url, echo=False, future=True)
    test_session_local = async_sessionmaker(bind=test_engine, expire_on_commit=False)
    monkeypatch.setattr(db_session_mod, "engine", test_engine)
    monkeypatch.setattr(db_session_mod, "AsyncSessionLocal", test_session_local)

    import backend.app.api.sessions as sessions_api
    import backend.app.database as db_pkg
    import backend.app.main as main_mod

    monkeypatch.setattr(db_pkg, "engine", test_engine)
    monkeypatch.setattr(db_pkg, "AsyncSessionLocal", test_session_local)
    monkeypatch.setattr(main_mod, "AsyncSessionLocal", test_session_local)
    monkeypatch.setattr(sessions_api, "AsyncSessionLocal", test_session_local)

    async def _get_test_db():
        async with test_session_local() as s:
            yield s

    app.dependency_overrides[db_session_mod.get_db] = _get_test_db
    login_rate_limiter.clear_all()
    return db_path, test_engine, test_session_local, rec_dir, ev_dir, restore_settings


def _seed_two_cameras_and_media(
    test_session_local,
    rec_dir: Path,
    ev_dir: Path,
) -> dict[str, str]:
    fixture_mp4 = MARKER_MP4 if MARKER_MP4.is_file() else DEMO_MP4
    assert fixture_mp4.is_file(), "Fixture MP4 missing"

    cam_a_id = str(uuid4())
    cam_b_id = str(uuid4())
    rec_a_id = str(uuid4())
    rec_b_id = str(uuid4())
    sess_a_id = str(uuid4())
    sess_b_id = str(uuid4())
    ev_a_id = str(uuid4())
    ev_b_id = str(uuid4())
    evid_a_id = str(uuid4())
    evid_b_id = str(uuid4())
    obs_a_id = str(uuid4())
    obs_b_id = str(uuid4())

    rec_a_rel = f"{cam_a_id}/seg_a.mp4"
    rec_b_rel = f"{cam_b_id}/seg_b.mp4"
    (rec_dir / cam_a_id).mkdir(parents=True, exist_ok=True)
    (rec_dir / cam_b_id).mkdir(parents=True, exist_ok=True)
    shutil.copy2(fixture_mp4, rec_dir / rec_a_rel)
    shutil.copy2(fixture_mp4, rec_dir / rec_b_rel)

    img = np.zeros((32, 32, 3), dtype=np.uint8)
    ok_jpg, buf = cv2.imencode(".jpg", img)
    assert ok_jpg
    jpg_bytes = buf.tobytes()
    jpg_sha = hashlib.sha256(jpg_bytes).hexdigest()

    ev_a_rel = "cam_a/keyframe.jpg"
    ev_b_rel = "cam_b/keyframe.jpg"
    crop_a_rel = "crops/obs_a.jpg"
    crop_b_rel = "crops/obs_b.jpg"
    for rel in (ev_a_rel, ev_b_rel, crop_a_rel, crop_b_rel):
        p = ev_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(jpg_bytes)

    t0 = datetime(2026, 12, 21, 10, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(seconds=10)

    async def _seed():
        async with test_session_local() as db:
            db.add_all(
                [
                    VideoSource(
                        id=cam_a_id,
                        owner_id="admin",
                        name="Dock Alpha",
                        source_type="file",
                        uri=None,
                        status="idle",
                    ),
                    VideoSource(
                        id=cam_b_id,
                        owner_id="admin",
                        name="Dock Bravo",
                        source_type="file",
                        uri=None,
                        status="idle",
                    ),
                    Recording(
                        id=rec_a_id,
                        source_id=cam_a_id,
                        epoch_id="epoch-a",
                        storage_key=rec_a_rel,
                        capture_start=t0,
                        capture_end=t1,
                        origin_pts_us=0,
                        duration_us=10_000_000,
                        byte_size=(rec_dir / rec_a_rel).stat().st_size,
                        sha256="a" * 64,
                        status="ready",
                    ),
                    Recording(
                        id=rec_b_id,
                        source_id=cam_b_id,
                        epoch_id="epoch-b",
                        storage_key=rec_b_rel,
                        capture_start=t0,
                        capture_end=t1,
                        origin_pts_us=0,
                        duration_us=10_000_000,
                        byte_size=(rec_dir / rec_b_rel).stat().st_size,
                        sha256="b" * 64,
                        status="ready",
                    ),
                    CoverageInterval(
                        source_id=cam_a_id,
                        epoch_id="epoch-a",
                        kind="recorded",
                        start_at=t0,
                        end_at=t1,
                        status="available",
                        recording_id=rec_a_id,
                        canonical_key=f"rec:{rec_a_id}",
                    ),
                    CoverageInterval(
                        source_id=cam_b_id,
                        epoch_id="epoch-b",
                        kind="recorded",
                        start_at=t0,
                        end_at=t1,
                        status="available",
                        recording_id=rec_b_id,
                        canonical_key=f"rec:{rec_b_id}",
                    ),
                    StreamSession(id=sess_a_id, source_id=cam_a_id, status="stopped"),
                    StreamSession(id=sess_b_id, source_id=cam_b_id, status="stopped"),
                    TemporalEvent(
                        id=ev_a_id,
                        stream_id=cam_a_id,
                        session_id=sess_a_id,
                        source_name="Dock Alpha",
                        event_type="object_entered_zone",
                        object_class="forklift",
                        confirmation_us=1_000_000,
                        idempotency_key=f"key-{ev_a_id}",
                    ),
                    TemporalEvent(
                        id=ev_b_id,
                        stream_id=cam_b_id,
                        session_id=sess_b_id,
                        source_name="Dock Bravo",
                        event_type="object_entered_zone",
                        object_class="pallet",
                        confirmation_us=2_000_000,
                        idempotency_key=f"key-{ev_b_id}",
                    ),
                    EventEvidence(
                        id=evid_a_id,
                        event_id=ev_a_id,
                        kind="keyframe",
                        status="ready",
                        storage_key=ev_a_rel,
                        sha256=jpg_sha,
                        size_bytes=len(jpg_bytes),
                        width=32,
                        height=32,
                        caption="forklift on dock alpha",
                    ),
                    EventEvidence(
                        id=evid_b_id,
                        event_id=ev_b_id,
                        kind="keyframe",
                        status="ready",
                        storage_key=ev_b_rel,
                        sha256=jpg_sha,
                        size_bytes=len(jpg_bytes),
                        width=32,
                        height=32,
                        caption="pallet on dock bravo",
                    ),
                    VisualObservation(
                        id=obs_a_id,
                        observation_key=f"obs-{obs_a_id}",
                        recording_id=rec_a_id,
                        source_id=cam_a_id,
                        epoch_id="epoch-a",
                        kind="crop",
                        selection_reason="track_sample",
                        offset_us=1_000_000,
                        capture_at=t0 + timedelta(seconds=1),
                        clock_quality="receiver_estimate",
                        object_class="forklift",
                        confidence=0.9,
                        frame_width=640,
                        frame_height=480,
                        crop_key=crop_a_rel,
                        crop_sha256=jpg_sha,
                        model_id="mobilenet-ssd",
                        model_version="1",
                    ),
                    VisualObservation(
                        id=obs_b_id,
                        observation_key=f"obs-{obs_b_id}",
                        recording_id=rec_b_id,
                        source_id=cam_b_id,
                        epoch_id="epoch-b",
                        kind="crop",
                        selection_reason="track_sample",
                        offset_us=2_000_000,
                        capture_at=t0 + timedelta(seconds=2),
                        clock_quality="receiver_estimate",
                        object_class="pallet",
                        confidence=0.9,
                        frame_width=640,
                        frame_height=480,
                        crop_key=crop_b_rel,
                        crop_sha256=jpg_sha,
                        model_id="mobilenet-ssd",
                        model_version="1",
                    ),
                ]
            )
            await db.commit()

    _run_async(_seed())
    return {
        "cam_a_id": cam_a_id,
        "cam_b_id": cam_b_id,
        "rec_a_id": rec_a_id,
        "rec_b_id": rec_b_id,
        "sess_a_id": sess_a_id,
        "sess_b_id": sess_b_id,
        "ev_a_id": ev_a_id,
        "ev_b_id": ev_b_id,
        "evid_a_id": evid_a_id,
        "evid_b_id": evid_b_id,
        "obs_a_id": obs_a_id,
        "obs_b_id": obs_b_id,
        "t0_iso": t0.isoformat(),
        "t1_iso": t1.isoformat(),
    }


def test_j1_bootstrap_login_csrf_rate_limit_and_camera_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path, test_engine, test_session_local, rec_dir, ev_dir, restore_settings = _setup_isolated_env(
        tmp_path, monkeypatch
    )
    try:
        # Run Alembic migrations cleanly on the separate test database
        alembic_cfg = Config("alembic.ini")
        alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
        command.upgrade(alembic_cfg, "head")

        ids = _seed_two_cameras_and_media(test_session_local, rec_dir, ev_dir)

        with TestClient(app) as client:
            # 1. Public health endpoints stay accessible; protected endpoints deny anonymous
            assert client.get("/api/v1/health/live").status_code == 200
            assert client.get("/api/v1/health/ready").status_code == 200
            assert client.get("/api/v1/sources").status_code == 401
            assert client.get("/api/v1/metrics").status_code == 401
            assert client.get(f"/api/v1/recordings/{ids['rec_a_id']}/playback").status_code == 401

            # 2. Bootstrap rejects wrong secret, succeeds once with valid secret, rejects repeat
            bad_boot = client.post(
                "/api/v1/auth/bootstrap",
                json={"username": "rootadmin", "password": "StrongAdminPassword123!"},
                headers={"X-Bootstrap-Secret": "wrong-secret"},
            )
            assert bad_boot.status_code == 403

            good_boot = client.post(
                "/api/v1/auth/bootstrap",
                json={"username": "rootadmin", "password": "StrongAdminPassword123!"},
                headers={"X-Bootstrap-Secret": "j1-test-bootstrap-secret-value"},
            )
            assert good_boot.status_code == 201
            assert "password_hash" not in good_boot.json()

            repeat_boot = client.post(
                "/api/v1/auth/bootstrap",
                json={"username": "rootadmin2", "password": "StrongAdminPassword123!"},
                headers={"X-Bootstrap-Secret": "j1-test-bootstrap-secret-value"},
            )
            assert repeat_boot.status_code == 409

            # 3. Login rate limiting after 3 failed attempts
            for _ in range(3):
                r_fail = client.post(
                    "/api/v1/auth/login",
                    json={"username": "rootadmin", "password": "WrongPassword123!"},
                )
                assert r_fail.status_code == 401
            r_blocked = client.post(
                "/api/v1/auth/login",
                json={"username": "rootadmin", "password": "StrongAdminPassword123!"},
            )
            assert r_blocked.status_code == 429
            login_rate_limiter.clear_all()

            # 4. Admin login via cookie + CSRF enforcement on state-changing cookie requests
            r_login = client.post(
                "/api/v1/auth/login",
                json={"username": "rootadmin", "password": "StrongAdminPassword123!"},
            )
            assert r_login.status_code == 200
            admin_token = r_login.json()["access_token"]
            admin_csrf = r_login.json()["csrf_token"]
            assert admin_token not in str(r_login.json()["user"])

            # Cookie auth without CSRF header fails with 403
            no_csrf = client.post(
                "/api/v1/auth/users",
                json={
                    "username": "op_cam_a",
                    "password": "OperatorPassword123!",
                    "role": "operator",
                    "permitted_source_ids": [ids["cam_a_id"]],
                },
            )
            assert no_csrf.status_code == 403

            # Create operator (Camera A only) and investigator (Camera B only) with CSRF header
            op_res = client.post(
                "/api/v1/auth/users",
                json={
                    "username": "op_cam_a",
                    "password": "OperatorPassword123!",
                    "role": "operator",
                    "permitted_source_ids": [ids["cam_a_id"]],
                },
                headers={"X-CSRF-Token": admin_csrf},
            )
            assert op_res.status_code == 201
            op_user_id = op_res.json()["id"]

            inv_res = client.post(
                "/api/v1/auth/users",
                json={
                    "username": "inv_cam_b",
                    "password": "InvestigatorPassword123!",
                    "role": "investigator",
                    "permitted_source_ids": [ids["cam_b_id"]],
                },
                headers={"X-CSRF-Token": admin_csrf},
            )
            assert inv_res.status_code == 201
            inv_user_id = inv_res.json()["id"]

            # Admin can access metrics & both cameras
            assert client.get("/api/v1/metrics").status_code == 200
            assert len(client.get("/api/v1/sources").json()) == 2

        # 5. Operator A (Bearer auth in separate client): permitted Camera A, denied Camera B
        with TestClient(app) as op_client:
            op_login = op_client.post(
                "/api/v1/auth/login",
                json={"username": "op_cam_a", "password": "OperatorPassword123!"},
            )
            assert op_login.status_code == 200
            op_headers = {"Authorization": f"Bearer {op_login.json()['access_token']}"}
            op_client.cookies.clear()

            # Role checks: operator cannot access admin metrics, delete sources, or create users
            assert op_client.get("/api/v1/metrics", headers=op_headers).status_code == 403
            assert op_client.get("/api/v1/metrics/prometheus", headers=op_headers).status_code == 403
            assert op_client.delete(f"/api/v1/sources/{ids['cam_a_id']}", headers=op_headers).status_code == 403

            # Source metadata & list filtering
            src_list = op_client.get("/api/v1/sources", headers=op_headers).json()
            assert [s["id"] for s in src_list] == [ids["cam_a_id"]]
            assert op_client.get(f"/api/v1/sources/{ids['cam_a_id']}", headers=op_headers).status_code == 200
            assert op_client.get(f"/api/v1/sources/{ids['cam_b_id']}", headers=op_headers).status_code == 403

            # Coverage & recordings list
            cov_params = {"start": ids["t0_iso"], "end": ids["t1_iso"]}
            assert op_client.get(f"/api/v1/sources/{ids['cam_a_id']}/coverage", params=cov_params, headers=op_headers).status_code == 200
            assert op_client.get(f"/api/v1/sources/{ids['cam_b_id']}/coverage", params=cov_params, headers=op_headers).status_code == 403
            assert op_client.get(f"/api/v1/sources/{ids['cam_a_id']}/recordings", headers=op_headers).status_code == 200
            assert op_client.get(f"/api/v1/sources/{ids['cam_b_id']}/recordings", headers=op_headers).status_code == 403

            # Archive playback & HTTP Range requests
            r_play_a = op_client.get(
                f"/api/v1/recordings/{ids['rec_a_id']}/playback",
                headers={**op_headers, "Range": "bytes=0-1023"},
            )
            assert r_play_a.status_code == 206
            assert r_play_a.headers["content-range"].startswith("bytes 0-1023/")
            r_play_b = op_client.get(
                f"/api/v1/recordings/{ids['rec_b_id']}/playback",
                headers={**op_headers, "Range": "bytes=0-1023"},
            )
            assert r_play_b.status_code == 403

            # Frame extraction & observation crops
            assert op_client.get(f"/api/v1/recordings/{ids['rec_a_id']}/frame?offset_us=0", headers=op_headers).status_code == 200
            assert op_client.get(f"/api/v1/recordings/{ids['rec_b_id']}/frame?offset_us=0", headers=op_headers).status_code == 403
            assert op_client.get(f"/api/v1/recordings/{ids['rec_a_id']}/observations", headers=op_headers).status_code == 200
            assert op_client.get(f"/api/v1/recordings/{ids['rec_b_id']}/observations", headers=op_headers).status_code == 403
            assert op_client.get(f"/api/v1/observations/{ids['obs_a_id']}/crop", headers=op_headers).status_code == 200
            assert op_client.get(f"/api/v1/observations/{ids['obs_b_id']}/crop", headers=op_headers).status_code == 403

            # Events, evidence files, and legacy search
            ev_list = op_client.get("/api/v1/events", headers=op_headers).json()
            assert [e["id"] for e in ev_list] == [ids["ev_a_id"]]
            assert op_client.get(f"/api/v1/events/{ids['ev_a_id']}", headers=op_headers).status_code == 200
            assert op_client.get(f"/api/v1/events/{ids['ev_b_id']}", headers=op_headers).status_code == 403

            evid_list = op_client.get("/api/v1/evidence", headers=op_headers).json()
            assert [e["id"] for e in evid_list] == [ids["evid_a_id"]]
            assert op_client.get(f"/api/v1/evidence/{ids['evid_a_id']}/file", headers=op_headers).status_code == 200
            assert op_client.get(f"/api/v1/evidence/{ids['evid_b_id']}/file", headers=op_headers).status_code == 403

            search_res = op_client.post("/api/v1/search", json={"query": "pallet"}, headers=op_headers)
            assert search_res.status_code == 200
            assert search_res.json()["count"] == 0  # Camera B's pallet event is invisible to Operator A

            # Realtime WebSocket & LiveKit grant scoped to Camera A vs B
            s_a = op_client.post(f"/api/v1/sources/{ids['cam_a_id']}/sessions", json={}, headers=op_headers)
            assert s_a.status_code == 202
            live_sid = s_a.json()["session_id"]
            assert op_client.post(f"/api/v1/sources/{ids['cam_b_id']}/sessions", json={}, headers=op_headers).status_code == 403
            assert op_client.post(f"/api/v1/sessions/{live_sid}/grant", headers=op_headers).status_code == 200

            # Investigator B cannot start sessions or connect to Operator A's live WebSocket
            inv_login = op_client.post(
                "/api/v1/auth/login",
                json={"username": "inv_cam_b", "password": "InvestigatorPassword123!"},
            )
            inv_headers = {"Authorization": f"Bearer {inv_login.json()['access_token']}"}
            op_client.cookies.clear()

            assert op_client.post(f"/api/v1/sources/{ids['cam_b_id']}/sessions", json={}, headers=inv_headers).status_code == 403
            assert op_client.post(f"/api/v1/sessions/{live_sid}/grant", headers=inv_headers).status_code == 403
            assert op_client.post(f"/api/v1/sessions/{live_sid}/grant").status_code == 401
            assert op_client.get(f"/api/v1/evidence/{ids['evid_b_id']}/file", headers=inv_headers).status_code == 200
            assert op_client.get(f"/api/v1/evidence/{ids['evid_a_id']}/file", headers=inv_headers).status_code == 403

            with op_client.websocket_connect(f"/api/v1/sessions/{live_sid}/live", headers=op_headers) as ws:
                msg = ws.receive_json()
                assert msg["type"] == "status"
                assert msg["stream_id"] == ids["cam_a_id"]

                with pytest.raises(WebSocketDisconnect) as ws_anon_exc:
                    with op_client.websocket_connect(f"/api/v1/sessions/{live_sid}/live"):
                        pass
                assert ws_anon_exc.value.code == 4401

                with pytest.raises(WebSocketDisconnect) as ws_exc:
                    with op_client.websocket_connect(f"/api/v1/sessions/{live_sid}/live", headers=inv_headers):
                        pass
                assert ws_exc.value.code == 4403

            # Stop live session before cleanup
            op_client.delete(f"/api/v1/sessions/{live_sid}", headers=op_headers)

            # 6. Permission revocation takes effect immediately on active session
            admin_headers = {"Authorization": f"Bearer {admin_token}"}
            rev_perm = op_client.delete(
                f"/api/v1/auth/users/{op_user_id}/permissions/{ids['cam_a_id']}",
                headers=admin_headers,
            )
            assert rev_perm.status_code == 204
            assert op_client.get(f"/api/v1/sources/{ids['cam_a_id']}", headers=op_headers).status_code == 403
            assert op_client.get(f"/api/v1/recordings/{ids['rec_a_id']}/playback", headers=op_headers).status_code == 403
            assert op_client.get(f"/api/v1/evidence/{ids['evid_a_id']}/file", headers=op_headers).status_code == 403

            # 7. F.1 / F.4 scope & search-job permission contract check after revocation
            async def _check_f1_f4():
                async with test_session_local() as db:
                    op_user = await db.get(User, op_user_id)
                    assert op_user is not None
                    from backend.app.auth import Principal

                    op_principal = Principal(
                        user_id=op_user.id,
                        username=op_user.username,
                        role="operator",
                        permitted_source_ids=frozenset([ids["cam_a_id"]]),
                    )
                    scope = await resolve_permitted_source_ids(
                        db, op_principal, [ids["cam_a_id"], ids["cam_b_id"]]
                    )
                    assert scope.authorized_source_ids == []
                    assert scope.denied_source_ids == [ids["cam_a_id"], ids["cam_b_id"]]

                    allowed, revoked = await check_search_job_access(
                        db,
                        op_principal,
                        job_owner_id=op_user_id,
                        pinned_source_ids=[ids["cam_a_id"]],
                    )
                    assert allowed is False
                    assert revoked == [ids["cam_a_id"]]

            _run_async(_check_f1_f4())

            # 8. Logout invalidates token immediately
            assert op_client.post("/api/v1/auth/logout", headers=op_headers).status_code == 200
            assert op_client.get("/api/v1/auth/me", headers=op_headers).status_code == 401
            assert op_client.get("/api/v1/sources", headers=op_headers).status_code == 401

            # 9. Expired session is rejected
            inv_sess_login = op_client.post(
                "/api/v1/auth/login",
                json={"username": "inv_cam_b", "password": "InvestigatorPassword123!"},
            )
            exp_headers = {"Authorization": f"Bearer {inv_sess_login.json()['access_token']}"}
            op_client.cookies.clear()

            async def _expire_sessions():
                async with test_session_local() as db:
                    await db.execute(
                        update(AuthSession)
                        .where(AuthSession.user_id == inv_user_id)
                        .values(expires_at=datetime.now(UTC) - timedelta(seconds=5))
                    )
                    await db.commit()

            _run_async(_expire_sessions())
            assert op_client.get("/api/v1/auth/me", headers=exp_headers).status_code == 401
            assert op_client.get(f"/api/v1/sources/{ids['cam_b_id']}", headers=exp_headers).status_code == 401

            # 10. Audit logs contain actor/action/outcome and never secrets or raw passwords
            audits = op_client.get("/api/v1/auth/audit-logs", headers=admin_headers).json()
            assert len(audits) >= 5
            serialized = str(audits)
            assert "StrongAdminPassword123!" not in serialized
            assert "OperatorPassword123!" not in serialized
            assert admin_token not in serialized
    finally:
        _run_async(session_manager.shutdown_all())
        app.dependency_overrides.clear()
        _run_async(test_engine.dispose())
        for obj, attr, prev in reversed(restore_settings):
            object.__setattr__(obj, attr, prev)


def test_j1_websocket_active_revocation_and_multi_viewer_continuity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path, test_engine, test_session_local, rec_dir, ev_dir, restore_settings = _setup_isolated_env(
        tmp_path, monkeypatch
    )
    restore_settings.append((settings, "ws_reauth_interval_s", settings.ws_reauth_interval_s))
    object.__setattr__(settings, "ws_reauth_interval_s", 0.1)

    try:
        alembic_cfg = Config("alembic.ini")
        alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
        command.upgrade(alembic_cfg, "head")

        ids = _seed_two_cameras_and_media(test_session_local, rec_dir, ev_dir)

        with TestClient(app) as client:
            assert (
                client.post(
                    "/api/v1/auth/bootstrap",
                    json={"username": "wsadmin", "password": "StrongAdminPassword123!"},
                    headers={"X-Bootstrap-Secret": "j1-test-bootstrap-secret-value"},
                ).status_code
                == 201
            )
            admin_token = client.post(
                "/api/v1/auth/login",
                json={"username": "wsadmin", "password": "StrongAdminPassword123!"},
            ).json()["access_token"]
            admin_headers = {"Authorization": f"Bearer {admin_token}"}
            client.cookies.clear()

            op1_res = client.post(
                "/api/v1/auth/users",
                json={
                    "username": "ws_op1",
                    "password": "OperatorPassword123!",
                    "role": "operator",
                    "permitted_source_ids": [ids["cam_a_id"]],
                },
                headers=admin_headers,
            )
            assert op1_res.status_code == 201
            op1_id = op1_res.json()["id"]

            op2_res = client.post(
                "/api/v1/auth/users",
                json={
                    "username": "ws_op2",
                    "password": "OperatorPassword123!",
                    "role": "operator",
                    "permitted_source_ids": [ids["cam_a_id"]],
                },
                headers=admin_headers,
            )
            assert op2_res.status_code == 201
            op2_id = op2_res.json()["id"]

            op1_token = client.post(
                "/api/v1/auth/login",
                json={"username": "ws_op1", "password": "OperatorPassword123!"},
            ).json()["access_token"]
            op2_token = client.post(
                "/api/v1/auth/login",
                json={"username": "ws_op2", "password": "OperatorPassword123!"},
            ).json()["access_token"]
            client.cookies.clear()

            op1_headers = {"Authorization": f"Bearer {op1_token}"}
            op2_headers = {"Authorization": f"Bearer {op2_token}"}

            # Unauthenticated WS to nonexistent session returns 4401 (does not leak 4404)
            with pytest.raises(WebSocketDisconnect) as missing_anon_exc:
                with client.websocket_connect("/api/v1/sessions/00000000-0000-0000-0000-000000000000/live"):
                    pass
            assert missing_anon_exc.value.code == 4401

            # Authenticated WS to nonexistent session returns 4404
            with pytest.raises(WebSocketDisconnect) as missing_auth_exc:
                with client.websocket_connect(
                    "/api/v1/sessions/00000000-0000-0000-0000-000000000000/live",
                    headers=admin_headers,
                ):
                    pass
            assert missing_auth_exc.value.code == 4404

            # Start session on Camera A
            s_a = client.post(f"/api/v1/sources/{ids['cam_a_id']}/sessions", json={}, headers=admin_headers)
            assert s_a.status_code == 202
            sid = s_a.json()["session_id"]

            with client.websocket_connect(f"/api/v1/sessions/{sid}/live", headers=admin_headers) as ws_admin:
                assert ws_admin.receive_json()["type"] == "status"

                # 1) Camera permission revocation during active subscription closes op1 with 4403
                with client.websocket_connect(f"/api/v1/sessions/{sid}/live", headers=op1_headers) as ws_op1:
                    assert ws_op1.receive_json()["type"] == "status"
                    assert (
                        client.delete(
                            f"/api/v1/auth/users/{op1_id}/permissions/{ids['cam_a_id']}",
                            headers=admin_headers,
                        ).status_code
                        == 204
                    )
                    with pytest.raises(WebSocketDisconnect) as rev_perm_exc:
                        ws_op1.receive_text()
                    assert rev_perm_exc.value.code == 4403

                # Admin viewer remains connected and healthy
                ws_admin.send_text("ping")
                assert ws_admin.receive_json()["type"] == "heartbeat"

                # 2) Session revocation during active subscription closes op2 with 4401
                with client.websocket_connect(f"/api/v1/sessions/{sid}/live", headers=op2_headers) as ws_op2:
                    assert ws_op2.receive_json()["type"] == "status"
                    assert (
                        client.post(
                            f"/api/v1/auth/users/{op2_id}/revoke-sessions",
                            headers=admin_headers,
                        ).status_code
                        == 200
                    )
                    with pytest.raises(WebSocketDisconnect) as rev_sess_exc:
                        ws_op2.receive_text()
                    assert rev_sess_exc.value.code == 4401

                # Admin viewer STILL remains connected and healthy
                ws_admin.send_text("ping")
                assert ws_admin.receive_json()["type"] == "heartbeat"

            client.delete(f"/api/v1/sessions/{sid}", headers=admin_headers)
    finally:
        _run_async(session_manager.shutdown_all())
        app.dependency_overrides.clear()
        _run_async(test_engine.dispose())
        for obj, attr, prev in reversed(restore_settings):
            object.__setattr__(obj, attr, prev)
