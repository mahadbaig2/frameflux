"""FrameFlux Control Plane FastAPI application."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api import api_router
from backend.app.core import settings
from backend.app.database import init_db
from backend.app.streams import session_manager


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    session_manager.prewarm()
    try:
        yield
    finally:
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
