"""Deterministic time, timezone, DST, camera, and zone scope resolution for F.1."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.app.core import settings
from backend.app.search.contracts import (
    CameraDescriptor,
    DstDisambiguationPolicy,
    PlanStatus,
    PrincipalContext,
    ScopeConflict,
    SearchRequest,
    TimeIntervalUTC,
    ZoneDescriptor,
)

# Documented PRD/Spec §10 F.1 local time-of-day windows
TIME_OF_DAY_WINDOWS: dict[str, tuple[time, time]] = {
    "morning": (time(6, 0), time(12, 0)),
    "afternoon": (time(12, 0), time(18, 0)),
    "evening": (time(18, 0), time(22, 0)),
}

_AMBIGUOUS_RELATIVE_TIME_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\blast\s+week\b", re.IGNORECASE),
    re.compile(r"\bthe\s+other\s+day\b", re.IGNORECASE),
    re.compile(r"\bearlier\s+this\s+week\b", re.IGNORECASE),
    re.compile(r"\bsome\s+time\s+ago\b", re.IGNORECASE),
)

_LOCAL_TIME_RANGE_RE = re.compile(
    r"\bbetween\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s+and\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\b",
    re.IGNORECASE,
)
_EXPLICIT_CAMERA_MENTION_RE = re.compile(
    r"\b(?:camera|cam)\s+([a-z0-9][a-z0-9_-]{0,31})\b",
    re.IGNORECASE,
)
_EXPLICIT_ZONE_MENTION_RE = re.compile(
    r"\b(?:in|into|from|to|entered|exited)\s+(?:the\s+)?([a-z0-9][a-z0-9 _-]{1,40}?)\s+zone\b",
    re.IGNORECASE,
)


class ScopeResolutionError(Exception):
    """Structured failure during scope resolution mapped to a non-executable SearchPlan."""

    def __init__(self, status: PlanStatus, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


@dataclass(frozen=True, slots=True)
class _ParsedQueryTime:
    start_utc: datetime
    end_utc: datetime
    label: str
    matched_phrase: str


def normalize_alias(text: str) -> str:
    """Normalize a camera or zone name/alias for exact case- and whitespace-insensitive matching."""
    cleaned = re.sub(r"[\s_-]+", " ", text.strip().lower())
    return cleaned


def resolve_facility_timezone(timezone_name: str | None = None) -> ZoneInfo:
    """Resolve and validate the configured facility timezone."""
    tz_name = (timezone_name or settings.facility_timezone).strip()
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown facility timezone: {tz_name!r}") from exc


def resolve_local_datetime(
    naive_local: datetime,
    tz: ZoneInfo,
    policy: DstDisambiguationPolicy = DstDisambiguationPolicy.RAISE,
) -> datetime:
    """Convert a naive facility-local datetime to UTC, detecting DST ambiguous and nonexistent times."""
    if naive_local.tzinfo is not None:
        return naive_local.astimezone(UTC)

    dt0 = naive_local.replace(tzinfo=tz, fold=0)
    dt1 = naive_local.replace(tzinfo=tz, fold=1)

    roundtrip0 = dt0.astimezone(UTC).astimezone(tz).replace(tzinfo=None)
    if roundtrip0 != naive_local:
        if policy == DstDisambiguationPolicy.RAISE:
            raise ScopeResolutionError(
                PlanStatus.NEEDS_CLARIFICATION,
                f"Local time {naive_local.isoformat(timespec='minutes')} does not exist in timezone "
                f"{tz.key} due to a spring-forward DST transition.",
            )
        # Advance to the first valid instant after the gap
        probe = naive_local
        for _ in range(180):
            probe = probe + timedelta(minutes=1)
            cand = probe.replace(tzinfo=tz, fold=0)
            if cand.astimezone(UTC).astimezone(tz).replace(tzinfo=None) == probe:
                return cand.astimezone(UTC)
        return dt0.astimezone(UTC)

    if dt0.utcoffset() != dt1.utcoffset():
        if policy == DstDisambiguationPolicy.RAISE:
            raise ScopeResolutionError(
                PlanStatus.NEEDS_CLARIFICATION,
                f"Local time {naive_local.isoformat(timespec='minutes')} is ambiguous in timezone "
                f"{tz.key} due to a fall-back DST transition; specify an explicit UTC offset or disambiguation policy.",
            )
        chosen = dt0 if policy == DstDisambiguationPolicy.EARLIEST else dt1
        return chosen.astimezone(UTC)

    return dt0.astimezone(UTC)


def _parse_local_time_component(
    hour_str: str,
    minute_str: str,
    second_str: str | None,
    raw_phrase: str,
) -> time:
    """Parse HH:MM[:SS] regex captures into a validated time, raising ScopeResolutionError on out-of-range values."""
    hour = int(hour_str)
    minute = int(minute_str)
    second = int(second_str) if second_str is not None else 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        raise ScopeResolutionError(
            PlanStatus.NEEDS_CLARIFICATION,
            f"Invalid local time in range {raw_phrase!r}: hour must be 00-23, minute 00-59, and second 00-59.",
        )
    return time(hour, minute, second)


def _format_local_label(start_utc: datetime, end_utc: datetime, tz: ZoneInfo) -> str:
    start_local = start_utc.astimezone(tz)
    end_local = end_utc.astimezone(tz)
    tz_abbr = start_local.tzname() or tz.key
    return (
        f"{start_local.strftime('%Y-%m-%d %H:%M')} to "
        f"{end_local.strftime('%Y-%m-%d %H:%M')} {tz_abbr}"
    )


def _parse_query_time(
    query: str,
    ref_utc: datetime,
    tz: ZoneInfo,
    dst_policy: DstDisambiguationPolicy,
) -> _ParsedQueryTime | None:
    q_lower = query.lower()

    for pattern in _AMBIGUOUS_RELATIVE_TIME_PATTERNS:
        m = pattern.search(q_lower)
        if m:
            raise ScopeResolutionError(
                PlanStatus.NEEDS_CLARIFICATION,
                f"Ambiguous relative time expression {m.group(0)!r}; provide explicit start/end timestamps "
                "or use today, yesterday, morning, afternoon, or evening.",
            )

    ref_local_date: date = ref_utc.astimezone(tz).date()
    has_yesterday = bool(re.search(r"\byesterday\b", q_lower))
    has_today = bool(re.search(r"\btoday\b", q_lower))

    if has_yesterday and has_today:
        raise ScopeResolutionError(
            PlanStatus.NEEDS_CLARIFICATION,
            "Query mentions both 'today' and 'yesterday'; clarify the intended date.",
        )

    target_date: date | None = None
    day_phrase = ""
    if has_yesterday:
        target_date = ref_local_date - timedelta(days=1)
        day_phrase = "yesterday"
    elif has_today:
        target_date = ref_local_date
        day_phrase = "today"

    # Check explicit local HH:MM-HH:MM range (e.g. "between 01:30 and 02:30")
    range_match = _LOCAL_TIME_RANGE_RE.search(q_lower)
    if range_match:
        h1, m1, s1, h2, m2, s2 = range_match.groups()
        t_start = _parse_local_time_component(h1, m1, s1, range_match.group(0))
        t_end = _parse_local_time_component(h2, m2, s2, range_match.group(0))
        base_date = target_date or ref_local_date
        start_naive = datetime.combine(base_date, t_start)
        end_naive = datetime.combine(base_date, t_end)
        start_utc = resolve_local_datetime(start_naive, tz, dst_policy)
        end_utc = resolve_local_datetime(end_naive, tz, dst_policy)
        if start_utc >= end_utc:
            raise ScopeResolutionError(
                PlanStatus.NEEDS_CLARIFICATION,
                f"Parsed local time range {range_match.group(0)!r} has start >= end.",
            )
        return _ParsedQueryTime(
            start_utc=start_utc,
            end_utc=end_utc,
            label=_format_local_label(start_utc, end_utc, tz),
            matched_phrase=range_match.group(0),
        )

    matched_tod = [
        tod for tod in TIME_OF_DAY_WINDOWS if re.search(rf"\b{tod}\b", q_lower)
    ]
    if len(matched_tod) > 1:
        raise ScopeResolutionError(
            PlanStatus.NEEDS_CLARIFICATION,
            f"Query mentions multiple time-of-day windows ({', '.join(matched_tod)}); specify one window or explicit timestamps.",
        )

    if matched_tod:
        tod = matched_tod[0]
        win_start, win_end = TIME_OF_DAY_WINDOWS[tod]
        base_date = target_date or ref_local_date
        start_utc = resolve_local_datetime(datetime.combine(base_date, win_start), tz, dst_policy)
        end_utc = resolve_local_datetime(datetime.combine(base_date, win_end), tz, dst_policy)
        phrase = f"{day_phrase} {tod}".strip()
        return _ParsedQueryTime(
            start_utc=start_utc,
            end_utc=end_utc,
            label=_format_local_label(start_utc, end_utc, tz),
            matched_phrase=phrase,
        )

    if target_date is not None:
        start_utc = resolve_local_datetime(datetime.combine(target_date, time.min), tz, dst_policy)
        end_utc = resolve_local_datetime(
            datetime.combine(target_date + timedelta(days=1), time.min), tz, dst_policy
        )
        return _ParsedQueryTime(
            start_utc=start_utc,
            end_utc=end_utc,
            label=_format_local_label(start_utc, end_utc, tz),
            matched_phrase=day_phrase,
        )

    return None


def resolve_time_interval(
    request: SearchRequest,
    *,
    now: datetime,
    facility_timezone: str | None = None,
    retention_days: int | None = None,
    default_window_hours: int | None = None,
) -> tuple[TimeIntervalUTC, tuple[ScopeConflict, ...], tuple[str, ...]]:
    """Resolve the half-open UTC interval [start_utc, end_utc) with retention clamping and conflict checks."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Reference clock 'now' must be timezone-aware")

    tz = resolve_facility_timezone(facility_timezone)
    ref_utc = now.astimezone(UTC)
    eff_retention_days = retention_days if retention_days is not None else settings.search_retention_days
    eff_default_hours = (
        default_window_hours if default_window_hours is not None else settings.search_default_window_hours
    )
    retention_floor_utc = ref_utc - timedelta(days=eff_retention_days)

    conflicts: list[ScopeConflict] = []
    warnings: list[str] = []

    parsed_query_time: _ParsedQueryTime | None = None
    has_explicit_time = request.start_at is not None or request.end_at is not None

    # Parse query time even when explicit filters exist so we can surface conflicts,
    # unless query-time parsing itself fails while explicit filters already provide valid bounds.
    try:
        parsed_query_time = _parse_query_time(
            request.query, ref_utc, tz, request.dst_disambiguation
        )
    except ScopeResolutionError:
        if not has_explicit_time:
            raise

    if has_explicit_time:
        end_utc = request.end_at.astimezone(UTC) if request.end_at is not None else ref_utc
        if request.start_at is not None:
            start_utc = request.start_at.astimezone(UTC)
        else:
            start_utc = max(end_utc - timedelta(hours=eff_default_hours), retention_floor_utc)
        if start_utc >= end_utc:
            raise ScopeResolutionError(
                PlanStatus.NEEDS_CLARIFICATION,
                "Resolved time interval has start_utc >= end_utc; check explicit start_at/end_at bounds.",
            )
        source: str = "explicit_filter"
        if parsed_query_time is not None and (
            parsed_query_time.start_utc != start_utc or parsed_query_time.end_utc != end_utc
        ):
            conflicts.append(
                ScopeConflict(
                    field="time",
                    filter_value=_format_local_label(start_utc, end_utc, tz),
                    query_value=f"{parsed_query_time.matched_phrase} ({parsed_query_time.label})",
                    resolution="explicit_filter_precedence",
                    message=(
                        f"Explicit time filter takes precedence over query phrase "
                        f"{parsed_query_time.matched_phrase!r}."
                    ),
                )
            )
    elif parsed_query_time is not None:
        start_utc = parsed_query_time.start_utc
        end_utc = parsed_query_time.end_utc
        source = "query_text"
    else:
        end_utc = ref_utc
        start_utc = ref_utc - timedelta(hours=eff_default_hours)
        source = "default_last_24h"

    clamped = False
    if end_utc <= retention_floor_utc:
        raise ScopeResolutionError(
            PlanStatus.NEEDS_CLARIFICATION,
            f"Requested time interval ends at {end_utc.isoformat()}, which is outside the "
            f"{eff_retention_days}-day retention window (floor {retention_floor_utc.isoformat()}).",
        )
    if start_utc < retention_floor_utc:
        start_utc = retention_floor_utc
        clamped = True
        warnings.append(
            f"Start time clamped to configured {eff_retention_days}-day retention floor "
            f"({retention_floor_utc.isoformat()})."
        )

    interval = TimeIntervalUTC(
        start_utc=start_utc,
        end_utc=end_utc,
        source=source,  # type: ignore[arg-type]
        clamped_to_retention=clamped,
        retention_floor_utc=retention_floor_utc,
        facility_timezone=tz.key,
        local_label=_format_local_label(start_utc, end_utc, tz),
    )
    return interval, tuple(conflicts), tuple(warnings)


