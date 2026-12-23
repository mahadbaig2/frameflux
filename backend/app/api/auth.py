"""Authentication, session lifecycle, user management, camera permissions, and audit log endpoints."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, desc, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.auth import (
    BootstrapConflictError,
    BootstrapValidationError,
    Principal,
    Role,
    bootstrap_admin,
    constant_time_equals,
    generate_csrf_token,
    generate_session_token,
    get_current_principal,
    hash_password,
    hash_session_token,
    login_rate_limiter,
    record_audit_log,
    require_admin,
    verify_password,
)
from backend.app.core import settings
from backend.app.database import AuditLog, AuthSession, CameraPermission, User, VideoSource, get_db

router = APIRouter(prefix="/auth", tags=["auth"])


class BootstrapRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=12, max_length=256)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class UserCreateRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=12, max_length=256)
    role: Role = "operator"
    permitted_source_ids: list[str] = Field(default_factory=list)


class UserUpdateRequest(BaseModel):
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=256)


class PermissionsReplaceRequest(BaseModel):
    source_ids: list[str] = Field(default_factory=list)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _serialize_user(user: User, permitted_source_ids: list[str] | None) -> dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "is_active": user.is_active,
        "permitted_source_ids": permitted_source_ids,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "updated_at": user.updated_at.isoformat() if user.updated_at else None,
    }


@router.post("/bootstrap", status_code=201)
async def bootstrap_initial_admin(
    payload: BootstrapRequest,
    request: Request,
    x_bootstrap_secret: str | None = Header(default=None, alias="X-Bootstrap-Secret"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """One-time admin bootstrap gated by FRAMEFLUX_BOOTSTRAP_SECRET."""
    ip = _client_ip(request)
    if not settings.bootstrap_secret or not x_bootstrap_secret or not constant_time_equals(
        x_bootstrap_secret, settings.bootstrap_secret
    ):
        await record_audit_log(
            db,
            action="auth.bootstrap_admin",
            resource_type="user",
            outcome="deny",
            actor_username=payload.username,
            detail="invalid_or_missing_bootstrap_secret",
            client_ip=ip,
            commit=True,
        )
        raise HTTPException(403, "Invalid or unconfigured bootstrap secret")

    try:
        user = await bootstrap_admin(
            db,
            username=payload.username,
            password=payload.password,
            client_ip=ip,
        )
    except BootstrapConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except BootstrapValidationError as exc:
        raise HTTPException(422, str(exc)) from exc

    return _serialize_user(user, None)


@router.post("/login")
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Authenticate credentials with Argon2id and issue an opaque server-side session."""
    ip = _client_ip(request)
    clean_user = payload.username.strip()
    rate_key = f"{ip}:{clean_user.lower()}"
    login_rate_limiter.max_attempts = settings.login_rate_limit_attempts
    login_rate_limiter.window_seconds = settings.login_rate_limit_window_s

    if login_rate_limiter.is_blocked(rate_key):
        await record_audit_log(
            db,
            action="auth.login",
            resource_type="session",
            outcome="deny",
            actor_username=clean_user,
            detail="rate_limited",
            client_ip=ip,
            commit=True,
        )
        raise HTTPException(429, "Too many failed login attempts; try again later")

    user = await db.scalar(select(User).where(User.username == clean_user))
    if user is None or not user.is_active or not verify_password(user.password_hash, payload.password):
        login_rate_limiter.record_failure(rate_key)
        await record_audit_log(
            db,
            action="auth.login",
            resource_type="session",
            outcome="deny",
            actor_user_id=user.id if user else None,
            actor_username=clean_user,
            detail="invalid_credentials_or_inactive",
            client_ip=ip,
            commit=True,
        )
        raise HTTPException(401, "Invalid username or password")

    login_rate_limiter.reset(rate_key)
    raw_token = generate_session_token()
    csrf_token = generate_csrf_token()
    now = datetime.now(UTC)
    expires_at = now + timedelta(seconds=settings.session_ttl_seconds)

    sess = AuthSession(
        user_id=user.id,
        token_hash=hash_session_token(raw_token),
        csrf_token=csrf_token,
        expires_at=expires_at,
        last_seen_at=now,
        client_ip=ip,
    )
    db.add(sess)
    await db.flush()
    await record_audit_log(
        db,
        action="auth.login",
        resource_type="session",
        resource_id=sess.id,
        outcome="success",
        actor_user_id=user.id,
        actor_username=user.username,
        client_ip=ip,
    )
    await db.commit()

    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.session_ttl_seconds,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.session_ttl_seconds,
        path="/",
    )

    permitted: list[str] | None = None
    if user.role != "admin":
        permitted = sorted(
            (
                await db.execute(
                    select(CameraPermission.source_id).where(CameraPermission.user_id == user.id)
                )
            )
            .scalars()
            .all()
        )

    return {
        "token_type": "bearer",
        "access_token": raw_token,
        "csrf_token": csrf_token,
        "expires_at": expires_at.isoformat(),
        "user": _serialize_user(user, permitted),
    }


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Revoke the active server-side session and clear auth cookies."""
    if principal.session_id:
        await db.execute(
            update(AuthSession)
            .where(AuthSession.id == principal.session_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
    await record_audit_log(
        db,
        action="auth.logout",
        resource_type="session",
        resource_id=principal.session_id,
        outcome="success",
        actor_user_id=principal.user_id,
        actor_username=principal.username,
        client_ip=_client_ip(request),
    )
    await db.commit()
    response.delete_cookie(settings.session_cookie_name, path="/")
    response.delete_cookie(settings.csrf_cookie_name, path="/")
    return {"status": "logged_out"}


@router.get("/me")
async def get_me(principal: Principal = Depends(get_current_principal)) -> dict[str, Any]:
    """Return the authenticated principal and live camera scope."""
    return {
        "user_id": principal.user_id,
        "username": principal.username,
        "role": principal.role,
        "is_admin": principal.is_admin,
        "permitted_source_ids": (
            None if principal.permitted_source_ids is None else sorted(principal.permitted_source_ids)
        ),
        "expires_at": principal.expires_at.isoformat() if principal.expires_at else None,
    }


async def _validate_source_ids(db: AsyncSession, source_ids: list[str]) -> list[str]:
    unique = list(dict.fromkeys(source_ids))
    if not unique:
        return []
    found = set(
        (await db.execute(select(VideoSource.id).where(VideoSource.id.in_(unique)))).scalars().all()
    )
    missing = [sid for sid in unique if sid not in found]
    if missing:
        raise HTTPException(404, f"Unknown video source(s): {', '.join(missing)}")
    return unique


@router.post("/users", status_code=201)
async def create_user(
    payload: UserCreateRequest,
    request: Request,
    admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Admin-only user creation with Argon2id password hashing and optional camera grants."""
    clean_username = payload.username.strip()
    if len(clean_username) < 3:
        raise HTTPException(422, "Username must be at least 3 characters")
    source_ids = await _validate_source_ids(db, payload.permitted_source_ids)

    user = User(
        username=clean_username,
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, f"Username '{clean_username}' already exists") from exc

    if user.role != "admin":
        for sid in source_ids:
            db.add(CameraPermission(user_id=user.id, source_id=sid, granted_by=admin.user_id))

    await record_audit_log(
        db,
        action="user.create",
        resource_type="user",
        resource_id=user.id,
        outcome="success",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        detail=f"role={user.role} cameras={len(source_ids)}",
        client_ip=_client_ip(request),
    )
    await db.commit()
    await db.refresh(user)
    return _serialize_user(user, None if user.role == "admin" else sorted(source_ids))


