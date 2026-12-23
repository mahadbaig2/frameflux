"""Environment-based configuration for FrameFlux backend."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")


@dataclass(frozen=True, slots=True)
class Settings:
    """Application settings loaded from environment variables with safe local defaults."""

    app_name: str = "FrameFlux API"
    api_prefix: str = "/api/v1"
    host: str = os.getenv("FRAMEFLUX_HOST", "127.0.0.1")
    port: int = int(os.getenv("FRAMEFLUX_PORT", "8123"))

    # Database: PostgreSQL in production/Compose, SQLite async fallback for local zero-dependency dev
    database_url: str = os.getenv(
        "FRAMEFLUX_DATABASE_URL",
        "sqlite+aiosqlite:///./frameflux.db",
    )

    # Storage & Evidence
    evidence_dir: Path = Path(os.getenv("FRAMEFLUX_EVIDENCE_DIR", ".data/evidence"))
    uploads_dir: Path = Path(os.getenv("FRAMEFLUX_UPLOADS_DIR", ".data/uploads"))
    recordings_dir: Path = Path(os.getenv("FRAMEFLUX_RECORDINGS_DIR", ".data/recordings"))
    recordings_staging_dir: Path = Path(os.getenv("FRAMEFLUX_RECORDINGS_STAGING_DIR", ".data/recordings/.staging"))
    recordings_quarantine_dir: Path = Path(os.getenv("FRAMEFLUX_RECORDINGS_QUARANTINE_DIR", ".data/recordings/.quarantine"))
    recording_segment_seconds: int = int(os.getenv("FRAMEFLUX_RECORDING_SEGMENT_SECONDS", "60"))
    recording_min_free_bytes: int = int(os.getenv("FRAMEFLUX_RECORDING_MIN_FREE_BYTES", str(512 * 1024 * 1024)))
    recording_grace_seconds: int = int(os.getenv("FRAMEFLUX_RECORDING_GRACE_SECONDS", "30"))
    max_upload_bytes: int = int(os.getenv("FRAMEFLUX_MAX_UPLOAD_BYTES", str(100 * 1024 * 1024)))
    max_evidence_bytes: int = int(os.getenv("FRAMEFLUX_MAX_EVIDENCE_BYTES", str(2 * 1024 * 1024 * 1024)))
    event_retention_days: int = int(os.getenv("FRAMEFLUX_EVENT_RETENTION_DAYS", "30"))
    evidence_retention_days: int = int(os.getenv("FRAMEFLUX_EVIDENCE_RETENTION_DAYS", "7"))
    search_retention_days: int = int(
        os.getenv("FRAMEFLUX_SEARCH_RETENTION_DAYS", os.getenv("FRAMEFLUX_EVENT_RETENTION_DAYS", "30"))
    )
    search_default_window_hours: int = int(os.getenv("FRAMEFLUX_SEARCH_DEFAULT_WINDOW_HOURS", "24"))
    facility_timezone: str = os.getenv("FRAMEFLUX_FACILITY_TIMEZONE", "UTC")

    # Vision engine defaults
    default_model_id: str = os.getenv("FRAMEFLUX_DEFAULT_MODEL", "mobilenet-ssd")
    default_device: str = os.getenv("FRAMEFLUX_DEFAULT_DEVICE", "cpu")
    detector_backend: str = os.getenv("FRAMEFLUX_DETECTOR_BACKEND", "legacy")
    detector_release_id: str | None = os.getenv("FRAMEFLUX_DETECTOR_RELEASE_ID") or None
    roboflow_endpoint: str = os.getenv("FRAMEFLUX_ROBOFLOW_ENDPOINT", "http://127.0.0.1:9001")
    roboflow_model_id: str = os.getenv("FRAMEFLUX_ROBOFLOW_MODEL_ID", "rfdetr-nano")
    roboflow_timeout_s: float = float(os.getenv("FRAMEFLUX_ROBOFLOW_TIMEOUT_S", "10.0"))
    roboflow_api_key_env: str = os.getenv("FRAMEFLUX_ROBOFLOW_API_KEY_ENV", "ROBOFLOW_API_KEY")

    # LiveKit (optional local SFU)
    livekit_url: str = os.getenv("LIVEKIT_URL", "")
    livekit_api_key: str = os.getenv("LIVEKIT_API_KEY", "")
    livekit_api_secret: str = os.getenv("LIVEKIT_API_SECRET", "")

    # Allowed CORS/WebSocket origins
    allowed_origins: tuple[str, ...] = tuple(
        o.strip()
        for o in os.getenv(
            "FRAMEFLUX_ALLOWED_ORIGINS",
            "http://127.0.0.1:3000,http://localhost:3000",
        ).split(",")
        if o.strip()
    )

    # Authentication & session settings (J.1)
    session_ttl_seconds: int = int(os.getenv("FRAMEFLUX_SESSION_TTL_SECONDS", "28800"))
    session_cookie_name: str = os.getenv("FRAMEFLUX_SESSION_COOKIE_NAME", "ff_session")
    csrf_cookie_name: str = os.getenv("FRAMEFLUX_CSRF_COOKIE_NAME", "ff_csrf")
    cookie_secure: bool = os.getenv("FRAMEFLUX_COOKIE_SECURE", "false").strip().lower() in ("1", "true", "yes")
    login_rate_limit_attempts: int = int(os.getenv("FRAMEFLUX_LOGIN_RATE_LIMIT_ATTEMPTS", "5"))
    login_rate_limit_window_s: int = int(os.getenv("FRAMEFLUX_LOGIN_RATE_LIMIT_WINDOW_S", "60"))
    bootstrap_secret: str = os.getenv("FRAMEFLUX_BOOTSTRAP_SECRET", "")
    ws_reauth_interval_s: float = float(os.getenv("FRAMEFLUX_WS_REAUTH_INTERVAL_S", "5.0"))


settings = Settings()
