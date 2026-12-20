"""Deterministic regression sequences for D.1 tracking, gaps, and epoch resets."""
from __future__ import annotations

from collections.abc import Sequence
from uuid import uuid4

import numpy as np

from vision.contracts import (
    CoverageStatus,
    EventType,
    NormalizedPoint,
    TimeBase,
    ZoneConfig,
)
from vision.detection import DetectorAdapter, ModelCapabilities, RawPredictions
from vision.engine import VisionEngine
from vision.events import TemporalRuleConfig
from vision.processing import FrameInput
from vision.tracking import TrackerConfig


class ScriptedDetector(DetectorAdapter):
    """Deterministic detector returning scripted per-frame RawPredictions."""

    def __init__(self, frames: Sequence[list[tuple[int, str, float, tuple[float, float, float, float]]]]) -> None:
        self._frames = list(frames)
        self._cursor = 0
        self.capabilities = ModelCapabilities(license_id="test")

    @property
    def model_id(self) -> str:
        return "scripted-test"

    @property
    def model_version(self) -> str:
        return "1.0.0"

    @property
    def device(self) -> str:
        return "cpu"

    def load(self, spec) -> None:  # pragma: no cover - unused in unit tests
        return None

    def predict(self, frame: FrameInput) -> RawPredictions:
        idx = min(self._cursor, len(self._frames) - 1) if self._frames else 0
        items = self._frames[idx] if self._frames else []
        self._cursor += 1
        if not items:
            return RawPredictions(
                xyxy_px=np.empty((0, 4), dtype=np.float32),
                confidences=np.empty((0,), dtype=np.float32),
                class_ids=np.empty((0,), dtype=np.int64),
                labels=[],
                inference_ms=1.0,
                model_id=self.model_id,
                model_version=self.model_version,
                device=self.device,
            )
        return RawPredictions(
            xyxy_px=np.array([it[3] for it in items], dtype=np.float32),
            confidences=np.array([it[2] for it in items], dtype=np.float32),
            class_ids=np.array([it[0] for it in items], dtype=np.int64),
            labels=[it[1] for it in items],
            inference_ms=1.0,
            model_id=self.model_id,
            model_version=self.model_version,
            device=self.device,
        )

    def close(self) -> None:
        return None


def _frame(engine: VisionEngine, frame_id: int, source_us: int, w: int = 1000, h: int = 1000) -> FrameInput:
    return FrameInput(
        rgb=np.zeros((h, w, 3), dtype=np.uint8),
        width=w,
        height=h,
        frame_id=frame_id,
        source_us=source_us,
        session_id=engine.session_id,
        stream_id=engine.stream_id,
        time_base=TimeBase.FILE_PTS,
    )


def test_brief_occlusion_preserves_track_id_and_visibility() -> None:
    # Moving forklift at 5 Hz (200 ms), occluded for 2 frames (400 ms < 2.0 s loss timeout), then reappears
    seq: list[list[tuple[int, str, float, tuple[float, float, float, float]]]] = [
        [(1, "forklift", 0.85, (100, 400, 220, 600))],
        [(1, "forklift", 0.85, (120, 400, 240, 600))],
        [(1, "forklift", 0.85, (140, 400, 260, 600))],
        [],  # 1-frame miss
        [],  # 2-frame miss (400 ms gap)
        [(1, "forklift", 0.85, (200, 400, 320, 600))],
        [(1, "forklift", 0.85, (220, 400, 340, 600))],
    ]
    engine = VisionEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        detector=ScriptedDetector(seq),
        display_threshold=0.25,
    )
    tids: list[str] = []
    events = []
    for i in range(len(seq)):
        res = engine.process_frame(_frame(engine, i, i * 200_000))
        events.extend(res.events)
        if res.prediction.objects and res.prediction.objects[0].track_id is not None:
            tids.append(res.prediction.objects[0].track_id)

    # Frame 0 is unconfirmed in ByteTrack (track_id=None); frames 1,2,5,6 carry track_id="0"
    assert len(tids) == 4
    assert len(set(tids)) == 1
    assert [e.event_type for e in events] == [EventType.OBJECT_APPEARED]


