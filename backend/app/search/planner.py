"""F.1 search query planner: authorization, scope resolution, intent policy, and hints."""
from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime
from typing import TYPE_CHECKING

from backend.app.search.contracts import (
    CameraDescriptor,
    PlanStatus,
    PrincipalContext,
    ResolutionDetails,
    SearchPlan,
    SearchRequest,
    ZoneDescriptor,
)
from backend.app.search.scope import (
    ScopeResolutionError,
    resolve_camera_scope,
    resolve_time_interval,
    resolve_zone_scope,
)
from vision.contracts import EventType

_FAULT_INTENT_RE = re.compile(
    r"\b(?:malfunction|mechanical\s+fault|fault|broken|mechanical\s+issue|defect(?:ive)?)\b",
    re.IGNORECASE,
)

_IDENTITY_INTENT_RE = re.compile(
    r"\b(?:face\s+recognition|facial\s+recognition|identify\s+(?:the\s+)?(?:person|worker|driver|employee)|"
    r"who\s+is\s+(?:the\s+)?(?:person|worker|driver|employee)|employee\s+id|badge\s+number|"
    r"person\s+identity|productivity\s+score|biometric)\b",
    re.IGNORECASE,
)

_TEMPORAL_VERIFICATION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("carrying", re.compile(r"\bcarry(?:ing|ed)?\b", re.IGNORECASE)),
    ("pick_up", re.compile(r"\bpick(?:ed|ing)?\s+up\b", re.IGNORECASE)),
    ("lifting", re.compile(r"\blift(?:ing|ed|s)?\b", re.IGNORECASE)),
    ("falling", re.compile(r"\bfall(?:ing|en|s)?\b", re.IGNORECASE)),
    ("dropping", re.compile(r"\bdrop(?:ping|ped|s)?\b", re.IGNORECASE)),
    ("zone_transition", re.compile(r"\bmov(?:e|ing|ed)\s+from\b", re.IGNORECASE)),
    ("zone_entry", re.compile(r"\benter(?:ed|ing|s)?\b", re.IGNORECASE)),
    ("zone_exit", re.compile(r"\bexit(?:ed|ing|s)?\b", re.IGNORECASE)),
    ("line_crossing", re.compile(r"\bcross(?:ed|ing|es)?\b", re.IGNORECASE)),
    ("loading", re.compile(r"\b(?:un)?load(?:ing|ed|s)?\b", re.IGNORECASE)),
)

_EVENT_HINT_PATTERNS: tuple[tuple[EventType, re.Pattern[str]], ...] = (
    (EventType.OBJECT_ENTERED_ZONE, re.compile(r"\b(?:enter(?:ed|ing|s)?|into)\b", re.IGNORECASE)),
    (EventType.OBJECT_EXITED_ZONE, re.compile(r"\b(?:exit(?:ed|ing|s)?|depart(?:ed|ing)?)\b", re.IGNORECASE)),
    (EventType.OBJECT_CROSSED_LINE, re.compile(r"\bcross(?:ed|ing|es)?\b", re.IGNORECASE)),
    (EventType.OBJECT_STATIONARY, re.compile(r"\b(?:stationary|parked|stopped|stacked)\b", re.IGNORECASE)),
    (EventType.OBJECT_MOVEMENT_RESUMED, re.compile(r"\b(?:mov(?:e|ing|ed)|resum(?:e|ed|ing))\b", re.IGNORECASE)),
)

_SKU_OR_UNIT_RE = re.compile(r"\b(?:SKU|PALLET|UNIT|CARTON)[-_]?\d+\b", re.IGNORECASE)
_DOMAIN_LEXICAL_TOKENS = (
    "forklift",
    "pallet",
    "truck",
    "box",
    "crate",
    "container",
    "crane",
    "person",
    "worker",
    "helmet",
    "vest",
    "blue",
    "red",
    "yellow",
    "green",
    "stationary",
    "carrying",
)


def _check_unsupported_intent(query: str) -> str | None:
    if _FAULT_INTENT_RE.search(query):
        return (
            "Cannot confirm a mechanical fault or malfunction from video alone. "
            "Visual stops or stationary intervals are detector observations only; confirming a fault "
            "requires an authorized fleet fault or maintenance record."
        )
    if _IDENTITY_INTENT_RE.search(query):
        return (
            "Unsupported identity or employee-scoring request: FrameFlux does not perform "
            "biometric/face identification, employee scoring, or cross-camera person identity."
        )
    return None


def _extract_temporal_signals(query: str) -> tuple[bool, tuple[str, ...]]:
    reasons: list[str] = []
    for label, pattern in _TEMPORAL_VERIFICATION_PATTERNS:
        if pattern.search(query):
            reasons.append(label)
    return bool(reasons), tuple(reasons)


def _extract_event_type_hints(query: str) -> tuple[str, ...]:
    hints: list[str] = []
    for event_type, pattern in _EVENT_HINT_PATTERNS:
        if pattern.search(query):
            hints.append(event_type.value)
    return tuple(dict.fromkeys(hints))


def _extract_lexical_hints(query: str, zone_names: Iterable[str]) -> tuple[str, ...]:
    hints: list[str] = []
    for m in _SKU_OR_UNIT_RE.finditer(query):
        hints.append(m.group(0).upper())
    q_lower = query.lower()
    for token in _DOMAIN_LEXICAL_TOKENS:
        if re.search(rf"\b{re.escape(token)}\b", q_lower):
            hints.append(token)
    for zname in zone_names:
        if zname:
            hints.append(zname)
    return tuple(dict.fromkeys(hints))


def _build_semantic_query(raw_query: str) -> str:
    """Normalize whitespace while preserving appearance and action cues for the image-text encoder."""
    return " ".join(raw_query.split())


