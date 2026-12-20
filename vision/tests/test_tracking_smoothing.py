"""Unit tests for SessionTracker confidence-weighted class smoothing."""
from __future__ import annotations

from uuid import uuid4

import numpy as np

from vision.contracts import Detection, EventType, LineConfig, NormalizedPoint, ZoneConfig
from vision.detection import RawPredictions
from vision.events import TemporalEventEngine, TemporalRuleConfig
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


def test_retired_track_smoothing_state_is_pruned() -> None:
    tracker = SessionTracker(uuid4(), TrackerConfig(class_smoothing=True, lost_track_buffer=2))
    tracker.update(_raw(1, "forklift", 0.8), 640, 480, display_threshold=0.2)
    tracker.update(_raw(1, "forklift", 0.8), 640, 480, display_threshold=0.2)
    assert len(tracker._stable_class) == 1
    empty = RawPredictions(
        xyxy_px=np.empty((0, 4), dtype=np.float32),
        confidences=np.empty((0,), dtype=np.float32),
        class_ids=np.empty((0,), dtype=np.int64),
        labels=[],
        inference_ms=1.0,
        model_id="warehouse-loco",
        model_version="test",
        device="cpu",
    )
    for _ in range(10):
        tracker.update(empty, 640, 480, display_threshold=0.2)
    assert len(tracker._stable_class) == 0
    assert len(tracker._class_history) == 0


def test_temporal_engine_tentative_correction_forklift_to_pallet_and_zone() -> None:
    pallet_zone = ZoneConfig(
        id="pickup",
        name="Pickup",
        classes=["pallet"],
        points=[
            NormalizedPoint(x=0.2, y=0.2),
            NormalizedPoint(x=0.8, y=0.2),
            NormalizedPoint(x=0.8, y=0.8),
            NormalizedPoint(x=0.2, y=0.8),
        ],
    )
    eng = TemporalEventEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        model_id="warehouse-loco",
        model_version="test",
        config=TemporalRuleConfig(min_confirm_hits=2, confirm_window_us=600_000),
        zones=[pallet_zone],
    )
    # Frame 0 (tentative): forklift outside zone
    assert eng.update([Detection(class_id=1, label="forklift", confidence=0.3, xyxy=(0.05, 0.4, 0.15, 0.6), track_id="2")], 0) == []
    # Frame 1 (confirmed): corrected to pallet, still outside
    evs1 = eng.update([Detection(class_id=2, label="pallet", confidence=0.7, xyxy=(0.05, 0.4, 0.15, 0.6), track_id="2")], 200_000)
    assert len(evs1) == 1
    assert evs1[0].event_type == EventType.OBJECT_APPEARED
    assert evs1[0].object_class == "pallet"
    # Frame 2: moves into pallet-only zone -> emits entry as pallet
    evs2 = eng.update([Detection(class_id=2, label="pallet", confidence=0.75, xyxy=(0.4, 0.4, 0.6, 0.6), track_id="2")], 400_000)
    assert [e.event_type for e in evs2] == [EventType.OBJECT_ENTERED_ZONE]
    assert evs2[0].object_class == "pallet"


def test_temporal_engine_visible_correction_invalidates_incompatible_zone_without_fake_exit() -> None:
    pallet_zone = ZoneConfig(
        id="pickup",
        name="Pickup",
        classes=["pallet"],
        points=[
            NormalizedPoint(x=0.2, y=0.2),
            NormalizedPoint(x=0.8, y=0.2),
            NormalizedPoint(x=0.8, y=0.8),
            NormalizedPoint(x=0.2, y=0.8),
        ],
    )
    agnostic_zone = ZoneConfig(
        id="aisle",
        name="Aisle",
        classes=[],
        points=[
            NormalizedPoint(x=0.1, y=0.1),
            NormalizedPoint(x=0.9, y=0.1),
            NormalizedPoint(x=0.9, y=0.9),
            NormalizedPoint(x=0.1, y=0.9),
        ],
    )
    gate_line = LineConfig(
        id="gate",
        name="Gate",
        classes=["pallet"],
        start=NormalizedPoint(x=0.5, y=0.0),
        end=NormalizedPoint(x=0.5, y=1.0),
        direction="any",
    )
    eng = TemporalEventEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        model_id="warehouse-loco",
        model_version="test",
        config=TemporalRuleConfig(
            min_confirm_hits=1,
            zone_cooldown_us=0,
            line_cooldown_us=0,
            require_prior_outside_for_entry=False,
        ),
        zones=[pallet_zone, agnostic_zone],
        lines=[gate_line],
    )
    # Appears inside both zones as pallet at x=0.4
    evs0 = eng.update([Detection(class_id=2, label="pallet", confidence=0.7, xyxy=(0.35, 0.4, 0.45, 0.6), track_id="5")], 0)
    assert {e.event_type for e in evs0} == {EventType.OBJECT_APPEARED}

    # Moves slightly to x=0.45 inside both zones -> enters both
    evs1 = eng.update([Detection(class_id=2, label="pallet", confidence=0.7, xyxy=(0.40, 0.4, 0.50, 0.6), track_id="5")], 200_000)
    assert len(evs1) == 2

    # Corrected to forklift while still inside -> must NOT emit fake exit from pickup or aisle
    evs2 = eng.update([Detection(class_id=1, label="forklift", confidence=0.85, xyxy=(0.40, 0.4, 0.50, 0.6), track_id="5")], 400_000)
    assert evs2 == []

    # Corrected back to pallet while crossing gate_line (x=0.45 -> x=0.55) -> emits line crossing, no fake re-entry to pickup
    evs3 = eng.update([Detection(class_id=2, label="pallet", confidence=0.85, xyxy=(0.50, 0.4, 0.60, 0.6), track_id="5")], 600_000)
    assert [e.event_type for e in evs3] == [EventType.OBJECT_CROSSED_LINE]
    assert evs3[0].object_class == "pallet"
