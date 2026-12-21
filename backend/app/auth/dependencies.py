"""FastAPI and WebSocket authentication, CSRF, and camera-scope dependencies."""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Request, WebSocket
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core import settings
from backend.app.database import AuthSession, CameraPermission, User, get_db
from backend.app.media.timestamps import ensure_utc

from .contracts import Principal, Role, load_live_permitted_source_ids
from .security import constant_time_equals, hash_session_token, record_audit_log

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _extract_token_from_headers_and_cookies(
    authorization: str | None,
    cookie_token: str | None,
) -> tuple[str | None, str]:
    if authorization and authorization.lower().startswith("bearer "):
        tok = authorization[7:].strip()
        if tok:
            return tok, "bearer_token"
    if cookie_token:
        return cookie_token, "session_cookie"
    return None, "session_cookie"


async def _resolve_principal_from_token(
    db: AsyncSession,
    raw_token: str,
    auth_method: str,
    *,
    touch: bool = True,
) -> Principal | None:
    token_hash = hash_session_token(raw_token)
    row = (
        await db.execute(
            select(AuthSession, User)
            .join(User, AuthSession.user_id == User.id)
            .where(AuthSession.token_hash == token_hash)
        )
    ).first()
    if row is None:
        return None
    sess, user = row
    now = datetime.now(UTC)
    if sess.revoked_at is not None or not user.is_active:
        return None
    if ensure_utc(sess.expires_at) <= now:
        return None

    if touch:
        sess.last_seen_at = now
        await db.commit()

    permitted: frozenset[str] | None = None
    if user.role != "admin":
        perm_rows = (
            await db.execute(
                select(CameraPermission.source_id).where(CameraPermission.user_id == user.id)
            )
        ).scalars().all()
        permitted = frozenset(perm_rows)

    return Principal(
        user_id=user.id,
        username=user.username,
        role=user.role,  # type: ignore[arg-type]
        permitted_source_ids=permitted,
        session_id=sess.id,
        auth_method=auth_method,  # type: ignore[arg-type]
        csrf_token=sess.csrf_token,
        expires_at=ensure_utc(sess.expires_at),
    )


async def get_current_principal(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Principal:
    """Resolve and validate the authenticated principal from Bearer token or HttpOnly session cookie."""
    raw_token, auth_method = _extract_token_from_headers_and_cookies(
        request.headers.get("authorization"),
        request.cookies.get(settings.session_cookie_name),
    )
    if not raw_token:
        raise HTTPException(401, "Authentication required")

    principal = await _resolve_principal_from_token(db, raw_token, auth_method, touch=True)
    if principal is None:
        raise HTTPException(401, "Session is invalid, expired, or revoked")

    if auth_method == "session_cookie" and request.method.upper() not in _SAFE_METHODS:
        csrf_header = request.headers.get("x-csrf-token", "")
        if not principal.csrf_token or not csrf_header or not constant_time_equals(csrf_header, principal.csrf_token):
            await record_audit_log(
                db,
                action="auth.csrf_denied",
                resource_type="session",
                resource_id=principal.session_id,
                outcome="deny",
                actor_user_id=principal.user_id,
                actor_username=principal.username,
                detail=f"{request.method} {request.url.path}",
                client_ip=request.client.host if request.client else None,
                commit=True,
            )
            raise HTTPException(403, "CSRF token missing or invalid")

    return principal


def require_roles(*allowed_roles: Role):
    """Dependency enforcing that the authenticated principal holds one of ``allowed_roles``."""

    async def _dep(
        request: Request,
        principal: Principal = Depends(get_current_principal),
        db: AsyncSession = Depends(get_db),
    ) -> Principal:
        if principal.role not in allowed_roles:
            await record_audit_log(
                db,
                action="rbac.denied",
                resource_type="endpoint",
                resource_id=request.url.path,
                outcome="deny",
                actor_user_id=principal.user_id,
                actor_username=principal.username,
                detail=f"role={principal.role} required={','.join(allowed_roles)}",
                client_ip=request.client.host if request.client else None,
                commit=True,
            )
            raise HTTPException(403, "Insufficient role permissions")
        return principal

    return _dep


require_admin = require_roles("admin")
require_operator_or_admin = require_roles("admin", "operator")
require_any_authenticated = require_roles("admin", "operator", "investigator")


async def require_source_access(
    db: AsyncSession,
    principal: Principal,
    source_id: str,
    *,
    allowed_roles: tuple[Role, ...] = ("admin", "operator", "investigator"),
    action: str = "source.access",
    client_ip: str | None = None,
) -> None:
    """Enforce role and live per-camera permission for ``source_id``."""
    if principal.role not in allowed_roles:
        await record_audit_log(
            db,
            action=action,
            resource_type="video_source",
            resource_id=source_id,
            outcome="deny",
            actor_user_id=principal.user_id,
            actor_username=principal.username,
            detail=f"role={principal.role} not in {allowed_roles}",
            client_ip=client_ip,
            commit=True,
        )
        raise HTTPException(403, "Insufficient role permissions")

    if principal.is_admin:
        return

    live_permitted = await load_live_permitted_source_ids(db, principal)
    if live_permitted is None or source_id in live_permitted:
        return

    await record_audit_log(
        db,
        action=action,
        resource_type="video_source",
        resource_id=source_id,
        outcome="deny",
        actor_user_id=principal.user_id,
        actor_username=principal.username,
        detail="camera_permission_denied",
        client_ip=client_ip,
        commit=True,
    )
    raise HTTPException(403, "Access denied for this camera source")


async def authenticate_websocket(websocket: WebSocket, db: AsyncSession) -> Principal | None:
    """Authenticate a WebSocket connection from session cookie or Authorization header."""
    raw_token, auth_method = _extract_token_from_headers_and_cookies(
        websocket.headers.get("authorization"),
        websocket.cookies.get(settings.session_cookie_name),
    )
    if not raw_token:
        return None
    return await _resolve_principal_from_token(db, raw_token, auth_method, touch=False)