def test_prolonged_occlusion_emits_visibility_lost_and_reacquires_new_track() -> None:
    # Visible for 3 frames, then empty for 35 frames (7.0 s > 2.0 s loss_timeout and > 30 lost_track_buffer),
    # then reappears -> must emit OBJECT_VISIBILITY_LOST and then new OBJECT_APPEARED with new track_id.
    seq: list[list[tuple[int, str, float, tuple[float, float, float, float]]]] = [
        [(1, "forklift", 0.85, (100, 400, 220, 600))],
        [(1, "forklift", 0.85, (110, 400, 230, 600))],
        [(1, "forklift", 0.85, (120, 400, 240, 600))],
    ]
    seq.extend([[] for _ in range(35)])
    seq.extend([
        [(1, "forklift", 0.85, (130, 400, 250, 600))],
        [(1, "forklift", 0.85, (140, 400, 260, 600))],
        [(1, "forklift", 0.85, (150, 400, 270, 600))],
    ])

    engine = VisionEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        detector=ScriptedDetector(seq),
        display_threshold=0.25,
    )
    events = []
    tids_before = []
    tids_after = []
    for i in range(len(seq)):
        res = engine.process_frame(_frame(engine, i, i * 200_000))
        events.extend(res.events)
        if res.prediction.objects:
            tid = res.prediction.objects[0].track_id
            if tid is not None:
                if i < 3:
                    tids_before.append(tid)
                else:
                    tids_after.append(tid)

    assert len(set(tids_before)) == 1
    assert len(set(tids_after)) == 1
    assert tids_before[0] != tids_after[0]
    assert [e.event_type for e in events] == [
        EventType.OBJECT_APPEARED,
        EventType.OBJECT_VISIBILITY_LOST,
        EventType.OBJECT_APPEARED,
    ]


def test_crossing_and_overlapping_objects_maintain_distinct_tracks() -> None:
    # Two objects moving in opposite horizontal directions with vertical separation at overlap
    seq: list[list[tuple[int, str, float, tuple[float, float, float, float]]]] = []
    for i in range(14):
        x_a = 100 + i * 35
        x_b = 600 - i * 35
        seq.append([
            (2, "pallet", 0.85, (x_a, 300, x_a + 120, 460)),
            (1, "forklift", 0.85, (x_b, 340, x_b + 120, 520)),
        ])

    engine = VisionEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        detector=ScriptedDetector(seq),
        display_threshold=0.25,
    )
    pallet_tids = []
    forklift_tids = []
    for i in range(len(seq)):
        res = engine.process_frame(_frame(engine, i, i * 200_000))
        if i == 0:
            continue  # ByteTrack assigns track_id=None on initial detection frame
        by_label = {o.label: o.track_id for o in res.prediction.objects}
        assert by_label["pallet"] is not None
        assert by_label["forklift"] is not None
        pallet_tids.append(by_label["pallet"])
        forklift_tids.append(by_label["forklift"])

    assert len(set(pallet_tids)) == 1
    assert len(set(forklift_tids)) == 1
    assert pallet_tids[0] != forklift_tids[0]


def test_stationary_object_stable_track_and_no_false_exit() -> None:
    zone = ZoneConfig(
        id="staging",
        name="Staging",
        points=[
            NormalizedPoint(x=0.2, y=0.2),
            NormalizedPoint(x=0.8, y=0.2),
            NormalizedPoint(x=0.8, y=0.8),
            NormalizedPoint(x=0.2, y=0.8),
        ],
    )
    seq = [[(2, "pallet", 0.82, (400, 400, 550, 550))] for _ in range(20)]
    engine = VisionEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        detector=ScriptedDetector(seq),
        display_threshold=0.25,
        rule_config=TemporalRuleConfig(min_confirm_hits=2, require_prior_outside_for_entry=False),
    )
    engine.event_engine.zones = [zone]

    tids = set()
    events = []
    for i in range(len(seq)):
        res = engine.process_frame(_frame(engine, i, i * 200_000))
        events.extend(res.events)
        tids.update(o.track_id for o in res.prediction.objects if o.track_id is not None)

    assert len(tids) == 1
    event_types = [e.event_type for e in events]
    assert EventType.OBJECT_APPEARED in event_types
    assert EventType.OBJECT_ENTERED_ZONE in event_types
    assert EventType.OBJECT_EXITED_ZONE not in event_types
    assert EventType.OBJECT_VISIBILITY_LOST not in event_types


def test_label_flicker_raw_vs_smoothed_and_real_class_switch() -> None:
    # 4 forklift frames -> 2 low-conf pallet_truck flicker frames -> 4 high-conf pallet_truck frames
    seq = (
        [(1, "forklift", 0.78, (300, 300, 450, 450))] * 4
        + [(4, "pallet_truck", 0.30, (300, 300, 450, 450))] * 2
        + [(4, "pallet_truck", 0.90, (300, 300, 450, 450))] * 6
    )
    raw_seq = [[item] for item in seq]

    raw_engine = VisionEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        detector=ScriptedDetector(raw_seq),
        display_threshold=0.25,
        tracker_config=TrackerConfig(class_smoothing=False),
    )
    smooth_engine = VisionEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        detector=ScriptedDetector(raw_seq),
        display_threshold=0.25,
        tracker_config=TrackerConfig(class_smoothing=True),
    )

    raw_labels = [raw_engine.process_frame(_frame(raw_engine, i, i * 200_000)).prediction.objects[0].label for i in range(len(seq))]
    smooth_labels = [smooth_engine.process_frame(_frame(smooth_engine, i, i * 200_000)).prediction.objects[0].label for i in range(len(seq))]

    # Raw reflects immediate flicker on frame 4
    assert raw_labels[4] == "pallet_truck"
    # Smoothed suppresses brief low-conf flicker at frames 4-5
    assert smooth_labels[4] == "forklift"
    assert smooth_labels[5] == "forklift"
    # Sustained high-conf pallet_truck evidence switches class (does not conceal real class change)
    assert smooth_labels[-1] == "pallet_truck"


