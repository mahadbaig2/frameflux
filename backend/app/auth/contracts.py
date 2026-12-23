"""Principal, RBAC role, and camera-scope contracts shared between J.1 and F.1/F.4."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.models import CameraPermission, VideoSource

Role = Literal["admin", "operator", "investigator"]
AuthMethod = Literal["session_cookie", "bearer_token", "test_override"]


@dataclass(frozen=True, slots=True)
class Principal:
    """Authenticated principal resolved per-request from server-side session state."""

    user_id: str
    username: str
    role: Role
    permitted_source_ids: frozenset[str] | None
    session_id: str | None = None
    auth_method: AuthMethod = "session_cookie"
    csrf_token: str | None = None
    expires_at: datetime | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    def can_access_source(self, source_id: str) -> bool:
        if self.is_admin:
            return True
        if self.permitted_source_ids is None:
            return False
        return source_id in self.permitted_source_ids

    def can_operate_sessions(self) -> bool:
        return self.role in ("admin", "operator")

    def can_export_cases(self) -> bool:
        return self.role in ("admin", "investigator")

    def can_manage_admin(self) -> bool:
        return self.role == "admin"


@dataclass(frozen=True, slots=True)
class ScopeResolutionResult:
    """Result of resolving requested camera IDs against a principal's live permissions."""

    authorized_source_ids: list[str]
    denied_source_ids: list[str]
    is_wildcard: bool


async def load_live_permitted_source_ids(db: AsyncSession, principal: Principal) -> frozenset[str] | None:
    """Return live permitted source IDs from the database (None for admin wildcard)."""
    if principal.is_admin:
        return None
    if principal.auth_method == "test_override" and principal.permitted_source_ids is not None:
        return principal.permitted_source_ids
    rows = (
        await db.execute(
            select(CameraPermission.source_id).where(CameraPermission.user_id == principal.user_id)
        )
    ).scalars().all()
    return frozenset(rows)


async def resolve_permitted_source_ids(
    db: AsyncSession,
    principal: Principal,
    requested_source_ids: Sequence[str] | None = None,
) -> ScopeResolutionResult:
    """F.1/F.4 scope contract: resolve authorized vs denied camera IDs from live permissions."""
    live_permitted = await load_live_permitted_source_ids(db, principal)
    existing_ids = set((await db.execute(select(VideoSource.id))).scalars().all())

    if requested_source_ids is None:
        if live_permitted is None:
            return ScopeResolutionResult(
                authorized_source_ids=sorted(existing_ids),
                denied_source_ids=[],
                is_wildcard=True,
            )
        allowed = sorted(sid for sid in live_permitted if sid in existing_ids)
        return ScopeResolutionResult(
            authorized_source_ids=allowed,
            denied_source_ids=[],
            is_wildcard=False,
        )

    authorized: list[str] = []
    denied: list[str] = []
    seen: set[str] = set()
    for sid in requested_source_ids:
        if sid in seen:
            continue
        seen.add(sid)
        if live_permitted is None or sid in live_permitted:
            authorized.append(sid)
        else:
            denied.append(sid)
    return ScopeResolutionResult(
        authorized_source_ids=authorized,
        denied_source_ids=denied,
        is_wildcard=live_permitted is None,
    )


async def check_search_job_access(
    db: AsyncSession,
    principal: Principal,
    *,
    job_owner_id: str,
    pinned_source_ids: Sequence[str],
) -> tuple[bool, list[str]]:
    """F.4 job/result/evidence contract: verify ownership and live camera permissions.

    Returns ``(allowed, revoked_source_ids)``. Admins may inspect any job; non-admins
    must own the job and retain live permission for every pinned source in the job scope.
    """
    if principal.is_admin:
        return True, []
    if principal.user_id != job_owner_id:
        return False, list(pinned_source_ids)
    scope = await resolve_permitted_source_ids(db, principal, pinned_source_ids)
    if scope.denied_source_ids:
        return False, scope.denied_source_ids
    return True, []
