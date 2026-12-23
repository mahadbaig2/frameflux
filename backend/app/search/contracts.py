"""Typed query planning and scope contracts for FrameFlux warehouse search (Milestone F.1)."""
from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")


def _validate_identifier(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned or not _ID_PATTERN.match(cleaned):
        raise ValueError(
            f"{field_name} entries must be 1-64 characters matching [A-Za-z0-9_.:-], got {value!r}"
        )
    return cleaned


class DstDisambiguationPolicy(StrEnum):
    """Policy for resolving ambiguous or nonexistent local wall-clock times."""

    RAISE = "raise"
    EARLIEST = "earliest"
    LATEST = "latest"


class PlanStatus(StrEnum):
    """Outcome of F.1 search query planning and scope resolution."""

    READY = "ready"
    NEEDS_CLARIFICATION = "needs_clarification"
    UNSUPPORTED_INTENT = "unsupported_intent"
    UNAUTHORIZED = "unauthorized"
    NO_AUTHORIZED_CAMERAS = "no_authorized_cameras"


class SearchRequest(BaseModel):
    """Validated warehouse search request distinct from legacy /api/v1/search."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: str = Field(min_length=1, max_length=1000)
    camera_ids: list[str] | None = Field(default=None, max_length=100)
    zone_ids: list[str] | None = Field(default=None, max_length=100)
    start_at: datetime | None = None
    end_at: datetime | None = None
    reference_image_id: str | None = Field(default=None, min_length=1, max_length=64)
    verify: bool = False
    limit: int = Field(default=20, ge=1, le=50)
    dst_disambiguation: DstDisambiguationPolicy = DstDisambiguationPolicy.RAISE

    @field_validator("query")
    @classmethod
    def validate_query_non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("query must not be blank")
        return v

    @field_validator("camera_ids")
    @classmethod
    def validate_camera_ids(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        if len(v) == 0:
            raise ValueError("camera_ids must not be an empty list; omit the field for all authorized cameras")
        return list(dict.fromkeys(_validate_identifier(item, "camera_ids") for item in v))

    @field_validator("zone_ids")
    @classmethod
    def validate_zone_ids(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        if len(v) == 0:
            raise ValueError("zone_ids must not be an empty list; omit the field for unconstrained zones")
        return list(dict.fromkeys(_validate_identifier(item, "zone_ids") for item in v))

    @field_validator("reference_image_id")
    @classmethod
    def validate_reference_image_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_identifier(v, "reference_image_id")

    @field_validator("start_at", "end_at")
    @classmethod
    def validate_aware_timestamp(cls, v: datetime | None) -> datetime | None:
        if v is None:
            return None
        if v.tzinfo is None or v.utcoffset() is None:
            raise ValueError("explicit timestamps must be timezone-aware ISO-8601 datetimes")
        return v

    @model_validator(mode="after")
    def validate_time_bounds(self) -> SearchRequest:
        if self.start_at is not None and self.end_at is not None and self.start_at >= self.end_at:
            raise ValueError("start_at must be strictly earlier than end_at")
        return self


class PrincipalContext(BaseModel):
    """Caller authorization boundary supplied to the planner before retrieval."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    principal_id: str = Field(min_length=1, max_length=128)
    authorized_camera_ids: tuple[str, ...] = ()
    is_admin: bool = False


class CameraDescriptor(BaseModel):
    """Configured camera metadata used for deterministic alias and ID resolution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    camera_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    aliases: tuple[str, ...] = ()
    enabled: bool = True


class ZoneDescriptor(BaseModel):
    """Configured source-scoped zone metadata used for deterministic alias and ID resolution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    zone_id: str = Field(min_length=1, max_length=64)
    source_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    kind: str = Field(default="general", min_length=1, max_length=32)
    aliases: tuple[str, ...] = ()
    enabled: bool = True


class TimeIntervalUTC(BaseModel):
    """Half-open UTC interval [start_utc, end_utc) with local display metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start_utc: datetime
    end_utc: datetime
    source: Literal["explicit_filter", "query_text", "default_last_24h"]
    clamped_to_retention: bool = False
    retention_floor_utc: datetime | None = None
    facility_timezone: str
    local_label: str

    @model_validator(mode="after")
    def validate_utc_interval(self) -> TimeIntervalUTC:
        if self.start_utc.tzinfo is None or self.end_utc.tzinfo is None:
            raise ValueError("TimeIntervalUTC bounds must be timezone-aware")
        if self.start_utc >= self.end_utc:
            raise ValueError("TimeIntervalUTC requires start_utc < end_utc")
        return self


class ScopeConflict(BaseModel):
    """Conflict detected between explicit UI/API filters and natural-language query text."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    field: Literal["time", "camera", "zone"]
    filter_value: str
    query_value: str
    resolution: Literal["explicit_filter_precedence", "clarification_required"]
    message: str


class ResolutionDetails(BaseModel):
    """Operator-visible summary of the resolved search scope for UI chips and diagnostics."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    applied_camera_ids: tuple[str, ...]
    applied_camera_names: tuple[str, ...]
    camera_source: Literal["explicit_filter", "query_text", "all_authorized"]
    applied_zone_ids: tuple[str, ...] = ()
    applied_zone_names: tuple[str, ...] = ()
    zone_source: Literal["explicit_filter", "query_text", "none"] = "none"
    time_interval: TimeIntervalUTC
    conflicts: tuple[ScopeConflict, ...] = ()
    warnings: tuple[str, ...] = ()


class SearchPlan(BaseModel):
    """Validated, immutable search plan consumed by F.2 retrieval channels."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    plan_version: Literal["f1.v1"] = "f1.v1"
    status: PlanStatus
    executable: bool
    raw_query: str
    semantic_query: str
    lexical_hints: tuple[str, ...] = ()
    event_type_hints: tuple[str, ...] = ()
    needs_temporal_verification: bool = False
    temporal_verification_reasons: tuple[str, ...] = ()
    time_interval: TimeIntervalUTC | None = None
    authorized_camera_ids: tuple[str, ...] = ()
    resolved_zone_ids: tuple[str, ...] = ()
    resolution_details: ResolutionDetails | None = None
    clarification_reason: str | None = None
    unsupported_intent_reason: str | None = None
    reference_image_id: str | None = None
    verify_requested: bool = False
    limit: int = Field(default=20, ge=1, le=50)
