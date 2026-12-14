"""Unit tests for TemporalEventEngine state machine, occlusion, gaps, zones, and lines."""
from __future__ import annotations

from uuid import uuid4

from vision.contracts import (
    CoverageStatus,
    Detection,
    EventType,
    LineConfig,
    NormalizedPoint,
    ZoneConfig,
)
from vision.events import TemporalEventEngine, TemporalRuleConfig


def _det(tid: str, cx: float = 0.5, cy: float = 0.5, label: str = "car", conf: float = 0.85) -> Detection:
    return Detection(
        class_id=7,
        label=label,
        confidence=conf,
        xyxy=(cx - 0.05, cy - 0.05, cx + 0.05, cy + 0.05),
        track_id=tid,
    )


def test_confirmation_occlusion_and_loss() -> None:
    eng = TemporalEventEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        model_id="mobilenet-ssd",
        model_version="test",
        config=TemporalRuleConfig(min_confirm_hits=2, confirm_window_us=600_000, loss_timeout_us=2_000_000),
    )

    # First hit: tentative (no event)
    assert eng.update([_det("7")], 0) == []
    # Second hit within 600ms: confirmed appearance
    evs = eng.update([_det("7")], 200_000)
    assert len(evs) == 1
    assert evs[0].event_type == EventType.OBJECT_APPEARED
    assert evs[0].track_id == "7"

    # Short miss (1.0s) -> occlusion bridge, no loss
    assert eng.update([], 1_200_000) == []
    # Reacquired at 1.4s -> still visible
    assert eng.update([_det("7")], 1_400_000) == []

    # Missing for >= 2.0s -> visibility lost
    assert eng.update([], 2_400_000) == []
    lost = eng.update([], 3_500_000)
    assert len(lost) == 1
    assert lost[0].event_type == EventType.OBJECT_VISIBILITY_LOST
    assert lost[0].last_observed_us == 1_400_000


def test_tentative_discarded_when_unconfirmed() -> None:
    eng = TemporalEventEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        model_id="mobilenet-ssd",
        model_version="test",
        config=TemporalRuleConfig(min_confirm_hits=2, confirm_window_us=500_000),
    )
    assert eng.update([_det("1")], 0) == []
    assert eng.update([], 700_000) == []
    # Re-appearing after window should start a fresh tentative track, not emit immediately
    assert eng.update([_det("1")], 800_000) == []


def test_coverage_gap_interrupts_active_tracks() -> None:
    eng = TemporalEventEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        model_id="mobilenet-ssd",
        model_version="test",
        config=TemporalRuleConfig(min_confirm_hits=1, gap_threshold_us=1_500_000),
    )
    evs = eng.update([_det("3")], 0)
    assert len(evs) == 1 and evs[0].event_type == EventType.OBJECT_APPEARED

    # 2.0s gap > 1.5s threshold -> coverage interrupted
    gap_evs = eng.update([], 2_000_000)
    assert len(gap_evs) == 1
    assert gap_evs[0].event_type == EventType.COVERAGE_INTERRUPTED
    assert gap_evs[0].coverage_status == CoverageStatus.INTERRUPTED
    assert gap_evs[0].gap_flag is True


def test_zone_entry_exit_and_line_crossing() -> None:
    zone = ZoneConfig(
        id="z1",
        name="Driveway",
        points=[
            NormalizedPoint(x=0.2, y=0.2),
            NormalizedPoint(x=0.8, y=0.2),
            NormalizedPoint(x=0.8, y=0.8),
            NormalizedPoint(x=0.2, y=0.8),
        ],
    )
    line = LineConfig(
        id="l1",
        name="Gate",
        start=NormalizedPoint(x=0.5, y=0.0),
        end=NormalizedPoint(x=0.5, y=1.0),
        direction="any",
    )
    eng = TemporalEventEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        model_id="mobilenet-ssd",
        model_version="test",
        config=TemporalRuleConfig(min_confirm_hits=1, zone_cooldown_us=0, line_cooldown_us=0),
        zones=[zone],
        lines=[line],
    )

    # Start outside zone on left (x=0.1)
    evs0 = eng.update([_det("9", cx=0.1, cy=0.5)], 0)
    assert [e.event_type for e in evs0] == [EventType.OBJECT_APPEARED]

    # Move to center (x=0.6) -> enters zone AND crosses line x=0.5
    evs1 = eng.update([_det("9", cx=0.6, cy=0.5)], 200_000)
    types1 = {e.event_type for e in evs1}
    assert EventType.OBJECT_ENTERED_ZONE in types1
    assert EventType.OBJECT_CROSSED_LINE in types1

    # Move outside zone on right (x=0.9) -> exits zone
    evs2 = eng.update([_det("9", cx=0.9, cy=0.5)], 400_000)
    assert [e.event_type for e in evs2] == [EventType.OBJECT_EXITED_ZONE]
    assert len({e.idempotency_key for e in evs0 + evs1 + evs2}) == 4
