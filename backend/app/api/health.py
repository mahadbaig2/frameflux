"""Health, readiness, and observability metrics endpoints."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import settings
from backend.app.database import EventEvidence, TemporalEvent, VideoSource, get_db
from backend.app.streams import session_manager

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def liveness() -> dict[str, str]:
    return {"status": "alive", "service": settings.app_name}


@router.get("/health/ready")
async def readiness(db: AsyncSession = Depends(get_db)) -> dict[str, object]:
    db_ok = False
    try:
        await db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    mobilenet_ok = (
        Path(".models/deploy.prototxt").exists()
        and Path(".models/mobilenet_iter_73000.caffemodel").exists()
    )
    livekit_configured = bool(
        settings.livekit_url and settings.livekit_api_key and settings.livekit_api_secret
    )
    return {
        "status": "ready" if (db_ok and mobilenet_ok) else "degraded",
        "database": "connected" if db_ok else "unavailable",
        "mobilenet_ssd": "available" if mobilenet_ok else "missing_artifacts",
        "livekit": "configured" if livekit_configured else "unconfigured",
    }


@router.get("/metrics")
async def metrics(db: AsyncSession = Depends(get_db)) -> dict[str, object]:
    active = session_manager.list_active()
    total_events = (await db.execute(select(func.count()).select_from(TemporalEvent))).scalar_one()
    total_sources = (await db.execute(select(func.count()).select_from(VideoSource))).scalar_one()
    total_evidence = (await db.execute(select(func.count()).select_from(EventEvidence))).scalar_one()
    storage_bytes = (
        sum(p.stat().st_size for p in settings.evidence_dir.rglob("*") if p.is_file())
        if settings.evidence_dir.exists()
        else 0
    )

    return {
        "active_sessions": len(active),
        "sessions": active,
        "total_sources": total_sources,
        "total_events": total_events,
        "total_evidence": total_evidence,
        "evidence_storage_bytes": storage_bytes,
        "evidence_quota_bytes": settings.max_evidence_bytes,
    }


@router.get("/metrics/prometheus", response_class=PlainTextResponse)
async def prometheus_metrics(db: AsyncSession = Depends(get_db)) -> str:
    """Prometheus text exposition format with bounded, non-identifying labels."""
    active = session_manager.list_active()
    total_events = (await db.execute(select(func.count()).select_from(TemporalEvent))).scalar_one()
    total_sources = (await db.execute(select(func.count()).select_from(VideoSource))).scalar_one()
    total_evidence = (await db.execute(select(func.count()).select_from(EventEvidence))).scalar_one()
    storage_bytes = (
        sum(p.stat().st_size for p in settings.evidence_dir.rglob("*") if p.is_file())
        if settings.evidence_dir.exists()
        else 0
    )
    dropped = sum(int(s.get("dropped_frames", 0)) for s in active)
    lines = [
        "# HELP frameflux_active_sessions Number of active inference sessions",
        "# TYPE frameflux_active_sessions gauge",
        f"frameflux_active_sessions {len(active)}",
        "# HELP frameflux_total_sources Registered video sources",
        "# TYPE frameflux_total_sources gauge",
        f"frameflux_total_sources {total_sources}",
        "# HELP frameflux_total_events Persisted temporal events",
        "# TYPE frameflux_total_events counter",
        f"frameflux_total_events {total_events}",
        "# HELP frameflux_total_evidence Retained evidence records",
        "# TYPE frameflux_total_evidence gauge",
        f"frameflux_total_evidence {total_evidence}",
        "# HELP frameflux_evidence_storage_bytes Retained evidence disk usage in bytes",
        "# TYPE frameflux_evidence_storage_bytes gauge",
        f"frameflux_evidence_storage_bytes {storage_bytes}",
        "# HELP frameflux_dropped_frames Total dropped frames across active sessions",
        "# TYPE frameflux_dropped_frames counter",
        f"frameflux_dropped_frames {dropped}",
    ]
    return "\n".join(lines) + "\n"
