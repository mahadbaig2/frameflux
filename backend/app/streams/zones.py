"""Source-scoped zone persistence, immutable revision hashing, and effective zone loading."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database import SourceZone, SourceZoneRevision, VideoSource
from vision.contracts import AnchorPolicy, BoundaryPolicy, NormalizedPoint, ZoneConfig, ZoneKind


def compute_geometry_sha256(
    *,
    kind: str,
    points: list[dict[str, float]],
    classes: list[str],
    min_dwell_ms: int,
    confirm_samples: int,
    anchor_policy: str,
    boundary_policy: str,
    enabled: bool,
) -> str:
    """Compute a deterministic SHA-256 digest for an immutable zone revision."""
    payload = {
        "kind": kind,
        "points": points,
        "classes": classes,
        "min_dwell_ms": min_dwell_ms,
        "confirm_samples": confirm_samples,
        "anchor_policy": anchor_policy,
        "boundary_policy": boundary_policy,
        "enabled": enabled,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def serialize_zone_revision(rev: SourceZoneRevision) -> dict[str, Any]:
    """Serialize an immutable SourceZoneRevision for API responses."""
    return {
        "id": rev.id,
        "zone_id": rev.zone_id,
        "source_id": rev.source_id,
        "revision": rev.revision,
        "parent_revision": rev.parent_revision,
        "name": rev.name,
        "kind": rev.kind,
        "points": list(rev.points_json or []),
        "classes": list(rev.classes_json or []),
        "min_dwell_ms": rev.min_dwell_ms,
        "confirm_samples": rev.confirm_samples,
        "anchor_policy": rev.anchor_policy,
        "boundary_policy": rev.boundary_policy,
        "enabled": rev.enabled,
        "geometry_sha256": rev.geometry_sha256,
        "created_at": rev.created_at.isoformat() if rev.created_at else None,
    }


def serialize_source_zone(zone: SourceZone, rev: SourceZoneRevision) -> dict[str, Any]:
    """Serialize a SourceZone together with its active revision geometry."""
    return {
        "zone_id": zone.id,
        "source_id": zone.source_id,
        "name": zone.name,
        "kind": zone.kind,
        "current_revision": zone.current_revision,
        "parent_revision": rev.parent_revision,
        "enabled": zone.enabled,
        "points": list(rev.points_json or []),
        "classes": list(rev.classes_json or []),
        "min_dwell_ms": rev.min_dwell_ms,
        "confirm_samples": rev.confirm_samples,
        "anchor_policy": rev.anchor_policy,
        "boundary_policy": rev.boundary_policy,
        "geometry_sha256": rev.geometry_sha256,
        "created_at": zone.created_at.isoformat() if zone.created_at else None,
        "updated_at": zone.updated_at.isoformat() if zone.updated_at else None,
    }


def revision_to_zone_config(rev: SourceZoneRevision) -> ZoneConfig:
    """Convert a persisted immutable SourceZoneRevision to a runtime ZoneConfig."""
    kind: ZoneKind = rev.kind  # type: ignore[assignment]
    anchor: AnchorPolicy = rev.anchor_policy  # type: ignore[assignment]
    boundary: BoundaryPolicy = rev.boundary_policy  # type: ignore[assignment]
    return ZoneConfig(
        id=rev.zone_id,
        name=rev.name,
        kind=kind,
        revision=rev.revision,
        enabled=rev.enabled,
        points=[NormalizedPoint(x=p["x"], y=p["y"]) for p in (rev.points_json or [])],
        classes=list(rev.classes_json or []),
        min_dwell_ms=rev.min_dwell_ms,
        confirm_samples=rev.confirm_samples,
        anchor_policy=anchor,
        boundary_policy=boundary,
    )


async def load_effective_zones_for_source(db: AsyncSession, source: VideoSource) -> list[ZoneConfig]:
    """Load enabled persisted zone revisions for a source, falling back to legacy config_json zones."""
    zones = (
        await db.execute(
            select(SourceZone).where(SourceZone.source_id == source.id).order_by(SourceZone.created_at.asc())
        )
    ).scalars().all()
    if zones:
        result: list[ZoneConfig] = []
        for zone in zones:
            if not zone.enabled:
                continue
            rev = await db.scalar(
                select(SourceZoneRevision).where(
                    SourceZoneRevision.zone_id == zone.id,
                    SourceZoneRevision.revision == zone.current_revision,
                )
            )
            if rev is not None and rev.enabled:
                result.append(revision_to_zone_config(rev))
        return result

    cfg = source.config_json or {}
    return [ZoneConfig.model_validate(z) for z in cfg.get("zones", [])]
