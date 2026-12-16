"""Unit tests for SessionTracker confidence-weighted class smoothing."""
from __future__ import annotations

from uuid import uuid4

import numpy as np

from vision.detection import RawPredictions
from vision.tracking import SessionTracker, TrackerConfig


def _raw(cid: int, label: str, conf: float, box: tuple[float, float, float, float] = (100, 100, 200, 200)) -> RawPredictions:
    return RawPredictions(
        xyxy_px=np.array([box], dtype=np.float32),
        confidences=np.array([conf], dtype=np.float32),
        class_ids=np.array([cid], dtype=np.int64),
        labels=[label],
        inference_ms=10.0,
        model_id="warehouse-loco",
        model_version="test",
        device="cpu",
    )


def test_class_smoothing_suppresses_brief_flips() -> None:
    tracker = SessionTracker(uuid4(), TrackerConfig(class_smoothing=True))
    # Establish forklift track
    for _ in range(4):
        dets = tracker.update(_raw(1, "forklift", 0.72), 640, 480, display_threshold=0.2)
        assert len(dets) == 1
        assert dets[0].label == "forklift"

    # Brief 2-frame flip to pallet_truck at lower confidence should remain forklift
    for _ in range(2):
        dets = tracker.update(_raw(4, "pallet_truck", 0.30), 640, 480, display_threshold=0.2)
        assert len(dets) == 1
        assert dets[0].label == "forklift"


def test_class_smoothing_switches_on_sustained_evidence_and_resets() -> None:
    tracker = SessionTracker(uuid4(), TrackerConfig(class_smoothing=True))
    # 1 initial noisy frame as pallet (0.25)
    d0 = tracker.update(_raw(2, "pallet", 0.25), 640, 480, display_threshold=0.2)
    assert d0[0].label == "pallet"

    # Sustained forklift detections at 0.70 should switch to forklift once margin >= 1.5x
    labels = []
    for _ in range(3):
        d = tracker.update(_raw(1, "forklift", 0.70), 640, 480, display_threshold=0.2)
        labels.append(d[0].label)
    assert labels[-1] == "forklift"

    tracker.reset()
    d_new = tracker.update(_raw(2, "pallet", 0.65), 640, 480, display_threshold=0.2)
    assert d_new[0].label == "pallet"