def test_epoch_reset_on_reconnect_isolates_tracks_and_interrupts_without_false_exit() -> None:
    zone = ZoneConfig(
        id="aisle",
        name="Aisle",
        points=[
            NormalizedPoint(x=0.2, y=0.2),
            NormalizedPoint(x=0.8, y=0.2),
            NormalizedPoint(x=0.8, y=0.8),
            NormalizedPoint(x=0.2, y=0.8),
        ],
    )
    seq = [[(1, "forklift", 0.85, (400, 400, 550, 550))] for _ in range(6)]
    engine = VisionEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        detector=ScriptedDetector(seq),
        display_threshold=0.25,
        rule_config=TemporalRuleConfig(min_confirm_hits=1, require_prior_outside_for_entry=False),
    )
    engine.event_engine.zones = [zone]

    sid1 = engine.session_id
    r0 = engine.process_frame(_frame(engine, 0, 0))
    r1 = engine.process_frame(_frame(engine, 1, 200_000))
    r2 = engine.process_frame(_frame(engine, 2, 400_000))
    assert r0.prediction.objects[0].track_id is None
    assert r1.prediction.objects[0].track_id == "0"
    assert any(e.event_type == EventType.OBJECT_ENTERED_ZONE for e in r2.events)

    # Reconnect / new source epoch
    sid2 = uuid4()
    closed = engine.reset_session(sid2)
    assert engine.session_id == sid2
    assert sid1 != sid2
    assert [e.event_type for e in closed] == [EventType.COVERAGE_INTERRUPTED]
    assert closed[0].coverage_status == CoverageStatus.INTERRUPTED
    assert closed[0].gap_flag is True
    assert closed[0].reason == "session_closed"

    # New epoch starts fresh: track IDs reset to "0" under new session_id
    r3 = engine.process_frame(_frame(engine, 0, 0))
    r4 = engine.process_frame(_frame(engine, 1, 200_000))
    assert r3.prediction.session_id == sid2
    assert r3.prediction.objects[0].track_id is None
    assert r4.prediction.objects[0].track_id == "0"
    assert [e.event_type for e in r4.events] == [EventType.OBJECT_APPEARED]


def test_analyzed_empty_frame_vs_missing_coverage_gap_and_no_false_exit() -> None:
    zone = ZoneConfig(
        id="dock",
        name="Dock",
        points=[
            NormalizedPoint(x=0.2, y=0.2),
            NormalizedPoint(x=0.8, y=0.2),
            NormalizedPoint(x=0.8, y=0.8),
            NormalizedPoint(x=0.2, y=0.8),
        ],
    )
    seq = [
        [(1, "forklift", 0.85, (400, 400, 550, 550))],
        [(1, "forklift", 0.85, (405, 400, 555, 550))],
        [(1, "forklift", 0.85, (410, 400, 560, 550))],
        [],  # Analyzed empty frame at 600 ms (within gap_threshold_us=1.5 s)
        [],  # Analyzed empty frame after 2.0 s gap -> triggers COVERAGE_INTERRUPTED
    ]
    engine = VisionEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        detector=ScriptedDetector(seq),
        display_threshold=0.25,
        rule_config=TemporalRuleConfig(min_confirm_hits=1, gap_threshold_us=1_500_000, require_prior_outside_for_entry=False),
    )
    engine.event_engine.zones = [zone]

    engine.process_frame(_frame(engine, 0, 0))
    engine.process_frame(_frame(engine, 1, 200_000))
    r2 = engine.process_frame(_frame(engine, 2, 400_000))
    assert any(e.event_type == EventType.OBJECT_ENTERED_ZONE for e in r2.events)

    # Analyzed empty frame at 600 ms: tracker._step advances, no COVERAGE_INTERRUPTED, no false exit
    r3 = engine.process_frame(_frame(engine, 3, 600_000))
    assert r3.events == []
    assert engine.tracker is not None
    assert engine.tracker._step == 4

    # Missing coverage jump to 2,600,000 us (2.0 s > 1.5 s gap_threshold_us):
    # emits COVERAGE_INTERRUPTED, NOT OBJECT_EXITED_ZONE or OBJECT_VISIBILITY_LOST
    r4 = engine.process_frame(_frame(engine, 4, 2_600_000))
    assert [e.event_type for e in r4.events] == [EventType.COVERAGE_INTERRUPTED]
    assert r4.events[0].coverage_status == CoverageStatus.INTERRUPTED
    assert r4.events[0].gap_flag is True
    assert r4.events[0].reason == "frame_gap_exceeded_threshold"
