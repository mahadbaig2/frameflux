"""Persistence, retry and review tests against the local CPU fixture."""
import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from backend.app.api.events import playback_info
from backend.app.database.models import SessionMedia
from backend.app.main import app
from backend.app.streams import session_manager


def test_retry_replay_and_review_after_restart(monkeypatch):
    original = session_manager._write_events
    calls = 0

    async def delayed_commit(managed, events, rgb):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OperationalError("busy", {}, Exception("transient database error"))
        # Replay the first transition within a batch. Earlier inserts must survive.
        await original(managed, [*events, events[0]], rgb)

    monkeypatch.setattr(session_manager, "_write_events", delayed_commit)
    with TestClient(app) as client:
        source = client.get("/api/v1/sources").json()[0]["id"]
        response = client.post(f"/api/v1/sources/{source}/sessions", json={"fps": 5, "threshold": 0.5})
        sid = response.json()["session_id"]
        route = f"/api/v1/sessions/{sid}"
        with client.websocket_connect(route+"/live") as ws:
            assert ws.receive_json()["type"] == "status"
            assert client.post(route+"/media", json={"kind": "demo"}).is_success
            for index in range(5):
                ws.send_json({"position": index/5})
                while True:
                    message = ws.receive_json()
                    assert message.get("state") != "failed"
                    if message["type"] == "prediction":
                        break
            stats = client.get(route).json()["diagnostics"]
            assert stats["completed_frames"] == 5
            assert stats["input_fps"] == 25
            assert stats["persistence_retries"] == 1
            assert stats["lost_events"] == 0
            assert stats["queue_depth"] <= 1
            assert stats["inference_p95_ms"] >= stats["inference_p50_ms"] > 0
            client.delete(route)
        history = f"/api/v1/events?session_id={sid}"
        events = client.get(history).json()
        assert len(events) >= 2
        assert len({e["idempotency_key"] for e in events}) == len(events)
        assert client.get(history+"&limit=1&offset=1").json()[0]["id"] == events[1]["id"]

    with TestClient(app) as restarted:
        reread = restarted.get(history).json()
        assert [e["id"] for e in reread] == [e["id"] for e in events]
        assert restarted.get(history+"&since=2099-01-01T00:00:00Z").json() == []
        detail = restarted.get("/api/v1/events/"+events[0]["id"]).json()
        assert detail["playback"]["url"] == "/demo.mp4"
        assert detail["playback"]["threshold"] == 0.5
        assert detail["config_revision"] >= 1


def test_expiry_missing_and_unrecorded_media(tmp_path, monkeypatch):
    from backend.app.api import sources
    monkeypatch.setattr(sources, "settings", SimpleNamespace(uploads_dir=tmp_path))
    uid = str(uuid4())
    media = SessionMedia(kind="file", upload_id=uid, threshold=0.5, fps=5)
    assert playback_info(media)["status"] == "missing"
    file = tmp_path / f"{uid}.mp4"
    file.touch()
    assert playback_info(media)["status"] == "available"
    media.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert playback_info(media)["status"] == "expired"
    assert "url" not in playback_info(media)
    media.kind = "live"
    assert playback_info(media)["status"] == "not_recorded"
    assert playback_info(None)["status"] == "unknown"


def test_failed_writes_are_bounded(monkeypatch):
    state = SimpleNamespace(persistence_retries=0, lost_events=0, session_id="test")
    messages = []

    async def unavailable(*args):
        raise OperationalError("offline", {}, Exception("db offline"))

    async def report(_, message):
        messages.append(message)

    monkeypatch.setattr(session_manager, "_write_events", unavailable)
    monkeypatch.setattr(session_manager, "_broadcast_health", report)
    asyncio.run(session_manager._persist_events(state, [object(), object()], None))
    assert state.persistence_retries == 2
    assert state.lost_events == 2
    assert len(messages) == 1
