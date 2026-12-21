"""FastAPI v1 router aggregation."""
from fastapi import APIRouter

from .auth import router as auth_router
from .events import router as events_router
from .evidence import router as evidence_router
from .health import router as health_router
from .pipelines import router as pipelines_router
from .recordings import router as recordings_router
from .sessions import router as sessions_router
from .sources import router as sources_router
from .warehouse import router as warehouse_router

api_router = APIRouter()
api_router.include_router(auth_router)
api_router.include_router(health_router)
api_router.include_router(sources_router)
api_router.include_router(sessions_router)
api_router.include_router(events_router)
api_router.include_router(evidence_router)
api_router.include_router(pipelines_router)
api_router.include_router(recordings_router)
api_router.include_router(warehouse_router)
