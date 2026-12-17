"""Contract and real-service integration tests for RoboflowInferenceAdapter (C.2)."""
from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from uuid import uuid4

import cv2
import numpy as np
import pytest

from vision.detection import (
    DetectorError,
    InvalidOutputError,
    MissingArtifactError,
    ModelSpecification,
    RoboflowInferenceAdapter,
    create_detector,
)
from vision.engine import VisionEngine
from vision.processing import FrameInput, bgr_to_rgb, rotate_frame


def _make_frame(width: int = 100, height: int = 80, rotation_deg: int = 0) -> FrameInput:
    rgb = np.zeros((height, width, 3), dtype=np.uint8)
    return FrameInput(
        rgb=rgb,
        width=width,
        height=height,
        frame_id=1,
        source_us=0,
        session_id=uuid4(),
        stream_id=uuid4(),
        rotation_applied_deg=rotation_deg,  # type: ignore[arg-type]
    )


class _StubServer:
    """Minimal loopback HTTP server for deterministic adapter contract tests."""

    def __init__(self, handler_cls: type[BaseHTTPRequestHandler]) -> None:
        self._server = HTTPServer(("127.0.0.1", 0), handler_cls)
        self.port = self._server.server_port
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> _StubServer:
        self._thread.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self._server.shutdown()
        self._server.server_close()