def _match_cameras_in_query(
    query: str,
    cameras: list[CameraDescriptor],
) -> list[CameraDescriptor]:
    q_norm = f" {normalize_alias(query)} "
    matches: list[CameraDescriptor] = []
    for cam in cameras:
        candidates = [cam.name, cam.camera_id, *cam.aliases]
        matched = False
        for alias in candidates:
            alias_norm = normalize_alias(alias)
            if len(alias_norm) < 2:
                continue
            if f" {alias_norm} " in q_norm or re.search(rf"\b{re.escape(alias_norm)}\b", q_norm):
                matched = True
                break
        if matched:
            matches.append(cam)
    return matches


def _has_unresolved_camera_mention(
    query: str,
    matched_cameras: list[CameraDescriptor],
) -> bool:
    """Return True if query contains an explicit 'camera/cam <X>' mention not covered by matched_cameras."""
    matched_norms = [
        normalize_alias(alias)
        for cam in matched_cameras
        for alias in (cam.name, cam.camera_id, *cam.aliases)
        if alias
    ]
    for match in _EXPLICIT_CAMERA_MENTION_RE.finditer(query):
        mention_norm = normalize_alias(match.group(0))
        if not any(mention_norm in cand or cand in mention_norm for cand in matched_norms):
            return True
    return False


