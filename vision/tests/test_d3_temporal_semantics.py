"""Deterministic regression tests for D.3 temporal event semantics."""
from __future__ import annotations

from uuid import uuid4

from vision.contracts import CoverageStatus, Detection, EventType, NormalizedPoint, ZoneConfig
from vision.events import TemporalEventEngine, TemporalRuleConfig


def _det(tid: str, x1: float, y1: float, x2: float, y2: float, label: str = "forklift", cid: int = 1) -> Detection:
    return Detection(class_id=cid, label=label, confidence=0.88, xyxy=(x1, y1, x2, y2), track_id=tid)


def _zone(revision: int = 1, confirm_samples: int = 2, min_dwell_ms: int = 200) -> ZoneConfig:
    return ZoneConfig(
        id="z-dock",
        name="Dock",
        kind="loading_bay",
        revision=revision,
        confirm_samples=confirm_samples,
        min_dwell_ms=min_dwell_ms,
        points=[
            NormalizedPoint(x=0.3, y=0.3),
            NormalizedPoint(x=0.7, y=0.3),
            NormalizedPoint(x=0.7, y=0.7),
            NormalizedPoint(x=0.3, y=0.7),
        ],
    )


def test_startup_inside_zone_does_not_emit_false_entry_but_emits_confirmed_exit() -> None:
    eng = TemporalEventEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        model_id="mobilenet-ssd",
        model_version="test",
        config=TemporalRuleConfig(min_confirm_hits=2, zone_cooldown_us=0, stationary_window_us=0),
        zones=[_zone(confirm_samples=2, min_dwell_ms=0)],
    )
    inside = _det("1", 0.4, 0.4, 0.6, 0.6)
    outside = _det("1", 0.05, 0.4, 0.15, 0.6)

    # Initial observations inside zone -> OBJECT_APPEARED only, NO OBJECT_ENTERED_ZONE
    assert eng.update([inside], 0) == []
    evs1 = eng.update([inside], 200_000)
    assert [e.event_type for e in evs1] == [EventType.OBJECT_APPEARED]
    assert eng.update([inside], 400_000) == []

    # Confirmed exit (2 outside samples) -> emits OBJECT_EXITED_ZONE with dwell_ms
    assert eng.update([outside], 600_000) == []
    evs_exit = eng.update([outside], 800_000)
    assert [e.event_type for e in evs_exit] == [EventType.OBJECT_EXITED_ZONE]
    assert evs_exit[0].geometry_revision == 1
    assert "dwell_ms=800" in evs_exit[0].reason


def test_legacy_initial_occupancy_compatibility_path() -> None:
    eng = TemporalEventEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        model_id="mobilenet-ssd",
        model_version="test",
        config=TemporalRuleConfig(
            min_confirm_hits=1,
            zone_cooldown_us=0,
            require_prior_outside_for_entry=False,
            stationary_window_us=0,
        ),
        zones=[_zone(confirm_samples=1, min_dwell_ms=0)],
    )
    inside = _det("1", 0.4, 0.4, 0.6, 0.6)
    assert [e.event_type for e in eng.update([inside], 0)] == [EventType.OBJECT_APPEARED]
    assert [e.event_type for e in eng.update([inside], 200_000)] == [EventType.OBJECT_ENTERED_ZONE]


