"""One-time admin bootstrap helper and CLI entrypoint (no default password)."""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database import AsyncSessionLocal, User, init_db

from .security import hash_password, record_audit_log

MIN_PASSWORD_LENGTH = 12


class BootstrapConflictError(RuntimeError):
    """Raised when attempting to bootstrap when an admin user already exists."""


class BootstrapValidationError(ValueError):
    """Raised when bootstrap username or password violates policy."""


async def bootstrap_admin(
    db: AsyncSession,
    *,
    username: str,
    password: str,
    client_ip: str | None = None,
) -> User:
    """Create the initial admin account if and only if no admin exists yet."""
    clean_user = username.strip()
    if len(clean_user) < 3 or len(clean_user) > 64:
        raise BootstrapValidationError("Username must be between 3 and 64 characters")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise BootstrapValidationError(f"Admin password must be at least {MIN_PASSWORD_LENGTH} characters")

    existing_admin = await db.scalar(select(User).where(User.role == "admin").limit(1))
    if existing_admin is not None:
        raise BootstrapConflictError("Admin account already exists; bootstrap disabled")

    existing_user = await db.scalar(select(User).where(User.username == clean_user).limit(1))
    if existing_user is not None:
        raise BootstrapConflictError(f"Username '{clean_user}' already exists")

    user = User(
        username=clean_user,
        password_hash=hash_password(password),
        role="admin",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    await record_audit_log(
        db,
        action="auth.bootstrap_admin",
        resource_type="user",
        resource_id=user.id,
        outcome="success",
        actor_user_id=user.id,
        actor_username=user.username,
        client_ip=client_ip,
    )
    await db.commit()
    await db.refresh(user)
    return user


async def _cli_main(username: str, password: str) -> None:
    await init_db()
    async with AsyncSessionLocal() as db:
        user = await bootstrap_admin(db, username=username, password=password)
        print(f"Bootstrapped admin user id={user.id} username={user.username}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap initial FrameFlux admin user.")
    parser.add_argument("--username", default=os.getenv("FRAMEFLUX_BOOTSTRAP_ADMIN_USERNAME", ""))
    parser.add_argument("--password-env", default="FRAMEFLUX_BOOTSTRAP_ADMIN_PASSWORD")
    args = parser.parse_args()

    password = os.getenv(args.password_env, "")
    if not args.username or not password:
        print(
            "Provide --username (or FRAMEFLUX_BOOTSTRAP_ADMIN_USERNAME) and password via "
            f"{args.password_env}.",
            file=sys.stderr,
        )
        return 2

    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(_cli_main(args.username, password))
    else:
        asyncio.run(_cli_main(args.username, password))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
