"""Native video and worker lifecycle regression tests."""
from types import SimpleNamespace

import av
import numpy as np
from fastapi.testclient import TestClient
from livekit import rtc

from backend.app.main import app
from backend.app.streams import session_manager
from backend.app.streams.native import upright


def test_asymmetric_rgb_rotation():
    rgb = np.zeros((2, 4, 3), dtype=np.uint8)
    rgb[0, 0], rgb[1, 3] = [255, 0, 0], [0, 0, 255]
    frame = rtc.VideoFrame(4, 2, rtc.VideoBufferType.RGB24, rgb.tobytes())
    for turn in range(4):
        converted = upright(SimpleNamespace(frame=frame, rotation=turn))
        np.testing.assert_array_equal(converted, np.rot90(rgb, -turn))


def test_crashed_child_and_duplicate_start():
    with TestClient(app) as client:
        source = client.get("/api/v1/sources").json()[0]["id"]
        start = f"/api/v1/sources/{source}/sessions"
        sid = client.post(start, json={}).json()["session_id"]
        assert client.post(start, json={}).status_code == 409
        process = session_manager.get(sid).engine.process
        process.kill()
        process.join(timeout=3)
        assert client.get("/api/v1/health/live").status_code == 200
        assert client.delete(f"/api/v1/sessions/{sid}").is_success
        assert client.get(f"/api/v1/sessions/{sid}").json()["status"] == "interrupted"
        replacement = client.post(start, json={"predecessor_id": sid}).json()["session_id"]
        assert replacement != sid
        assert client.delete(f"/api/v1/sessions/{replacement}").is_success


def test_invalid_file_is_rejected():
    with TestClient(app) as client:
        result = client.post("/api/v1/uploads", files={"file": ("invalid.mp4", b"invalid", "video/mp4")})
        assert result.status_code == 422

def test_uploaded_video_ranges_and_decoder(tmp_path, monkeypatch):
    from backend.app.api import sources

    file = tmp_path / "fixture.mp4"
    with av.open("public/demo.mp4") as source, av.open(str(file), "w") as output:
        stream = output.add_stream_from_template(source.streams.video[0])
        for i, packet in enumerate(source.demux(video=0)):
            if i >= 75:
                break
            if packet.dts is not None:
                packet.stream = stream
                output.mux(packet)
    monkeypatch.setattr(sources, "settings", SimpleNamespace(uploads_dir=tmp_path, max_upload_bytes=10_000_000))
    with TestClient(app) as client:
        upload = client.post("/api/v1/uploads", files={"file": ("clip.mp4", file.read_bytes(), "video/mp4")})
        assert upload.status_code == 201, upload.text
        uid = upload.json()["upload_id"]
        part = client.get(f"/api/v1/uploads/{uid}", headers={"Range": "bytes=0-31"})
        assert part.status_code == 206 and part.content == file.read_bytes()[:32]
        source_id = client.get("/api/v1/sources").json()[0]["id"]
        sid = client.post(f"/api/v1/sources/{source_id}/sessions", json={}).json()["session_id"]
        url = f"/api/v1/sessions/{sid}"
        with client.websocket_connect(url+"/live") as ws:
            assert ws.receive_json()["type"] == "status"
            assert client.post(url+"/media", json={"kind": "file", "upload_id": uid}).is_success
            ws.send_json({"position": 0.4})
            prediction = ws.receive_json()
            assert prediction["source_us"] == 400000
            assert prediction["type"] == "prediction"