def test_observed_entry_confirmed_exit_and_occlusion_near_exit() -> None:
    eng = TemporalEventEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        model_id="mobilenet-ssd",
        model_version="test",
        config=TemporalRuleConfig(min_confirm_hits=2, loss_timeout_us=2_000_000, gap_threshold_us=1_500_000, stationary_window_us=0),
        zones=[_zone(confirm_samples=2, min_dwell_ms=200)],
    )
    outside = _det("3", 0.05, 0.4, 0.15, 0.6)
    inside = _det("3", 0.4, 0.4, 0.6, 0.6)

    # Start outside -> confirm outside
    assert eng.update([outside], 0) == []
    assert [e.event_type for e in eng.update([outside], 200_000)] == [EventType.OBJECT_APPEARED]

    # Move inside: sample 1 at 400ms (pending), sample 2 at 600ms (200ms dwell met -> entry!)
    assert eng.update([inside], 400_000) == []
    evs_in = eng.update([inside], 600_000)
    assert [e.event_type for e in evs_in] == [EventType.OBJECT_ENTERED_ZONE]
    assert evs_in[0].confirmation_us == 600_000

    # Occlusion near exit: object disappears for >= 2.0s (via 1.0s steps <= gap_threshold)
    # Must emit OBJECT_VISIBILITY_LOST, NEVER OBJECT_EXITED_ZONE
    assert eng.update([], 1_600_000) == []
    evs_lost = eng.update([], 2_600_000)
    assert [e.event_type for e in evs_lost] == [EventType.OBJECT_VISIBILITY_LOST]


def test_duplicate_and_out_of_order_samples_ignored_and_stationary_transitions() -> None:
    eng = TemporalEventEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        model_id="mobilenet-ssd",
        model_version="test",
        config=TemporalRuleConfig(
            min_confirm_hits=1,
            stationary_window_us=1_000_000,
            stationary_max_displacement=0.02,
        ),
    )
    p0 = _det("9", 0.4, 0.4, 0.5, 0.5)
    p_moved = _det("9", 0.55, 0.4, 0.65, 0.5)

    assert [e.event_type for e in eng.update([p0], 1_000_000)] == [EventType.OBJECT_APPEARED]
    # Duplicate and out-of-order samples ignored
    assert eng.update([p0], 1_000_000) == []
    assert eng.update([p0], 800_000) == []

    # Stationary for 1.0 s -> OBJECT_STATIONARY
    evs_stat = eng.update([p0], 2_000_000)
    assert [e.event_type for e in evs_stat] == [EventType.OBJECT_STATIONARY]
    assert evs_stat[0].reason == "image_plane_stationary"

    # Subsequent movement > 0.02 -> OBJECT_MOVEMENT_RESUMED
    evs_move = eng.update([p_moved], 2_200_000)
    assert [e.event_type for e in evs_move] == [EventType.OBJECT_MOVEMENT_RESUMED]
    assert evs_move[0].reason == "image_plane_movement_resumed"


def test_interruption_and_geometry_revision_idempotency_keys() -> None:
    sid = uuid4()
    stream_id = uuid4()
    eng1 = TemporalEventEngine(
        stream_id=stream_id,
        session_id=sid,
        model_id="mobilenet-ssd",
        model_version="test",
        config=TemporalRuleConfig(min_confirm_hits=1, gap_threshold_us=1_500_000, stationary_window_us=0),
        zones=[_zone(revision=1, confirm_samples=1, min_dwell_ms=0)],
    )
    eng2 = TemporalEventEngine(
        stream_id=stream_id,
        session_id=sid,
        model_id="mobilenet-ssd",
        model_version="test",
        config=TemporalRuleConfig(min_confirm_hits=1, gap_threshold_us=1_500_000, stationary_window_us=0),
        zones=[_zone(revision=2, confirm_samples=1, min_dwell_ms=0)],
    )
    outside = _det("1", 0.05, 0.4, 0.15, 0.6)
    inside = _det("1", 0.4, 0.4, 0.6, 0.6)

    eng1.update([outside], 0)
    e1 = eng1.update([inside], 200_000)[0]
    eng2.update([outside], 0)
    e2 = eng2.update([inside], 200_000)[0]

    assert e1.geometry_revision == 1
    assert e2.geometry_revision == 2
    assert e1.idempotency_key != e2.idempotency_key

    # Coverage gap > 1.5s while inside -> COVERAGE_INTERRUPTED, no false exit
    gap_evs = eng1.update([], 2_000_000)
    assert [e.event_type for e in gap_evs] == [EventType.COVERAGE_INTERRUPTED]
    assert gap_evs[0].coverage_status == CoverageStatus.INTERRUPTED
