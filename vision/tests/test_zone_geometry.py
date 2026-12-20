"""Unit tests for D.2 polygon validation, inclusive boundary, bottom-center anchor, and hysteresis."""
from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from vision.contracts import Detection, EventType, NormalizedPoint, ZoneConfig
from vision.events import TemporalEventEngine, TemporalRuleConfig
from vision.events.temporal_engine import _point_in_polygon


def test_zone_config_rejects_invalid_polygons() -> None:
    # Fewer than 3 distinct vertices (duplicate point)
    with pytest.raises(ValidationError):
        ZoneConfig(
            id="z-dup",
            name="Dup",
            points=[
                NormalizedPoint(x=0.1, y=0.1),
                NormalizedPoint(x=0.1, y=0.1),
                NormalizedPoint(x=0.5, y=0.5),
            ],
        )

    # Collinear zero-area polygon
    with pytest.raises(ValidationError):
        ZoneConfig(
            id="z-collinear",
            name="Collinear",
            points=[
                NormalizedPoint(x=0.1, y=0.1),
                NormalizedPoint(x=0.3, y=0.3),
                NormalizedPoint(x=0.5, y=0.5),
            ],
        )

    # Self-intersecting bowtie polygon
    with pytest.raises(ValidationError):
        ZoneConfig(
            id="z-bowtie",
            name="Bowtie",
            points=[
                NormalizedPoint(x=0.1, y=0.1),
                NormalizedPoint(x=0.5, y=0.5),
                NormalizedPoint(x=0.5, y=0.1),
                NormalizedPoint(x=0.1, y=0.5),
            ],
        )

    # Out-of-bounds normalized coordinates
    with pytest.raises(ValidationError):
        ZoneConfig(
            id="z-oob",
            name="OOB",
            points=[
                NormalizedPoint(x=-0.1, y=0.1),
                NormalizedPoint(x=0.5, y=0.1),
                NormalizedPoint(x=0.5, y=0.5),
            ],
        )


def test_inclusive_edge_and_vertex_boundary_rule() -> None:
    square = [(0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8)]
    # Vertices
    assert _point_in_polygon(0.2, 0.2, square) is True
    assert _point_in_polygon(0.8, 0.8, square) is True
    # Edge midpoints
    assert _point_in_polygon(0.5, 0.2, square) is True
    assert _point_in_polygon(0.8, 0.5, square) is True
    # Strictly inside and strictly outside
    assert _point_in_polygon(0.5, 0.5, square) is True
    assert _point_in_polygon(0.1999, 0.5, square) is False
    assert _point_in_polygon(0.8001, 0.5, square) is False


def test_bottom_center_anchor_and_geometry_revision_provenance() -> None:
    # Floor zone covers y in [0.5, 0.9]
    zone = ZoneConfig(
        id="staging-1",
        name="Staging",
        kind="staging",
        revision=3,
        points=[
            NormalizedPoint(x=0.2, y=0.5),
            NormalizedPoint(x=0.8, y=0.5),
            NormalizedPoint(x=0.8, y=0.9),
            NormalizedPoint(x=0.2, y=0.9),
        ],
    )
    eng = TemporalEventEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        model_id="mobilenet-ssd",
        model_version="test",
        config=TemporalRuleConfig(min_confirm_hits=1, zone_cooldown_us=0, require_prior_outside_for_entry=False),
        zones=[zone],
    )
    # Tall forklift bbox: center y=0.4 (outside floor zone), bottom-center y=0.6 (inside floor zone!)
    det = Detection(class_id=1, label="forklift", confidence=0.85, xyxy=(0.4, 0.2, 0.6, 0.6), track_id="1")
    evs0 = eng.update([det], 0)
    assert [e.event_type for e in evs0] == [EventType.OBJECT_APPEARED]

    evs1 = eng.update([det], 200_000)
    assert [e.event_type for e in evs1] == [EventType.OBJECT_ENTERED_ZONE]
    assert evs1[0].geometry_id == "staging-1"
    assert evs1[0].geometry_revision == 3


def test_boundary_jitter_hysteresis_confirm_samples_and_dwell() -> None:
    zone = ZoneConfig(
        id="aisle-1",
        name="Aisle",
        kind="aisle",
        revision=1,
        confirm_samples=2,
        min_dwell_ms=200,
        points=[
            NormalizedPoint(x=0.3, y=0.3),
            NormalizedPoint(x=0.7, y=0.3),
            NormalizedPoint(x=0.7, y=0.7),
            NormalizedPoint(x=0.3, y=0.7),
        ],
    )
    eng = TemporalEventEngine(
        stream_id=uuid4(),
        session_id=uuid4(),
        model_id="mobilenet-ssd",
        model_version="test",
        config=TemporalRuleConfig(min_confirm_hits=1, zone_cooldown_us=0, require_prior_outside_for_entry=False),
        zones=[zone],
    )
    outside = Detection(class_id=2, label="pallet", confidence=0.8, xyxy=(0.1, 0.4, 0.2, 0.5), track_id="2")
    inside = Detection(class_id=2, label="pallet", confidence=0.8, xyxy=(0.45, 0.4, 0.55, 0.5), track_id="2")

    eng.update([outside], 0)
    # 1-sample boundary touch inside -> must NOT emit OBJECT_ENTERED_ZONE
    assert eng.update([inside], 200_000) == []
    # Back outside -> resets streak
    assert eng.update([outside], 400_000) == []
    # 2 consecutive inside samples >= 200 ms apart -> emits OBJECT_ENTERED_ZONE
    assert eng.update([inside], 600_000) == []
    evs_enter = eng.update([inside], 800_000)
    assert [e.event_type for e in evs_enter] == [EventType.OBJECT_ENTERED_ZONE]

    # 1-sample dip outside -> must NOT emit OBJECT_EXITED_ZONE
    assert eng.update([outside], 1_000_000) == []
    # Back inside -> stays in zone
    assert eng.update([inside], 1_200_000) == []
    # 2 consecutive outside samples -> emits OBJECT_EXITED_ZONE
    assert eng.update([outside], 1_400_000) == []
    evs_exit = eng.update([outside], 1_600_000)
    assert [e.event_type for e in evs_exit] == [EventType.OBJECT_EXITED_ZONE]