def resolve_camera_scope(
    request: SearchRequest,
    *,
    principal: PrincipalContext,
    cameras: list[CameraDescriptor],
) -> tuple[list[CameraDescriptor], str, tuple[ScopeConflict, ...]]:
    """Resolve authorized cameras first, then apply explicit camera_ids or query-text aliases."""
    authorized_id_set = set(principal.authorized_camera_ids)
    authorized_cameras = [c for c in cameras if c.enabled and c.camera_id in authorized_id_set]
    unauthorized_cameras = [c for c in cameras if c.enabled and c.camera_id not in authorized_id_set]

    if not authorized_cameras:
        raise ScopeResolutionError(
            PlanStatus.NO_AUTHORIZED_CAMERAS,
            "No authorized cameras are available for this caller.",
        )

    auth_by_id = {c.camera_id: c for c in authorized_cameras}
    conflicts: list[ScopeConflict] = []

    if request.camera_ids is not None:
        missing_or_unauth = [cid for cid in request.camera_ids if cid not in auth_by_id]
        if missing_or_unauth:
            raise ScopeResolutionError(
                PlanStatus.UNAUTHORIZED,
                "One or more requested cameras are not authorized or unavailable.",
            )
        selected = [auth_by_id[cid] for cid in request.camera_ids]
        query_matches = _match_cameras_in_query(request.query, authorized_cameras)
        selected_ids = {c.camera_id for c in selected}
        if query_matches and {c.camera_id for c in query_matches} != selected_ids:
            conflicts.append(
                ScopeConflict(
                    field="camera",
                    filter_value=", ".join(c.name for c in selected),
                    query_value=", ".join(c.name for c in query_matches),
                    resolution="explicit_filter_precedence",
                    message="Explicit camera_ids filter takes precedence over camera mention in query text.",
                )
            )
        return selected, "explicit_filter", tuple(conflicts)

    # No explicit camera_ids: check query text against authorized cameras, then unauthorized/unknown.
    # Reject mixed authorized + unavailable (inaccessible or unknown) camera references identically.
    auth_matches = _match_cameras_in_query(request.query, authorized_cameras)
    unauth_matches = _match_cameras_in_query(request.query, unauthorized_cameras)

    if unauth_matches or _has_unresolved_camera_mention(request.query, auth_matches):
        raise ScopeResolutionError(
            PlanStatus.UNAUTHORIZED,
            "One or more requested cameras are not authorized or unavailable.",
        )

    if len(auth_matches) > 1:
        names = ", ".join(f"{c.name} ({c.camera_id})" for c in auth_matches)
        raise ScopeResolutionError(
            PlanStatus.NEEDS_CLARIFICATION,
            f"Ambiguous camera reference in query; matched multiple cameras: {names}.",
        )

    if len(auth_matches) == 1:
        return auth_matches, "query_text", ()

    return authorized_cameras, "all_authorized", ()