@router.get("/users")
async def list_users(
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Admin-only listing of users and their permitted camera IDs (hashes never returned)."""
    users = (await db.execute(select(User).order_by(User.created_at.asc()))).scalars().all()
    perms = (await db.execute(select(CameraPermission))).scalars().all()
    by_user: dict[str, list[str]] = {}
    for perm in perms:
        by_user.setdefault(perm.user_id, []).append(perm.source_id)
    return [
        _serialize_user(u, None if u.role == "admin" else sorted(by_user.get(u.id, [])))
        for u in users
    ]


@router.patch("/users/{user_id}")
async def update_user(
    user_id: str,
    payload: UserUpdateRequest,
    request: Request,
    admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Admin-only user update; deactivating or rotating password revokes active sessions."""
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")

    revoke_sessions = False
    if payload.role is not None:
        user.role = payload.role
    if payload.is_active is not None:
        user.is_active = payload.is_active
        if not payload.is_active:
            revoke_sessions = True
    if payload.password is not None:
        user.password_hash = hash_password(payload.password)
        revoke_sessions = True

    if revoke_sessions:
        await db.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )

    await record_audit_log(
        db,
        action="user.update",
        resource_type="user",
        resource_id=user.id,
        outcome="success",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        detail=f"role={user.role} active={user.is_active} sessions_revoked={revoke_sessions}",
        client_ip=_client_ip(request),
    )
    await db.commit()
    await db.refresh(user)
    permitted = None
    if user.role != "admin":
        permitted = sorted(
            (await db.execute(select(CameraPermission.source_id).where(CameraPermission.user_id == user.id)))
            .scalars()
            .all()
        )
    return _serialize_user(user, permitted)