def plan_search_query(
    request: SearchRequest,
    *,
    principal: PrincipalContext,
    cameras: list[CameraDescriptor],
    zones: list[ZoneDescriptor],
    now: datetime,
    facility_timezone: str | None = None,
    retention_days: int | None = None,
    default_window_hours: int | None = None,
) -> SearchPlan:
    """Validate and resolve a warehouse search request into an immutable SearchPlan."""
    semantic_query = _build_semantic_query(request.query)
    needs_temporal, temporal_reasons = _extract_temporal_signals(request.query)
    event_hints = _extract_event_type_hints(request.query)

    # 1. Resolve caller camera authorization before any retrieval planning.
    try:
        applied_cameras, camera_source, cam_conflicts = resolve_camera_scope(
            request,
            principal=principal,
            cameras=cameras,
        )
    except ScopeResolutionError as exc:
        return SearchPlan(
            status=exc.status,
            executable=False,
            raw_query=request.query,
            semantic_query=semantic_query,
            event_type_hints=event_hints,
            needs_temporal_verification=needs_temporal,
            temporal_verification_reasons=temporal_reasons,
            clarification_reason=exc.reason,
            reference_image_id=request.reference_image_id,
            verify_requested=request.verify,
            limit=request.limit,
        )

    # 2. Check unsupported intent policy (mechanical fault, biometric/identity).
    unsupported_reason = _check_unsupported_intent(request.query)
    if unsupported_reason is not None:
        return SearchPlan(
            status=PlanStatus.UNSUPPORTED_INTENT,
            executable=False,
            raw_query=request.query,
            semantic_query=semantic_query,
            event_type_hints=event_hints,
            needs_temporal_verification=needs_temporal,
            temporal_verification_reasons=temporal_reasons,
            authorized_camera_ids=tuple(c.camera_id for c in applied_cameras),
            unsupported_intent_reason=unsupported_reason,
            reference_image_id=request.reference_image_id,
            verify_requested=request.verify,
            limit=request.limit,
        )

    # 3. Resolve zone and time scopes.
    try:
        applied_zones, zone_source, zone_conflicts = resolve_zone_scope(
            request,
            applied_cameras=applied_cameras,
            zones=zones,
            all_authorized_camera_ids=set(principal.authorized_camera_ids),
        )
        time_interval, time_conflicts, time_warnings = resolve_time_interval(
            request,
            now=now,
            facility_timezone=facility_timezone,
            retention_days=retention_days,
            default_window_hours=default_window_hours,
        )
    except ScopeResolutionError as exc:
        return SearchPlan(
            status=exc.status,
            executable=False,
            raw_query=request.query,
            semantic_query=semantic_query,
            event_type_hints=event_hints,
            needs_temporal_verification=needs_temporal,
            temporal_verification_reasons=temporal_reasons,
            authorized_camera_ids=() if exc.status == PlanStatus.UNAUTHORIZED else tuple(c.camera_id for c in applied_cameras),
            clarification_reason=exc.reason,
            reference_image_id=request.reference_image_id,
            verify_requested=request.verify,
            limit=request.limit,
        )

    all_conflicts = (*cam_conflicts, *zone_conflicts, *time_conflicts)
    lexical_hints = _extract_lexical_hints(request.query, (z.name for z in applied_zones))
    details = ResolutionDetails(
        applied_camera_ids=tuple(c.camera_id for c in applied_cameras),
        applied_camera_names=tuple(c.name for c in applied_cameras),
        camera_source=camera_source,  # type: ignore[arg-type]
        applied_zone_ids=tuple(z.zone_id for z in applied_zones),
        applied_zone_names=tuple(z.name for z in applied_zones),
        zone_source=zone_source,  # type: ignore[arg-type]
        time_interval=time_interval,
        conflicts=all_conflicts,
        warnings=time_warnings,
    )

    return SearchPlan(
        status=PlanStatus.READY,
        executable=True,
        raw_query=request.query,
        semantic_query=semantic_query,
        lexical_hints=lexical_hints,
        event_type_hints=event_hints,
        needs_temporal_verification=needs_temporal,
        temporal_verification_reasons=temporal_reasons,
        time_interval=time_interval,
        authorized_camera_ids=details.applied_camera_ids,
        resolved_zone_ids=details.applied_zone_ids,
        resolution_details=details,
        reference_image_id=request.reference_image_id,
        verify_requested=request.verify,
        limit=request.limit,
    )


if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


async def load_search_catalog(
    db: AsyncSession,
) -> tuple[list[CameraDescriptor], list[ZoneDescriptor]]:
    """Load configured cameras and zones from the database for scope resolution."""
    from sqlalchemy import select

    from backend.app.database import SourceZone, VideoSource

    source_rows = (
        await db.execute(select(VideoSource).order_by(VideoSource.created_at.asc()))
    ).scalars().all()
    cameras: list[CameraDescriptor] = []
    zones: list[ZoneDescriptor] = []

    for src in source_rows:
        cfg = src.config_json or {}
        raw_aliases = cfg.get("aliases", [])
        aliases = tuple(str(a) for a in raw_aliases if isinstance(a, str) and a.strip())
        cameras.append(
            CameraDescriptor(
                camera_id=src.id,
                name=src.name,
                aliases=aliases,
                enabled=src.status != "disabled",
            )
        )

    zone_rows = (
        await db.execute(select(SourceZone).order_by(SourceZone.created_at.asc()))
    ).scalars().all()
    for z in zone_rows:
        zones.append(
            ZoneDescriptor(
                zone_id=z.id,
                source_id=z.source_id,
                name=z.name,
                kind=z.kind,
                enabled=z.enabled,
            )
        )

    return cameras, zones
