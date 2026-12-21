"""Video source registration, configuration versioning, and bounded file uploads."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

import av
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.auth import (
    Principal,
    require_admin,
    require_any_authenticated,
    require_operator_or_admin,
    require_source_access,
)
from backend.app.core import settings
from backend.app.database import (
    AsyncSessionLocal,
    SourceZone,
    SourceZoneRevision,
    StreamSession,
    TemporalEvent,
    UploadAsset,
    VideoSource,
    get_db,
)
from backend.app.database.models import SessionMedia, WarehouseScan
from backend.app.media.contracts import SourceAdmissionError
from backend.app.media.recorder import archive_recorder_manager
from backend.app.streams import rtsp_source_manager
from backend.app.streams.rtsp import (
    RtspAdmissionPolicy,
    RtspSourceConfig,
    SourceConflictError,
    probe_rtsp_stream,
    redact_rtsp_url,
    sanitize_error,
    validate_rtsp_target,
)
from backend.app.streams.zones import (
    compute_geometry_sha256,
    serialize_source_zone,
    serialize_zone_revision,
)
from vision.contracts import AnchorPolicy, BoundaryPolicy, NormalizedPoint, ZoneKind, validate_polygon_points

router = APIRouter(tags=["sources"])


class SourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    source_type: Literal["demo", "file", "webcam", "screen", "rtsp", "rtmp"]
    uri: str | None = Field(default=None, max_length=500)
    config: dict[str, Any] = Field(default_factory=dict)


class SourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    expected_revision: int = Field(ge=1)
    config: dict[str, Any] = Field(default_factory=dict)


def _serialize_source(row: VideoSource) -> dict[str, Any]:
    cfg = dict(row.config_json or {})
    for sensitive_key in ("password", "rtsp_password", "credentials"):
        cfg.pop(sensitive_key, None)
    return {
        "id": row.id,
        "owner_id": row.owner_id,
        "name": row.name,
        "source_type": row.source_type,
        "uri": redact_rtsp_url(row.uri) if row.uri else row.uri,
        "status": row.status,
        "config_revision": row.config_revision,
        "config": cfg,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.get("/sources")
async def list_sources(
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    if not principal.is_admin:
        permitted = sorted(principal.permitted_source_ids or ())
        if not permitted:
            return []
        rows = (
            await db.execute(
                select(VideoSource)
                .where(VideoSource.id.in_(permitted))
                .order_by(VideoSource.created_at.desc())
            )
        ).scalars().all()
        return [_serialize_source(r) for r in rows]

    rows = (await db.execute(select(VideoSource).order_by(VideoSource.created_at.desc()))).scalars().all()
    if not rows:
        demo = VideoSource(
            id=str(uuid4()),
            name="City traffic (Demo)",
            source_type="demo",
            uri="/demo.mp4",
            status="idle",
            config_revision=1,
            config_json={
                "model_id": settings.default_model_id,
                "threshold": 0.55,
                "fps": 5,
                "save_evidence": False,
                "zones": [],
                "lines": [],
            },
        )
        db.add(demo)
        await db.commit()
        await db.refresh(demo)
        rows = [demo]
    return [_serialize_source(r) for r in rows]


@router.post("/sources", status_code=201)
async def create_source(
    payload: SourceCreate,
    admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stored_uri = payload.uri
    if payload.source_type == "rtsp":
        if not payload.uri:
            raise HTTPException(422, "RTSP source requires a valid rtsp:// URI")
        try:
            validate_rtsp_target(payload.uri, RtspAdmissionPolicy())
        except SourceAdmissionError as exc:
            raise HTTPException(422, sanitize_error(str(exc))) from exc
        stored_uri = redact_rtsp_url(payload.uri)
    elif payload.source_type == "rtmp" and payload.uri:
        if not payload.uri.lower().startswith("rtmp://"):
            raise HTTPException(422, "RTMP source URI must start with rtmp://")
    row = VideoSource(
        id=str(uuid4()),
        owner_id=admin.username,
        name=payload.name,
        source_type=payload.source_type,
        uri=stored_uri,
        status="idle",
        config_revision=1,
        config_json=payload.config,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _serialize_source(row)


@router.get("/sources/{source_id}")
async def get_source(
    source_id: str,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await require_source_access(db, principal, source_id, action="source.read")
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    return _serialize_source(row)


@router.patch("/sources/{source_id}")
async def update_source(
    source_id: str,
    payload: SourceUpdate,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    if row.config_revision != payload.expected_revision:
        raise HTTPException(
            409,
            f"Configuration version conflict: expected {payload.expected_revision}, current {row.config_revision}",
        )
    if payload.name is not None:
        row.name = payload.name
    merged = dict(row.config_json or {})
    merged.update(payload.config)
    row.config_json = merged
    row.config_revision += 1
    await db.commit()
    await db.refresh(row)
    return _serialize_source(row)


@router.delete("/sources/{source_id}", status_code=204)
async def delete_source(
    source_id: str,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    await archive_recorder_manager.stop_recording(source_id)
    await rtsp_source_manager.stop_source(source_id)
    entry_ids = select(TemporalEvent.id).where(TemporalEvent.stream_id == source_id)
    await db.execute(delete(WarehouseScan).where(WarehouseScan.entry_event_id.in_(entry_ids)))
    await db.delete(row)
    await db.commit()


@router.post("/sources/{source_id}/connection-test")
async def test_source_connection(
    source_id: str,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Bounded admin RTSP connection probe."""
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    if row.source_type != "rtsp" or not row.uri:
        raise HTTPException(422, "Connection test is supported only for configured RTSP sources")
    cfg = row.config_json or {}
    timeout_s = float(cfg.get("probe_timeout_s", 15.0))
    secret_ref = cfg.get("secret_ref")
    synthetic_replay = bool(cfg.get("synthetic_replay", False))
    try:
        res = await asyncio.to_thread(
            probe_rtsp_stream,
            row.uri,
            secret_ref=secret_ref,
            policy=RtspAdmissionPolicy(),
            timeout_s=min(max(timeout_s, 1.0), 30.0),
            synthetic_replay=synthetic_replay,
        )
    except SourceAdmissionError as exc:
        raise HTTPException(422, sanitize_error(str(exc))) from exc
    return {
        "source_id": source_id,
        "ok": res.ok,
        "codec": res.codec,
        "width": res.width,
        "height": res.height,
        "fps": res.fps,
        "clock_quality": res.clock_quality.value,
        "error": res.error,
        "latency_ms": res.latency_ms,
    }


