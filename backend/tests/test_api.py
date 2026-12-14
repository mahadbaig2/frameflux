"""Integration tests for FrameFlux Control Plane FastAPI endpoints."""
from __future__ import annotations

import cv2
from fastapi.testclient import TestClient

from backend.app.main import app


def test_health_and_readiness() -> None:
    with TestClient(app) as client:
        r_live = client.get("/api/v1/health/live")
        assert r_live.status_code == 200
        assert r_live.json()["status"] == "alive"

        r_ready = client.get("/api/v1/health/ready")
        assert r_ready.status_code == 200
        assert r_ready.json()["database"] == "connected"
        assert r_ready.json()["mobilenet_ssd"] == "available"


def test_source_lifecycle_and_optimistic_locking() -> None:
    with TestClient(app) as client:
        sources = client.get("/api/v1/sources").json()
        assert len(sources) >= 1

        created = client.post(
            "/api/v1/sources",
            json={"name": "Test Camera", "source_type": "webcam", "config": {"fps": 5}},
        )
        assert created.status_code == 201
        src = created.json()
        assert src["config_revision"] == 1

        # Valid update increments revision
        updated = client.patch(
            f"/api/v1/sources/{src['id']}",
            json={"expected_revision": 1, "config": {"fps": 10}},
        )
        assert updated.status_code == 200
        assert updated.json()["config_revision"] == 2

        # Stale revision returns 409 Conflict
        stale = client.patch(
            f"/api/v1/sources/{src['id']}",
            json={"expected_revision": 1, "config": {"fps": 15}},
        )
        assert stale.status_code == 409

        deleted = client.delete(f"/api/v1/sources/{src['id']}")
        assert deleted.status_code == 204


def test_session_inference_events_search_and_assistant() -> None:
    cap = cv2.VideoCapture("public/demo.mp4")
    ok, bgr = cap.read()
    cap.release()
    assert ok
    ok_enc, buf = cv2.imencode(".jpg", bgr)
    assert ok_enc
    jpg_bytes = buf.tobytes()

    with TestClient(app) as client:
        sources = client.get("/api/v1/sources").json()
        source_id = sources[0]["id"]

        started = client.post(
            f"/api/v1/sources/{source_id}/sessions",
            json={"model_id": "mobilenet-ssd", "threshold": 0.50, "fps": 5.0, "save_evidence": True},
        )
        assert started.status_code == 202
        sid = started.json()["session_id"]

        # Submit two frames (0.0s and 0.2s) to confirm objects
        r1 = client.post(
            f"/api/v1/sessions/{sid}/frame?t=0.0&threshold=0.50&mode=sync",
            content=jpg_bytes,
            headers={"Content-Type": "image/jpeg"},
        )
        assert r1.status_code == 200
        assert r1.json()["prediction"]["model_id"] == "mobilenet-ssd"

        r2 = client.post(
            f"/api/v1/sessions/{sid}/frame?t=0.2&threshold=0.50&mode=sync",
            content=jpg_bytes,
            headers={"Content-Type": "image/jpeg"},
        )
        assert r2.status_code == 200

        # Out-of-order frame returns 409
        r_old = client.post(
            f"/api/v1/sessions/{sid}/frame?t=0.1&threshold=0.50&mode=sync",
            content=jpg_bytes,
            headers={"Content-Type": "image/jpeg"},
        )
        assert r_old.status_code == 409

        # Search and assistant
        r_search = client.post("/api/v1/search", json={"query": "car"})
        assert r_search.status_code == 200

        r_assist_missing = client.post(
            "/api/v1/assistant",
            json={"question": "When was a giraffe visible?"},
        )
        assert r_assist_missing.status_code == 200
        assert "abstained" in r_assist_missing.json()["uncertainty"]

        stopped = client.delete(f"/api/v1/sessions/{sid}")
        assert stopped.status_code == 200


def test_models_pipelines_and_rules_validation() -> None:
    with TestClient(app) as client:
        models = client.get("/api/v1/models").json()
        assert any(m["id"] == "mobilenet-ssd" and m["available"] for m in models)

        pipelines = client.get("/api/v1/pipelines").json()
        assert len(pipelines) >= 1

        bad_rule = client.post(
            "/api/v1/rules",
            json={
                "name": "Bad webhook",
                "event_type": "object_appeared",
                "action_type": "webhook",
                "destination": "ftp://evil.example/hook",
            },
        )
        assert bad_rule.status_code == 422