def _match_zones_in_query(
    query: str,
    zones: list[ZoneDescriptor],
) -> list[ZoneDescriptor]:
    q_norm = f" {normalize_alias(query)} "
    matches: list[ZoneDescriptor] = []
    for zone in zones:
        candidates = [zone.name, *zone.aliases]
        matched = False
        for alias in candidates:
            alias_norm = normalize_alias(alias)
            if len(alias_norm) < 2:
                continue
            if f" {alias_norm} " in q_norm or re.search(rf"\b{re.escape(alias_norm)}\b", q_norm):
                matched = True
                break
        if matched:
            matches.append(zone)
    return matches


def _has_unresolved_zone_mention(
    query: str,
    matched_zones: list[ZoneDescriptor],
) -> bool:
    """Return True if query contains an explicit '<X> zone' mention not covered by matched_zones."""
    matched_norms = {
        normalize_alias(alias)
        for zone in matched_zones
        for alias in (zone.name, *zone.aliases)
        if alias
    }
    for match in _EXPLICIT_ZONE_MENTION_RE.finditer(query):
        parts = re.split(r"\b(?:and|or)\b", match.group(1), flags=re.IGNORECASE)
        for raw_part in parts:
            part_norm = normalize_alias(re.sub(r"^\s*the\s+", "", raw_part.strip(), flags=re.IGNORECASE))
            if not part_norm:
                continue
            if part_norm not in matched_norms:
                return True
    return False


