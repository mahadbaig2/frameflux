"""FrameFlux Control Plane FastAPI application."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import update

from backend.app.api import api_router
from backend.app.core import settings
from backend.app.database import AsyncSessionLocal, StreamSession, VideoSource, init_db
from backend.app.media.archive import reconcile_archive
from backend.app.media.recorder import archive_recorder_manager
from backend.app.streams import rtsp_source_manager, session_manager


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    async with AsyncSessionLocal() as db:
        await db.execute(update(StreamSession).where(StreamSession.stopped_at.is_(None)).values(
            stopped_at=datetime.now(UTC), status="interrupted", termination_reason="api_restart"))
        await db.execute(
            update(VideoSource)
            .where(VideoSource.status.in_(["connecting", "running", "reconnecting", "offline"]))
            .values(status="idle")
        )
        await db.commit()
        await reconcile_archive(
            db,
            recordings_dir=settings.recordings_dir,
            staging_dir=settings.recordings_staging_dir,
            quarantine_dir=settings.recordings_quarantine_dir,
            grace_seconds=0,
        )
    session_manager.prewarm()
    try:
        yield
    finally:
        await archive_recorder_manager.shutdown_all()
        await rtsp_source_manager.shutdown_all()
        await session_manager.shutdown_all()


app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.api_prefix)