@router.get("/users/{user_id}/permissions")
async def get_user_permissions(
    user_id: str,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return camera permissions for a user (admin or self)."""
    if not principal.is_admin and principal.user_id != user_id:
        raise HTTPException(403, "Insufficient role permissions")
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    if user.role == "admin":
        return {"user_id": user_id, "role": user.role, "permitted_source_ids": None}
    rows = sorted(
        (await db.execute(select(CameraPermission.source_id).where(CameraPermission.user_id == user_id)))
        .scalars()
        .all()
    )
    return {"user_id": user_id, "role": user.role, "permitted_source_ids": rows}


@router.put("/users/{user_id}/permissions")
async def replace_user_permissions(
    user_id: str,
    payload: PermissionsReplaceRequest,
    request: Request,
    admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Replace the set of permitted camera IDs for a non-admin user."""
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    source_ids = await _validate_source_ids(db, payload.source_ids)

    await db.execute(delete(CameraPermission).where(CameraPermission.user_id == user_id))
    for sid in source_ids:
        db.add(CameraPermission(user_id=user_id, source_id=sid, granted_by=admin.user_id))

    await record_audit_log(
        db,
        action="camera_permission.replace",
        resource_type="user",
        resource_id=user_id,
        outcome="success",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        detail=f"cameras={len(source_ids)}",
        client_ip=_client_ip(request),
    )
    await db.commit()
    return {"user_id": user_id, "permitted_source_ids": sorted(source_ids)}


@router.post("/users/{user_id}/permissions/{source_id}", status_code=201)
async def grant_camera_permission(
    user_id: str,
    source_id: str,
    request: Request,
    admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Grant camera access to a user (idempotent)."""
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    source = await db.get(VideoSource, source_id)
    if source is None:
        raise HTTPException(404, "Source not found")

    existing = await db.scalar(
        select(CameraPermission).where(
            CameraPermission.user_id == user_id,
            CameraPermission.source_id == source_id,
        )
    )
    if existing is None:
        db.add(CameraPermission(user_id=user_id, source_id=source_id, granted_by=admin.user_id))

    await record_audit_log(
        db,
        action="camera_permission.grant",
        resource_type="video_source",
        resource_id=source_id,
        outcome="success",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        detail=f"target_user_id={user_id}",
        client_ip=_client_ip(request),
    )
    await db.commit()
    return {"user_id": user_id, "source_id": source_id, "granted": True}


@router.delete("/users/{user_id}/permissions/{source_id}", status_code=204)
async def revoke_camera_permission(
    user_id: str,
    source_id: str,
    request: Request,
    admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Revoke camera access from a user; takes effect immediately on next request."""
    await db.execute(
        delete(CameraPermission).where(
            CameraPermission.user_id == user_id,
            CameraPermission.source_id == source_id,
        )
    )
    await record_audit_log(
        db,
        action="camera_permission.revoke",
        resource_type="video_source",
        resource_id=source_id,
        outcome="success",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        detail=f"target_user_id={user_id}",
        client_ip=_client_ip(request),
    )
    await db.commit()


@router.post("/users/{user_id}/revoke-sessions")
async def revoke_user_sessions(
    user_id: str,
    request: Request,
    admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Revoke all active sessions for a user."""
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    res = await db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    await record_audit_log(
        db,
        action="session.revoke_all",
        resource_type="user",
        resource_id=user_id,
        outcome="success",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        detail=f"revoked={res.rowcount}",
        client_ip=_client_ip(request),
    )
    await db.commit()
    return {"user_id": user_id, "revoked_count": int(res.rowcount or 0)}


@router.get("/audit-logs")
async def list_audit_logs(
    action: str | None = None,
    actor_user_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    _admin: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Admin-only security audit log query."""
    stmt = select(AuditLog).order_by(desc(AuditLog.created_at)).limit(limit)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if actor_user_id:
        stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": r.id,
            "actor_user_id": r.actor_user_id,
            "actor_username": r.actor_username,
            "action": r.action,
            "resource_type": r.resource_type,
            "resource_id": r.resource_id,
            "outcome": r.outcome,
            "detail": r.detail,
            "client_ip": r.client_ip,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
