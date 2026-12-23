"""Warehouse search planning and scope resolution (Milestone F.1)."""
from __future__ import annotations

from backend.app.search.contracts import (
    CameraDescriptor,
    DstDisambiguationPolicy,
    PlanStatus,
    PrincipalContext,
    ResolutionDetails,
    ScopeConflict,
    SearchPlan,
    SearchRequest,
    TimeIntervalUTC,
    ZoneDescriptor,
)
from backend.app.search.planner import load_search_catalog, plan_search_query
from backend.app.search.scope import (
    TIME_OF_DAY_WINDOWS,
    ScopeResolutionError,
    normalize_alias,
    resolve_camera_scope,
    resolve_facility_timezone,
    resolve_local_datetime,
    resolve_time_interval,
    resolve_zone_scope,
)

__all__ = [
    "TIME_OF_DAY_WINDOWS",
    "CameraDescriptor",
    "DstDisambiguationPolicy",
    "PlanStatus",
    "PrincipalContext",
    "ResolutionDetails",
    "ScopeConflict",
    "ScopeResolutionError",
    "SearchPlan",
    "SearchRequest",
    "TimeIntervalUTC",
    "ZoneDescriptor",
    "load_search_catalog",
    "normalize_alias",
    "plan_search_query",
    "resolve_camera_scope",
    "resolve_facility_timezone",
    "resolve_local_datetime",
    "resolve_time_interval",
    "resolve_zone_scope",
]