def _make_handler(
    *,
    infer_status: int = 200,
    infer_body: Any = None,
    info_status: int = 200,
    redirect_to: str | None = None,
    delay_s: float = 0.0,
    raw_text: str | None = None,
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            if redirect_to:
                self.send_response(302)
                self.send_header("Location", redirect_to)
                self.end_headers()
                return
            self.send_response(info_status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"name": "Roboflow Inference Server", "version": "1.10.2"}).encode())

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            if delay_s > 0:
                time.sleep(delay_s)
            if redirect_to:
                self.send_response(302)
                self.send_header("Location", redirect_to)
                self.end_headers()
                return
            self.send_response(infer_status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if raw_text is not None:
                self.wfile.write(raw_text.encode())
            else:
                self.wfile.write(json.dumps(infer_body).encode())

    return Handler


def test_valid_center_conversion_clipping_and_taxonomy():
    body = {
        "time": 0.125,
        "resolved_model": {
            "model_id": "coco/38",
            "model_package_id": "5362b72bfb9f01d2e0b8cba2048d932c",
        },
        "image": {"width": 100, "height": 80},
        "predictions": [
            {"x": 50.0, "y": 40.0, "width": 20.0, "height": 10.0, "confidence": 0.9, "class": "person", "class_id": 0},
            {"x": 95.0, "y": 75.0, "width": 20.0, "height": 20.0, "confidence": 0.8, "class": "refrigerator", "class_id": 82},
            {"x": 10.0, "y": 10.0, "width": 0.0, "height": 10.0, "confidence": 0.7, "class": "truck", "class_id": 7},
        ],
    }
    with _StubServer(_make_handler(infer_body=body)) as srv:
        adapter = create_detector(
            ModelSpecification(
                model_id="roboflow:rfdetr-nano",
                confidence_floor=0.25,
                extra={"endpoint": srv.url, "timeout_s": 2.0},
            )
        )
        try:
            res = adapter.predict(_make_frame(100, 80))
            assert res.model_id == "roboflow:rfdetr-nano"
            assert res.model_version == "roboflow-1.10.2:coco/38:5362b72bfb9f"
            assert adapter.last_server_ms == pytest.approx(125.0)
            assert res.labels == ["person", "unknown"]
            assert res.class_ids.tolist() == [6, 10]
            assert res.invalid_box_count == 1
            np.testing.assert_allclose(res.xyxy_px[0], [40.0, 35.0, 60.0, 45.0])
            np.testing.assert_allclose(res.xyxy_px[1], [85.0, 65.0, 100.0, 80.0])
        finally:
            adapter.close()


def test_resize_and_rotation_coordinate_mapping():
    # Server reports 200x160 while FrameInput is rotated 90 deg to upright 100x80.
    rotated = rotate_frame(np.zeros((80, 100, 3), dtype=np.uint8), 90)
    frame = FrameInput(
        rgb=rotated,
        width=rotated.shape[1],
        height=rotated.shape[0],
        frame_id=2,
        source_us=200_000,
        session_id=uuid4(),
        stream_id=uuid4(),
        rotation_applied_deg=90,
    )
    body = {
        "time": 0.05,
        "image": {"width": 160, "height": 200},
        "predictions": [
            {"x": 80.0, "y": 100.0, "width": 40.0, "height": 40.0, "confidence": 0.85, "class": "truck"},
        ],
    }
    with _StubServer(_make_handler(infer_body=body)) as srv:
        adapter = RoboflowInferenceAdapter()
        adapter.load(ModelSpecification("roboflow:rfdetr-nano", extra={"endpoint": srv.url}))
        try:
            res = adapter.predict(frame)
            assert res.labels == ["truck"]
            assert res.class_ids.tolist() == [7]
            np.testing.assert_allclose(res.xyxy_px[0], [30.0, 40.0, 50.0, 60.0])
        finally:
            adapter.close()


def test_empty_predictions():
    body = {"time": 0.04, "image": {"width": 100, "height": 80}, "predictions": []}
    with _StubServer(_make_handler(infer_body=body)) as srv:
        adapter = RoboflowInferenceAdapter()
        adapter.load(ModelSpecification("roboflow:rfdetr-nano", extra={"endpoint": srv.url}))
        try:
            res = adapter.predict(_make_frame(100, 80))
            assert len(res.xyxy_px) == 0
            assert res.labels == []
            assert res.invalid_box_count == 0
        finally:
            adapter.close()


@pytest.mark.parametrize(
    ("body", "raw_text"),
    [
        (["not-a-dict"], None),
        ({"image": {"width": 100, "height": 80}}, None),
        ({"image": {"width": 0, "height": 80}, "predictions": []}, None),
        ({"image": {"width": 100, "height": 80}, "predictions": [{"x": 1, "y": 2}]}, None),
        (
            {
                "image": {"width": 100, "height": 80},
                "predictions": [{"x": 10, "y": 10, "width": 5, "height": 5, "confidence": 1.5, "class": "person"}],
            },
            None,
        ),
        (None, "{not-valid-json"),
    ],
)
def test_malformed_responses_raise_invalid_output(body: Any, raw_text: str | None):
    with _StubServer(_make_handler(infer_body=body, raw_text=raw_text)) as srv:
        adapter = RoboflowInferenceAdapter()
        adapter.load(ModelSpecification("roboflow:rfdetr-nano", extra={"endpoint": srv.url}))
        try:
            with pytest.raises(InvalidOutputError):
                adapter.predict(_make_frame(100, 80))
        finally:
            adapter.close()


def test_security_redirects_unavailable_and_timeout(monkeypatch: pytest.MonkeyPatch):
    # Reject external and credentialed URLs.
    with pytest.raises(DetectorError, match="loopback"):
        create_detector(ModelSpecification("roboflow:rfdetr-nano", extra={"endpoint": "https://detect.roboflow.com"}))
    with pytest.raises(DetectorError, match="credentials"):
        create_detector(ModelSpecification("roboflow:rfdetr-nano", extra={"endpoint": "http://user:pw@127.0.0.1:9001"}))

    # Reject redirects on /info and /infer/object_detection.
    with _StubServer(_make_handler(redirect_to="https://example.com")) as srv:
        with pytest.raises(MissingArtifactError, match="redirect"):
            create_detector(ModelSpecification("roboflow:rfdetr-nano", extra={"endpoint": srv.url}))

    # Unavailable server + secret redaction.
    monkeypatch.setenv("ROBOFLOW_API_KEY", "rf_super_secret_token_123")
    with pytest.raises(MissingArtifactError) as exc_info:
        create_detector(ModelSpecification("roboflow:rfdetr-nano", extra={"endpoint": "http://127.0.0.1:1", "timeout_s": 0.5}))
    assert "rf_super_secret_token_123" not in str(exc_info.value)

    # Timeout enforcement.
    with _StubServer(_make_handler(infer_body={"image": {"width": 100, "height": 80}, "predictions": []}, delay_s=0.4)) as srv:
        adapter = RoboflowInferenceAdapter()
        adapter.load(ModelSpecification("roboflow:rfdetr-nano", extra={"endpoint": srv.url, "timeout_s": 0.05}))
        try:
            with pytest.raises(DetectorError, match="timed out"):
                adapter.predict(_make_frame(100, 80))
        finally:
            adapter.close()


def test_real_service_end_to_end_with_engine_and_tracker():
    endpoint = os.getenv("FRAMEFLUX_ROBOFLOW_TEST_ENDPOINT", "").strip()
    if not endpoint:
        pytest.skip("Set FRAMEFLUX_ROBOFLOW_TEST_ENDPOINT to run live Roboflow Inference integration test")

    pos_path = Path("tests/fixtures/warehouse/real_cam026_f1218.jpg")
    empty_path = Path("tests/fixtures/warehouse/synthetic_marker_f0.jpg")
    pos_rgb = bgr_to_rgb(cv2.imread(str(pos_path)))
    empty_rgb = bgr_to_rgb(cv2.imread(str(empty_path)))

    adapter = create_detector(
        ModelSpecification(
            model_id="roboflow:rfdetr-nano",
            confidence_floor=0.25,
            extra={"endpoint": endpoint, "timeout_s": 30.0},
        )
    )
    try:
        engine = VisionEngine(
            stream_id=uuid4(),
            session_id=uuid4(),
            detector=adapter,
            display_threshold=0.25,
            enable_tracking=True,
        )
        pos_frame = FrameInput(
            rgb=pos_rgb,
            width=pos_rgb.shape[1],
            height=pos_rgb.shape[0],
            frame_id=1,
            source_us=0,
            session_id=engine.session_id,
            stream_id=engine.stream_id,
        )
        res_pos = engine.process_frame(pos_frame)
        assert res_pos.prediction.model_id == "roboflow:rfdetr-nano"
        assert "coco/38" in res_pos.prediction.model_version
        assert len(res_pos.prediction.objects) >= 1
        det = res_pos.prediction.objects[0]
        assert det.label == "unknown"  # COCO refrigerator mapped via taxonomy.yaml
        assert 0.0 <= det.xyxy[0] < det.xyxy[2] <= 1.0
        assert 0.0 <= det.xyxy[1] < det.xyxy[3] <= 1.0

        # Second frame confirms ByteTrack track assignment end-to-end.
        pos_frame_2 = FrameInput(
            rgb=pos_rgb,
            width=pos_rgb.shape[1],
            height=pos_rgb.shape[0],
            frame_id=2,
            source_us=200_000,
            session_id=engine.session_id,
            stream_id=engine.stream_id,
        )
        res_pos_2 = engine.process_frame(pos_frame_2)
        assert len(res_pos_2.prediction.objects) >= 1
        assert res_pos_2.prediction.objects[0].track_id is not None

        empty_frame = FrameInput(
            rgb=empty_rgb,
            width=empty_rgb.shape[1],
            height=empty_rgb.shape[0],
            frame_id=3,
            source_us=400_000,
            session_id=engine.session_id,
            stream_id=engine.stream_id,
        )
        res_empty = engine.process_frame(empty_frame)
        assert res_empty.prediction.objects == []
    finally:
        adapter.close()
