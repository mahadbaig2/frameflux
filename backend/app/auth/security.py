"""Maintained password hashing (Argon2id), opaque session tokens, rate limiting, and audit logging."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.models import AuditLog

_PASSWORD_HASHER = PasswordHasher()


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _PASSWORD_HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _PASSWORD_HASHER.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def generate_session_token() -> str:
    """Generate a high-entropy opaque session token."""
    return secrets.token_urlsafe(32)


def generate_csrf_token() -> str:
    """Generate a per-session CSRF token."""
    return secrets.token_urlsafe(24)


def hash_session_token(token: str) -> str:
    """Return SHA-256 hex digest of an opaque session token for server-side lookup."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    """Constant-time string comparison for CSRF tokens and bootstrap secrets."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


class LoginRateLimiter:
    """Thread-safe sliding-window login failure rate limiter."""

    def __init__(self, max_attempts: int = 5, window_seconds: int = 60) -> None:
        self.max_attempts = max(1, max_attempts)
        self.window_seconds = max(1, window_seconds)
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        q = self._failures[key]
        cutoff = now - self.window_seconds
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def is_blocked(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._prune(key, now)
            return len(q) >= self.max_attempts

    def record_failure(self, key: str) -> int:
        now = time.monotonic()
        with self._lock:
            q = self._prune(key, now)
            q.append(now)
            return len(q)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def clear_all(self) -> None:
        with self._lock:
            self._failures.clear()


login_rate_limiter = LoginRateLimiter()


async def record_audit_log(
    db: AsyncSession,
    *,
    action: str,
    resource_type: str,
    outcome: str,
    actor_user_id: str | None = None,
    actor_username: str | None = None,
    resource_id: str | None = None,
    detail: str = "",
    client_ip: str | None = None,
    commit: bool = False,
) -> AuditLog:
    """Persist an audit log entry without recording credentials or footage."""
    entry = AuditLog(
        actor_user_id=actor_user_id,
        actor_username=actor_username,
        action=action[:64],
        resource_type=resource_type[:64],
        resource_id=resource_id[:128] if resource_id else None,
        outcome=outcome[:32],
        detail=detail[:256],
        client_ip=client_ip[:64] if client_ip else None,
    )
    db.add(entry)
    if commit:
        await db.commit()
    return entry
