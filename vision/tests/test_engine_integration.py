"""Integration tests for VisionEngine, MobileNetSSD, ByteTrack, and CLI."""
from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from vision.cli import main as cli_main
from vision.contracts import TimeBase
from vision.engine import VisionEngine
from vision.processing import FrameInput, bgr_to_rgb


def test_mobilenet_engine_on_demo_frames() -> None:
    cap = cv2.VideoCapture("public/demo.mp4")
    engine = VisionEngine.from_model_id("mobilenet-ssd", device="cpu", display_threshold=0.50)
    try:
        seen_track_sets = []
        for idx in range(6):
            ok, bgr = cap.read()
            assert ok
            rgb = bgr_to_rgb(bgr)
            frame = FrameInput(
                rgb=rgb,
                width=rgb.shape[1],
                height=rgb.shape[0],
                frame_id=idx,
                source_us=idx * 40_000,
                session_id=engine.session_id,
                stream_id=engine.stream_id,
                time_base=TimeBase.FILE_PTS,
            )
            res = engine.process_frame(frame)
            assert res.prediction.model_id == "mobilenet-ssd"
            assert res.invalid_box_count == 0
            seen_track_sets.append({d.track_id for d in res.prediction.objects if d.track_id is not None})
        assert len(seen_track_sets[-1] & seen_track_sets[-2]) > 0
    finally:
        cap.release()
        engine.close()


def test_blank_frame_and_session_reset() -> None:
    engine = VisionEngine.from_model_id("mobilenet-ssd", device="cpu", display_threshold=0.50)
    try:
        blank = np.zeros((360, 640, 3), dtype=np.uint8)
        frame = FrameInput(
            rgb=blank,
            width=640,
            height=360,
            frame_id=0,
            source_us=0,
            session_id=engine.session_id,
            stream_id=engine.stream_id,
        )
        res = engine.process_frame(frame)
        assert res.prediction.objects == []
        new_sid = uuid4()
        engine.reset_session(new_sid)
        assert engine.session_id == new_sid
    finally:
        engine.close()


def test_cli_process_json_output(tmp_path: Path) -> None:
    out_json = tmp_path / "out.json"
    rc = cli_main(
        [
            "process",
            "--input",
            "public/demo.mp4",
            "--model",
            "mobilenet-ssd",
            "--max-frames",
            "5",
            "--fps",
            "5",
            "--json-out",
            str(out_json),
        ]
    )
    assert rc == 0
    assert out_json.exists()
    content = out_json.read_text(encoding="utf-8")
    assert '"mobilenet-ssd"' in content
    assert '"analyzed_frames": 5' in content
