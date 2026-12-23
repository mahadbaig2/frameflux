"""Temporal event state machine with confirmation, occlusion bridging, coverage gaps, zones, and lines."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from typing import Literal
from uuid import UUID, uuid4

from vision.contracts import (
    CoverageStatus,
    Detection,
    EventType,
    LineConfig,
    TemporalEventContract,
    ZoneConfig,
)
from vision.contracts.schemas import _on_segment


@dataclass(frozen=True, slots=True)
class TemporalRuleConfig:
    """Parameters governing temporal confirmation and loss transitions."""

    rule_revision: int = 1
    min_confirm_hits: int = 2
    confirm_window_us: int = 600_000  # 600 ms
    loss_timeout_us: int = 2_000_000  # 2.0 s
    gap_threshold_us: int = 1_500_000  # 1.5 s
    zone_cooldown_us: int = 2_000_000
    line_cooldown_us: int = 1_500_000
    require_prior_outside_for_entry: bool = True
    stationary_window_us: int = 3_000_000
    stationary_max_displacement: float = 0.02

    def canonical_payload(self) -> dict[str, object]:
        """Return canonical rule configuration payload for reproducible provenance hashing."""
        return dict(asdict(self))

    def config_hash(self) -> str:
        """Compute deterministic SHA-256 hash of the temporal rule configuration."""
        canonical = json.dumps(self.canonical_payload(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


TrackLifecycle = Literal["tentative", "visible", "missing", "lost", "interrupted", "discarded"]


@dataclass
class _TrackState:
    track_id: str
    object_class: str
    class_id: int
    first_observed_us: int
    last_observed_us: int
    hit_count: int = 1
    score_sum: float = 0.0
    score_max: float = 0.0
    state: TrackLifecycle = "tentative"
    occurrence_seq: int = 1
    last_center: tuple[float, float] = (0.0, 0.0)
    last_bottom_center: tuple[float, float] = (0.0, 0.0)
    active_zones: set[str] = field(default_factory=set)
    zone_entered_us: dict[str, int] = field(default_factory=dict)
    zone_cooldown_until: dict[str, int] = field(default_factory=dict)
    zone_enter_streak: dict[str, int] = field(default_factory=dict)
    zone_enter_first_us: dict[str, int] = field(default_factory=dict)
    zone_exit_streak: dict[str, int] = field(default_factory=dict)
    zone_observed_outside: set[str] = field(default_factory=set)
    initial_occupancy_zones: set[str] = field(default_factory=set)
    line_cooldown_until: dict[str, int] = field(default_factory=dict)
    anchor_ref: tuple[float, float] = (0.0, 0.0)
    anchor_ref_us: int = 0
    is_stationary: bool = False


def _point_in_polygon(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    """Deterministic inclusive-boundary ray-casting point-in-polygon in [0, 1] coordinates."""
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        if _on_segment(ax, ay, bx, by, x, y):
            return True
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _ccw(ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> float:
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _segments_intersect(
    p1: tuple[float, float],
    p2: tuple[float, float],
    q1: tuple[float, float],
    q2: tuple[float, float],
) -> tuple[bool, float]:
    """Return (intersected, cross_product_sign) for movement p1->p2 crossing line q1->q2."""
    d1 = _ccw(q1[0], q1[1], q2[0], q2[1], p1[0], p1[1])
    d2 = _ccw(q1[0], q1[1], q2[0], q2[1], p2[0], p2[1])
    d3 = _ccw(p1[0], p1[1], p2[0], p2[1], q1[0], q1[1])
    d4 = _ccw(p1[0], p1[1], p2[0], p2[1], q2[0], q2[1])
    if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and (
        (d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)
    ):
        return True, d2 - d1
    return False, 0.0


class TemporalEventEngine:
    """Session-scoped temporal event state machine.

    Distinguishes tentative hits, confirmed appearances, temporary occlusion,
    coverage gaps, zone entries/exits, and line crossings.
    """

    def __init__(
        self,
        stream_id: UUID,
        session_id: UUID,
        model_id: str,
        model_version: str,
        config: TemporalRuleConfig | None = None,
        zones: list[ZoneConfig] | None = None,
        lines: list[LineConfig] | None = None,
        tracker_config_hash: str | None = None,
        detector_release_id: str | None = None,
    ) -> None:
        self.stream_id = stream_id
        self.session_id = session_id
        self.model_id = model_id
        self.model_version = model_version
        self.config = config or TemporalRuleConfig()
        self.zones = zones or []
        self.lines = lines or []
        self.tracker_config_hash = tracker_config_hash
        self.detector_release_id = detector_release_id
        self._tracks: dict[str, _TrackState] = {}
        self._last_analyzed_us: int | None = None
        self._occurrence_counter: dict[tuple[str, str], int] = {}

    def _next_idempotency_key(
        self,
        track_id: str,
        event_type: EventType,
        geometry_id: str | None,
        geometry_revision: int | None = None,
    ) -> str:
        geom_part = f"{geometry_id or 'none'}@g{geometry_revision}" if geometry_revision is not None else (geometry_id or "none")
        k = (f"{track_id}:{geom_part}", event_type.value)
        seq = self._occurrence_counter.get(k, 0) + 1
        self._occurrence_counter[k] = seq
        return f"{self.session_id}:r{self.config.rule_revision}:{track_id}:{geom_part}:{event_type.value}:{seq}"

    def _emit(
        self,
        st: _TrackState,
        event_type: EventType,
        confirmation_us: int,
        coverage_status: CoverageStatus = CoverageStatus.COVERED,
        gap_flag: bool = False,
        reason: str = "",
        geometry_id: str | None = None,
        geometry_name: str | None = None,
        geometry_revision: int | None = None,
    ) -> TemporalEventContract:
        mean_score = st.score_sum / max(1, st.hit_count)
        return TemporalEventContract(
            event_id=uuid4(),
            stream_id=self.stream_id,
            session_id=self.session_id,
            track_id=st.track_id,
            event_type=event_type,
            object_class=st.object_class,
            first_observed_us=st.first_observed_us,
            last_observed_us=st.last_observed_us,
            confirmation_us=confirmation_us,
            hit_count=st.hit_count,
            confidence_mean=min(1.0, max(0.0, mean_score)),
            confidence_max=min(1.0, max(0.0, st.score_max)),
            rule_revision=self.config.rule_revision,
            model_id=self.model_id,
            model_version=self.model_version,
            tracker_config_hash=self.tracker_config_hash,
            detector_release_id=self.detector_release_id,
            geometry_id=geometry_id,
            geometry_name=geometry_name,
            geometry_revision=geometry_revision,
            coverage_status=coverage_status,
            gap_flag=gap_flag,
            reason=reason,
            idempotency_key=self._next_idempotency_key(st.track_id, event_type, geometry_id, geometry_revision),
        )

    def update(self, detections: list[Detection], source_us: int) -> list[TemporalEventContract]:
        """Process one analyzed frame's detections at source_us and return confirmed events."""
        if self._last_analyzed_us is not None and source_us <= self._last_analyzed_us:
            return []

        events: list[TemporalEventContract] = []

        # Detect coverage gap between analyzed frames
        if self._last_analyzed_us is not None and (source_us - self._last_analyzed_us) > self.config.gap_threshold_us:
            for tid, st in list(self._tracks.items()):
                if st.state in ("visible", "missing"):
                    st.state = "interrupted"
                    events.append(
                        self._emit(
                            st,
                            EventType.COVERAGE_INTERRUPTED,
                            confirmation_us=source_us,
                            coverage_status=CoverageStatus.INTERRUPTED,
                            gap_flag=True,
                            reason="frame_gap_exceeded_threshold",
                        )
                    )
                del self._tracks[tid]

        self._last_analyzed_us = source_us
        seen_ids: set[str] = set()

        for det in detections:
            if det.track_id is None:
                continue
            tid = det.track_id
            seen_ids.add(tid)
            cx = (det.xyxy[0] + det.xyxy[2]) * 0.5
            cy = (det.xyxy[1] + det.xyxy[3]) * 0.5
            bx, by = cx, det.xyxy[3]

            if tid not in self._tracks:
                st = _TrackState(
                    track_id=tid,
                    object_class=det.label,
                    class_id=det.class_id,
                    first_observed_us=source_us,
                    last_observed_us=source_us,
                    hit_count=1,
                    score_sum=det.confidence,
                    score_max=det.confidence,
                    state="tentative",
                    last_center=(cx, cy),
                    last_bottom_center=(bx, by),
                    anchor_ref=(bx, by),
                    anchor_ref_us=source_us,
                )
                self._seed_initial_zone_state(st, source_us)
                self._tracks[tid] = st
                if self.config.min_confirm_hits <= 1:
                    st.state = "visible"
                    events.append(self._emit(st, EventType.OBJECT_APPEARED, confirmation_us=source_us, reason="confirmed_hit"))
            else:
                st = self._tracks[tid]
                prev_center = st.last_center
                class_changed = det.class_id != st.class_id or det.label != st.object_class
                st.object_class = det.label
                st.class_id = det.class_id
                st.last_observed_us = source_us
                st.hit_count += 1
                st.score_sum += det.confidence
                st.score_max = max(st.score_max, det.confidence)
                st.last_center = (cx, cy)
                st.last_bottom_center = (bx, by)

                if class_changed and st.state in ("visible", "missing"):
                    self._reconcile_class_change(st, prev_center, source_us)

                if st.state == "tentative":
                    if (
                        st.hit_count >= self.config.min_confirm_hits
                        and (source_us - st.first_observed_us) <= self.config.confirm_window_us
                    ):
                        st.state = "visible"
                        events.append(
                            self._emit(st, EventType.OBJECT_APPEARED, confirmation_us=source_us, reason="confirmed_within_window")
                        )
                    elif (source_us - st.first_observed_us) > self.config.confirm_window_us:
                        # Reset tentative window from current observation
                        st.first_observed_us = source_us
                        st.hit_count = 1
                        st.score_sum = det.confidence
                        st.score_max = det.confidence
                elif st.state == "missing":
                    st.state = "visible"

                if st.state == "visible":
                    events.extend(self._evaluate_geometry(st, prev_center, (cx, cy), source_us))
                    events.extend(self._evaluate_stationary(st, (bx, by), source_us))

        # Handle tracks not seen in this frame
        for tid, st in list(self._tracks.items()):
            if tid in seen_ids:
                continue
            if st.state == "tentative":
                if (source_us - st.first_observed_us) > self.config.confirm_window_us:
                    st.state = "discarded"
                    del self._tracks[tid]
                continue
            if st.state == "visible":
                st.state = "missing"
            if st.state == "missing" and (source_us - st.last_observed_us) >= self.config.loss_timeout_us:
                st.state = "lost"
                events.append(
                    self._emit(
                        st,
                        EventType.OBJECT_VISIBILITY_LOST,
                        confirmation_us=source_us,
                        reason="visibility_timeout",
                    )
                )
                del self._tracks[tid]

        return events

    def _seed_initial_zone_state(self, st: _TrackState, source_us: int) -> None:
        """Record whether a newly observed track starts inside or outside each zone."""
        for zone in self.zones:
            if not zone.enabled:
                continue
            if zone.classes and st.object_class not in zone.classes:
                continue
            poly = [(p.x, p.y) for p in zone.points]
            ax, ay = st.last_bottom_center if zone.anchor_policy == "bottom_center" else st.last_center
            if _point_in_polygon(ax, ay, poly):
                if self.config.require_prior_outside_for_entry:
                    st.active_zones.add(zone.id)
                    st.zone_entered_us[zone.id] = source_us
                    st.initial_occupancy_zones.add(zone.id)
            else:
                st.zone_observed_outside.add(zone.id)

    def _evaluate_stationary(
        self,
        st: _TrackState,
        curr_anchor: tuple[float, float],
        source_us: int,
    ) -> list[TemporalEventContract]:
        """Evaluate image-plane stationary and movement-resumed transitions."""
        if self.config.stationary_window_us <= 0:
            return []
        disp = math.hypot(curr_anchor[0] - st.anchor_ref[0], curr_anchor[1] - st.anchor_ref[1])
        if disp <= self.config.stationary_max_displacement:
            if not st.is_stationary and (source_us - st.anchor_ref_us) >= self.config.stationary_window_us:
                st.is_stationary = True
                return [
                    self._emit(
                        st,
                        EventType.OBJECT_STATIONARY,
                        confirmation_us=source_us,
                        reason="image_plane_stationary",
                    )
                ]
            return []
        events: list[TemporalEventContract] = []
        if st.is_stationary:
            st.is_stationary = False
            events.append(
                self._emit(
                    st,
                    EventType.OBJECT_MOVEMENT_RESUMED,
                    confirmation_us=source_us,
                    reason="image_plane_movement_resumed",
                )
            )
        st.anchor_ref = curr_anchor
        st.anchor_ref_us = source_us
        return events

    def _reconcile_class_change(
        self,
        st: _TrackState,
        prev_center: tuple[float, float],
        source_us: int,
    ) -> None:
        """Invalidate incompatible zone state on class correction without emitting fake transitions."""
        for zone in self.zones:
            if not zone.classes:
                continue
            if st.object_class not in zone.classes:
                st.active_zones.discard(zone.id)
                st.zone_entered_us.pop(zone.id, None)
                st.zone_cooldown_until.pop(zone.id, None)
            elif zone.id not in st.active_zones:
                poly = [(p.x, p.y) for p in zone.points]
                if _point_in_polygon(prev_center[0], prev_center[1], poly):
                    st.active_zones.add(zone.id)
                    st.zone_entered_us[zone.id] = source_us

    def _evaluate_geometry(
        self,
        st: _TrackState,
        prev_center: tuple[float, float],
        curr_center: tuple[float, float],
        source_us: int,
    ) -> list[TemporalEventContract]:
        events: list[TemporalEventContract] = []

        for zone in self.zones:
            if not zone.enabled:
                continue
            if zone.classes and st.object_class not in zone.classes:
                continue
            poly = [(p.x, p.y) for p in zone.points]
            ax, ay = st.last_bottom_center if zone.anchor_policy == "bottom_center" else curr_center
            inside = _point_in_polygon(ax, ay, poly)
            was_inside = zone.id in st.active_zones

            if inside and not was_inside:
                if self.config.require_prior_outside_for_entry and zone.id not in st.zone_observed_outside:
                    st.active_zones.add(zone.id)
                    st.zone_entered_us[zone.id] = source_us
                    st.initial_occupancy_zones.add(zone.id)
                    continue
                st.zone_exit_streak[zone.id] = 0
                streak = st.zone_enter_streak.get(zone.id, 0) + 1
                st.zone_enter_streak[zone.id] = streak
                first_us = st.zone_enter_first_us.setdefault(zone.id, source_us)
                dwell_ok = (source_us - first_us) >= (zone.min_dwell_ms * 1000)
                if streak >= zone.confirm_samples and dwell_ok and source_us >= st.zone_cooldown_until.get(zone.id, 0):
                    st.active_zones.add(zone.id)
                    st.zone_entered_us[zone.id] = source_us
                    st.zone_enter_streak[zone.id] = 0
                    st.zone_enter_first_us.pop(zone.id, None)
                    events.append(
                        self._emit(
                            st,
                            EventType.OBJECT_ENTERED_ZONE,
                            confirmation_us=source_us,
                            geometry_id=zone.id,
                            geometry_name=zone.name,
                            geometry_revision=zone.revision,
                            reason="zone_entry",
                        )
                    )
            elif not inside and was_inside:
                st.zone_observed_outside.add(zone.id)
                st.zone_enter_streak[zone.id] = 0
                st.zone_enter_first_us.pop(zone.id, None)
                streak = st.zone_exit_streak.get(zone.id, 0) + 1
                st.zone_exit_streak[zone.id] = streak
                if streak >= zone.confirm_samples:
                    entered_us = st.zone_entered_us.pop(zone.id, source_us)
                    dwell_ms = max(0, (source_us - entered_us) // 1000)
                    st.active_zones.discard(zone.id)
                    st.zone_exit_streak[zone.id] = 0
                    st.zone_cooldown_until[zone.id] = source_us + self.config.zone_cooldown_us
                    events.append(
                        self._emit(
                            st,
                            EventType.OBJECT_EXITED_ZONE,
                            confirmation_us=source_us,
                            geometry_id=zone.id,
                            geometry_name=zone.name,
                            geometry_revision=zone.revision,
                            reason=f"zone_exit:dwell_ms={dwell_ms}",
                        )
                    )
            elif inside and was_inside:
                st.zone_exit_streak[zone.id] = 0
            else:
                st.zone_observed_outside.add(zone.id)
                st.zone_enter_streak[zone.id] = 0
                st.zone_enter_first_us.pop(zone.id, None)

        for line in self.lines:
            if line.classes and st.object_class not in line.classes:
                continue
            if source_us < st.line_cooldown_until.get(line.id, 0):
                continue
            crossed, sign = _segments_intersect(
                prev_center,
                curr_center,
                (line.start.x, line.start.y),
                (line.end.x, line.end.y),
            )
            if not crossed:
                continue
            direction = "in" if sign > 0 else "out"
            if line.direction != "any" and direction != line.direction:
                continue
            st.line_cooldown_until[line.id] = source_us + self.config.line_cooldown_us
            events.append(
                self._emit(
                    st,
                    EventType.OBJECT_CROSSED_LINE,
                    confirmation_us=source_us,
                    geometry_id=line.id,
                    geometry_name=line.name,
                    reason=f"line_crossed_{direction}",
                )
            )

        return events

    def close_session(self, source_us: int) -> list[TemporalEventContract]:
        """Expire active tracks as interrupted when session stops or resets."""
        events: list[TemporalEventContract] = []
        for st in self._tracks.values():
            if st.state in ("visible", "missing"):
                st.state = "interrupted"
                events.append(
                    self._emit(
                        st,
                        EventType.COVERAGE_INTERRUPTED,
                        confirmation_us=source_us,
                        coverage_status=CoverageStatus.INTERRUPTED,
                        gap_flag=True,
                        reason="session_closed",
                    )
                )
        self._tracks.clear()
        return events
