"""Video source registration, configuration versioning, and bounded file uploads."""
from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import settings
from backend.app.database import VideoSource, get_db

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
    return {
        "id": row.id,
        "owner_id": row.owner_id,
        "name": row.name,
        "source_type": row.source_type,
        "uri": row.uri,
        "status": row.status,
        "config_revision": row.config_revision,
        "config": row.config_json or {},
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.get("/sources")
async def list_sources(db: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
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
async def create_source(payload: SourceCreate, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    if payload.source_type in ("rtsp", "rtmp") and payload.uri:
        lowered = payload.uri.lower()
        if not (lowered.startswith("rtsp://") or lowered.startswith("rtmp://")):
            raise HTTPException(422, "RTSP/RTMP source URI must start with rtsp:// or rtmp://")
    row = VideoSource(
        id=str(uuid4()),
        name=payload.name,
        source_type=payload.source_type,
        uri=payload.uri,
        status="idle",
        config_revision=1,
        config_json=payload.config,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _serialize_source(row)


@router.get("/sources/{source_id}")
async def get_source(source_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    return _serialize_source(row)


@router.patch("/sources/{source_id}")
async def update_source(
    source_id: str, payload: SourceUpdate, db: AsyncSession = Depends(get_db)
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
async def delete_source(source_id: str, db: AsyncSession = Depends(get_db)) -> None:
    row = await db.get(VideoSource, source_id)
    if row is None:
        raise HTTPException(404, "Source not found")
    await db.delete(row)
    await db.commit()


@router.post("/uploads", status_code=201)
async def upload_video(file: UploadFile = File(...)) -> dict[str, Any]:
    """Validate and store a bounded local video file in private uploads storage."""
    allowed_types = {"video/mp4", "video/webm", "video/quicktime", "application/octet-stream"}
    if file.content_type and file.content_type not in allowed_types:
        raise HTTPException(415, f"Unsupported media type: {file.content_type}")

    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    upload_id = str(uuid4())
    dest = settings.uploads_dir / f"{upload_id}.mp4"

    total = 0
    with dest.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            total += len(chunk)
            if total > settings.max_upload_bytes:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(413, f"File exceeds maximum size of {settings.max_upload_bytes} bytes")
            out.write(chunk)

    return {
        "upload_id": upload_id,
        "filename": (file.filename or "upload.mp4")[:180],
        "size_bytes": total,
    }