@router.post("/sources/{source_id}/rtsp/start", status_code=202)
async def start_rtsp_source(
    source_id: str,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Start isolated RTSP reader lifecycle for a configured source."""
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    if row.source_type != "rtsp" or not row.uri:
        raise HTTPException(422, "Source is not an RTSP source")
    cfg = row.config_json or {}
    rtsp_cfg = RtspSourceConfig(
        url=row.uri,
        secret_ref=cfg.get("secret_ref"),
        connect_timeout_s=float(cfg.get("connect_timeout_s", 5.0)),
        read_timeout_s=float(cfg.get("read_timeout_s", 5.0)),
        probe_timeout_s=float(cfg.get("probe_timeout_s", 10.0)),
        synthetic_replay=bool(cfg.get("synthetic_replay", False)),
    )

    async def _sync_state(new_state: Any, _err: str | None) -> None:
        async with AsyncSessionLocal() as sdb:
            src_row = await sdb.get(VideoSource, source_id)
            if src_row is not None:
                src_row.status = new_state.value
                await sdb.commit()

    try:
        runner = await rtsp_source_manager.start_source(
            UUID(row.id),
            rtsp_cfg,
            policy=RtspAdmissionPolicy(),
            on_state_change=_sync_state,
        )
    except SourceConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except SourceAdmissionError as exc:
        raise HTTPException(422, sanitize_error(str(exc))) from exc

    row.status = runner.state.value
    await db.commit()
    return runner.status_dict()


@router.post("/sources/{source_id}/rtsp/stop")
async def stop_rtsp_source(
    source_id: str,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Idempotently stop the RTSP reader lifecycle for a configured source."""
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    await archive_recorder_manager.stop_recording(source_id)
    await rtsp_source_manager.stop_source(source_id)
    row.status = "stopped"
    await db.commit()
    return {"source_id": source_id, "state": "stopped"}


@router.get("/sources/{source_id}/rtsp/status")
async def get_rtsp_source_status(
    source_id: str,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return current RTSP lifecycle status, metrics, and sanitized failure reason."""
    await require_source_access(db, principal, source_id, action="source.rtsp_status")
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    runner = rtsp_source_manager.get(source_id)
    if runner is not None:
        return runner.status_dict()
    return {"source_id": source_id, "state": row.status}


def upload_path(upload_id: UUID | None) -> Path:
    path = settings.uploads_dir / f"{upload_id}.mp4"
    if not upload_id or not path.is_file() or time.time() - path.stat().st_mtime > 3600:
        raise HTTPException(404, "File missing or expired")
    return path


@router.get("/uploads/{upload_id}")
async def read_upload(
    upload_id: UUID,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
):
    if not principal.is_admin:
        asset = await db.get(UploadAsset, str(upload_id))
        is_owner = asset is not None and asset.uploaded_by == principal.user_id
        if not is_owner:
            linked_sources = (
                await db.execute(
                    select(StreamSession.source_id)
                    .join(SessionMedia, SessionMedia.session_id == StreamSession.id)
                    .where(SessionMedia.upload_id == str(upload_id))
                )
            ).scalars().all()
            if not any(principal.can_access_source(sid) for sid in linked_sources):
                raise HTTPException(403, "Access denied for this upload")
    return FileResponse(upload_path(upload_id), media_type="video/mp4",
                        headers={"Cache-Control": "private, no-store"})


def validate_video(path):
    with av.open(str(path)) as container:
        if "mp4" not in container.format.name or len(container.streams) != 1:
            raise ValueError("Use a video-only MP4")
        stream = container.streams.video[0]
        if (stream.codec_context.name != "h264" or stream.codec_context.width > 1920 or stream.codec_context.height > 1080
                or not stream.average_rate or stream.average_rate > 60):
            raise ValueError("Use H.264 up to 1080p60")
        period = 1 / stream.average_rate
        count = 0
        for count, frame in enumerate(container.decode(stream), 1):
            if (count > 18000 or frame.time is None or frame.time > 300 or frame.rotation
                    or abs(frame.time - (count-1)*period) > 0.002
                    or (frame.width, frame.height) != (stream.codec_context.width, stream.codec_context.height)):
                raise ValueError("Use an upright constant-rate video up to five minutes")
        if not count or count * period > 300:
            raise ValueError("Empty or too long")


@router.post("/uploads", status_code=201)
async def upload_video(
    file: UploadFile = File(...),
    principal: Principal = Depends(require_operator_or_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    for old in settings.uploads_dir.glob("*.mp4"):
        if time.time() - old.stat().st_mtime > 3600:
            try:
                old.unlink(missing_ok=True)
            except PermissionError:
                pass
    upload_id = str(uuid4())
    dest = settings.uploads_dir / f"{upload_id}.mp4"
    total = 0
    try:
        with dest.open("xb") as out:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > settings.max_upload_bytes:
                    raise HTTPException(413, "File exceeds upload limit")
                out.write(chunk)
        await asyncio.to_thread(validate_video, dest)
    except (ValueError, IndexError, av.error.FFmpegError) as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(422, "Expected video-only constant-rate H.264 MP4, up to 1080p60 and 5 min") from exc
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    safe_name = (file.filename or "upload.mp4")[:180]
    db.add(UploadAsset(id=upload_id, uploaded_by=principal.user_id, filename=safe_name, byte_size=total))
    await db.commit()
    return {"upload_id": upload_id, "filename": safe_name, "size_bytes": total}


class ZoneCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: ZoneKind = "general"
    points: list[NormalizedPoint] = Field(min_length=3)
    classes: list[str] = Field(default_factory=list)
    min_dwell_ms: int = Field(default=0, ge=0)
    confirm_samples: int = Field(default=2, ge=1, le=20)
    anchor_policy: AnchorPolicy = "bottom_center"
    boundary_policy: BoundaryPolicy = "inclusive_edge"
    enabled: bool = True

    @field_validator("points")
    @classmethod
    def check_polygon(cls, v: list[NormalizedPoint]) -> list[NormalizedPoint]:
        return validate_polygon_points(v)


class ZoneUpdate(BaseModel):
    expected_revision: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=100)
    kind: ZoneKind | None = None
    points: list[NormalizedPoint] | None = Field(default=None, min_length=3)
    classes: list[str] | None = None
    min_dwell_ms: int | None = Field(default=None, ge=0)
    confirm_samples: int | None = Field(default=None, ge=1, le=20)
    anchor_policy: AnchorPolicy | None = None
    boundary_policy: BoundaryPolicy | None = None
    enabled: bool | None = None

    @field_validator("points")
    @classmethod
    def check_polygon(cls, v: list[NormalizedPoint] | None) -> list[NormalizedPoint] | None:
        if v is None:
            return None
        return validate_polygon_points(v)


@router.get("/sources/{source_id}/zones")
async def list_source_zones(
    source_id: str,
    include_disabled: bool = False,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    await require_source_access(db, principal, source_id, action="zone.list")
    source = await db.get(VideoSource, source_id)
    if source is None:
        raise HTTPException(404, "Source not found")
    stmt = select(SourceZone).where(SourceZone.source_id == source_id)
    if not include_disabled:
        stmt = stmt.where(SourceZone.enabled.is_(True))
    zones = (await db.execute(stmt.order_by(SourceZone.created_at.asc()))).scalars().all()
    out: list[dict[str, Any]] = []
    for zone in zones:
        rev = await db.scalar(
            select(SourceZoneRevision).where(
                SourceZoneRevision.zone_id == zone.id,
                SourceZoneRevision.revision == zone.current_revision,
            )
        )
        if rev is not None:
            out.append(serialize_source_zone(zone, rev))
    return out


@router.post("/sources/{source_id}/zones", status_code=201)
async def create_source_zone(
    source_id: str,
    payload: ZoneCreate,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    source = await db.get(VideoSource, source_id)
    if source is None:
        raise HTTPException(404, "Source not found")
    zone_id = str(uuid4())
    pts = [{"x": p.x, "y": p.y} for p in payload.points]
    geom_sha = compute_geometry_sha256(
        kind=payload.kind,
        points=pts,
        classes=payload.classes,
        min_dwell_ms=payload.min_dwell_ms,
        confirm_samples=payload.confirm_samples,
        anchor_policy=payload.anchor_policy,
        boundary_policy=payload.boundary_policy,
        enabled=payload.enabled,
    )
    zone = SourceZone(
        id=zone_id,
        source_id=source_id,
        name=payload.name,
        kind=payload.kind,
        current_revision=1,
        enabled=payload.enabled,
    )
    rev = SourceZoneRevision(
        id=str(uuid4()),
        zone_id=zone_id,
        source_id=source_id,
        revision=1,
        parent_revision=None,
        name=payload.name,
        kind=payload.kind,
        points_json=pts,
        classes_json=list(payload.classes),
        min_dwell_ms=payload.min_dwell_ms,
        confirm_samples=payload.confirm_samples,
        anchor_policy=payload.anchor_policy,
        boundary_policy=payload.boundary_policy,
        enabled=payload.enabled,
        geometry_sha256=geom_sha,
    )
    db.add(zone)
    db.add(rev)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, f"Zone name {payload.name!r} already exists for source {source_id}") from exc
    await db.refresh(zone)
    await db.refresh(rev)
    return serialize_source_zone(zone, rev)


@router.get("/sources/{source_id}/zones/{zone_id}")
async def get_source_zone(
    source_id: str,
    zone_id: str,
    revision: int | None = None,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await require_source_access(db, principal, source_id, action="zone.read")
    zone = await db.scalar(select(SourceZone).where(SourceZone.id == zone_id, SourceZone.source_id == source_id))
    if zone is None:
        raise HTTPException(404, "Zone not found for source")
    target_rev = revision if revision is not None else zone.current_revision
    rev = await db.scalar(
        select(SourceZoneRevision).where(
            SourceZoneRevision.zone_id == zone.id,
            SourceZoneRevision.source_id == source_id,
            SourceZoneRevision.revision == target_rev,
        )
    )
    if rev is None:
        raise HTTPException(404, f"Zone revision {target_rev} not found")
    if revision is not None:
        return serialize_zone_revision(rev)
    return serialize_source_zone(zone, rev)


@router.get("/sources/{source_id}/zones/{zone_id}/revisions")
async def list_source_zone_revisions(
    source_id: str,
    zone_id: str,
    principal: Principal = Depends(require_any_authenticated),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    await require_source_access(db, principal, source_id, action="zone.revisions")
    zone = await db.scalar(select(SourceZone).where(SourceZone.id == zone_id, SourceZone.source_id == source_id))
    if zone is None:
        raise HTTPException(404, "Zone not found for source")
    revs = (
        await db.execute(
            select(SourceZoneRevision)
            .where(SourceZoneRevision.zone_id == zone.id, SourceZoneRevision.source_id == source_id)
            .order_by(SourceZoneRevision.revision.asc())
        )
    ).scalars().all()
    return [serialize_zone_revision(r) for r in revs]


@router.patch("/sources/{source_id}/zones/{zone_id}")
async def update_source_zone(
    source_id: str,
    zone_id: str,
    payload: ZoneUpdate,
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    zone = await db.scalar(select(SourceZone).where(SourceZone.id == zone_id, SourceZone.source_id == source_id))
    if zone is None:
        raise HTTPException(404, "Zone not found for source")
    if zone.current_revision != payload.expected_revision:
        raise HTTPException(
            409,
            f"Zone revision conflict: expected {payload.expected_revision}, current {zone.current_revision}",
        )
    prev_rev = await db.scalar(
        select(SourceZoneRevision).where(
            SourceZoneRevision.zone_id == zone.id,
            SourceZoneRevision.revision == payload.expected_revision,
        )
    )
    if prev_rev is None:
        raise HTTPException(404, "Current zone revision missing")

    new_name = payload.name if payload.name is not None else prev_rev.name
    new_kind = payload.kind if payload.kind is not None else prev_rev.kind
    new_pts = [{"x": p.x, "y": p.y} for p in payload.points] if payload.points is not None else list(prev_rev.points_json)
    new_classes = list(payload.classes) if payload.classes is not None else list(prev_rev.classes_json)
    new_dwell = payload.min_dwell_ms if payload.min_dwell_ms is not None else prev_rev.min_dwell_ms
    new_confirm = payload.confirm_samples if payload.confirm_samples is not None else prev_rev.confirm_samples
    new_anchor = payload.anchor_policy if payload.anchor_policy is not None else prev_rev.anchor_policy
    new_boundary = payload.boundary_policy if payload.boundary_policy is not None else prev_rev.boundary_policy
    new_enabled = payload.enabled if payload.enabled is not None else prev_rev.enabled
    new_rev_num = payload.expected_revision + 1

    geom_sha = compute_geometry_sha256(
        kind=new_kind,
        points=new_pts,
        classes=new_classes,
        min_dwell_ms=new_dwell,
        confirm_samples=new_confirm,
        anchor_policy=new_anchor,
        boundary_policy=new_boundary,
        enabled=new_enabled,
    )

    try:
        res = await db.execute(
            update(SourceZone)
            .where(
                SourceZone.id == zone_id,
                SourceZone.source_id == source_id,
                SourceZone.current_revision == payload.expected_revision,
            )
            .values(
                name=new_name,
                kind=new_kind,
                current_revision=new_rev_num,
                enabled=new_enabled,
            )
        )
        if res.rowcount != 1:
            await db.rollback()
            raise HTTPException(409, "Zone revision conflict due to concurrent update")
        new_rev = SourceZoneRevision(
            id=str(uuid4()),
            zone_id=zone_id,
            source_id=source_id,
            revision=new_rev_num,
            parent_revision=payload.expected_revision,
            name=new_name,
            kind=new_kind,
            points_json=new_pts,
            classes_json=new_classes,
            min_dwell_ms=new_dwell,
            confirm_samples=new_confirm,
            anchor_policy=new_anchor,
            boundary_policy=new_boundary,
            enabled=new_enabled,
            geometry_sha256=geom_sha,
        )
        db.add(new_rev)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, f"Zone name {new_name!r} already exists for source {source_id}") from exc

    await db.refresh(zone)
    await db.refresh(new_rev)
    return serialize_source_zone(zone, new_rev)