def resolve_zone_scope(
    request: SearchRequest,
    *,
    applied_cameras: list[CameraDescriptor],
    zones: list[ZoneDescriptor],
    all_authorized_camera_ids: set[str],
) -> tuple[list[ZoneDescriptor], str, tuple[ScopeConflict, ...]]:
    """Resolve explicit zone_ids or query-text zone aliases within the applied camera scope."""
    applied_cam_ids = {c.camera_id for c in applied_cameras}
    scoped_zones = [z for z in zones if z.enabled and z.source_id in applied_cam_ids]
    scoped_by_id = {z.zone_id: z for z in scoped_zones}
    all_zone_by_id = {z.zone_id: z for z in zones if z.enabled}
    conflicts: list[ScopeConflict] = []

    if request.zone_ids is not None:
        selected: list[ZoneDescriptor] = []
        for zid in request.zone_ids:
            if zid in scoped_by_id:
                selected.append(scoped_by_id[zid])
            elif zid in all_zone_by_id and all_zone_by_id[zid].source_id in all_authorized_camera_ids:
                raise ScopeResolutionError(
                    PlanStatus.NEEDS_CLARIFICATION,
                    "One or more requested zones do not belong to the selected cameras.",
                )
            else:
                # Treat unknown zones and zones on unauthorized cameras identically
                # so callers cannot probe inaccessible zone IDs.
                raise ScopeResolutionError(
                    PlanStatus.UNAUTHORIZED,
                    "One or more requested zones are not authorized or unavailable.",
                )

        query_matches = _match_zones_in_query(request.query, scoped_zones)
        selected_ids = {z.zone_id for z in selected}
        if query_matches and {z.zone_id for z in query_matches} != selected_ids:
            conflicts.append(
                ScopeConflict(
                    field="zone",
                    filter_value=", ".join(z.name for z in selected),
                    query_value=", ".join(z.name for z in query_matches),
                    resolution="explicit_filter_precedence",
                    message="Explicit zone_ids filter takes precedence over zone mention in query text.",
                )
            )
        return selected, "explicit_filter", tuple(conflicts)

    query_matches = _match_zones_in_query(request.query, scoped_zones)
    if _has_unresolved_zone_mention(request.query, query_matches):
        raise ScopeResolutionError(
            PlanStatus.NEEDS_CLARIFICATION,
            "One or more requested zones are unknown or unavailable for the selected cameras.",
        )

    if query_matches:
        # Check if the same normalized alias matched multiple zones across different cameras
        # vs distinct zone names (e.g. "from Pickup aisle to Exit aisle" is 2 distinct zones!)
        by_norm_name: dict[str, list[ZoneDescriptor]] = {}
        for z in query_matches:
            by_norm_name.setdefault(normalize_alias(z.name), []).append(z)
        ambiguous_groups = [grp for grp in by_norm_name.values() if len(grp) > 1]
        if ambiguous_groups:
            desc = ", ".join(
                f"{z.name} (camera={z.source_id}, zone_id={z.zone_id})"
                for grp in ambiguous_groups
                for z in grp
            )
            raise ScopeResolutionError(
                PlanStatus.NEEDS_CLARIFICATION,
                f"Ambiguous zone alias in query; select a camera or zone_id among: {desc}.",
            )
        return query_matches, "query_text", ()

    return [], "none", ()
