"""Contract validation tests."""
from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from vision.contracts import Detection, PredictionMessage, TimeBase


def test_detection_rejects_out_of_bounds_xyxy() -> None:
    with pytest.raises(ValidationError):
        Detection(class_id=1, label="car", confidence=0.9, xyxy=(0.5, 0.2, 0.4, 0.8))
    with pytest.raises(ValidationError):
        Detection(class_id=1, label="car", confidence=0.9, xyxy=(-0.1, 0.2, 0.4, 0.8))


def test_prediction_message_roundtrip() -> None:
    msg = PredictionMessage(
        stream_id=uuid4(),
        session_id=uuid4(),
        frame_id=10,
        source_us=500_000,
        time_base=TimeBase.FILE_PTS,
        inference_ms=25.5,
        processing_ms=28.1,
        width=640,
        height=360,
        model_id="mobilenet-ssd",
        model_version="caffe-test",
        objects=[Detection(class_id=7, label="car", confidence=0.88, xyxy=(0.1, 0.2, 0.3, 0.4), track_id="1")],
    )
    raw = msg.model_dump_json()
    parsed = PredictionMessage.model_validate_json(raw)
    assert parsed.frame_id == 10
    assert parsed.objects[0].track_id == "1"
