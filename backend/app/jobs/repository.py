"""Transactional durable IndexJob repository with SKIP LOCKED claiming and lease fencing."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.models import IndexJob, Recording


class JobError(RuntimeError):
    """Base error for durable index job operations."""


class JobNotFoundError(JobError):
    """Raised when a requested index job or recording does not exist."""


class InvalidJobStateError(JobError):
    """Raised when a recording or job is not in a valid state for the operation."""


class StaleLeaseError(JobError):
    """Raised when a worker attempts an update with an expired, revoked, or mismatched lease_token."""


def _utcnow(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    return now if now.tzinfo is not None else now.replace(tzinfo=UTC)


def _dialect_name(db: AsyncSession) -> str:
    try:
        return db.get_bind().dialect.name
    except Exception:
        return "sqlite"


def _bind_dt(dt: datetime, db: AsyncSession) -> datetime:
    utc_dt = _utcnow(dt)
    if _dialect_name(db) == "sqlite":
        return utc_dt.replace(tzinfo=None)
    return utc_dt


def _active_lease_predicate(job_id: str, lease_token: str, ref_now: datetime):
    """Atomic write predicate: lease is active iff status='running', token matches, and lease_expires_at > ref_now."""
    return and_(
        IndexJob.id == job_id,
        IndexJob.status == "running",
        IndexJob.lease_token == lease_token,
        IndexJob.lease_expires_at.is_not(None),
        IndexJob.lease_expires_at > ref_now,
    )


def make_idempotency_key(recording_id: str, pipeline_version: str) -> str:
    """Canonical idempotency key for archive indexing jobs."""
    return f"{recording_id}:{pipeline_version}"


async def get_job(db: AsyncSession, job_id: str) -> IndexJob:
    """Fetch an IndexJob by ID or raise JobNotFoundError."""
    row = await db.get(IndexJob, job_id)
    if row is None:
        raise JobNotFoundError(f"Index job {job_id} not found")
    return row


async def enqueue_index_job(
    db: AsyncSession,
    recording_id: str,
    *,
    pipeline_version: str = "warehouse-v1",
    max_attempts: int = 3,
    now: datetime | None = None,
) -> IndexJob:
    """Idempotently enqueue an IndexJob for a ready recording under concurrency."""
    rec = await db.get(Recording, recording_id)
    if rec is None:
        raise JobNotFoundError(f"Recording {recording_id} not found")
    if rec.status != "ready":
        raise InvalidJobStateError(f"Recording {recording_id} is not ready (status={rec.status})")

    ref_now = _bind_dt(_utcnow(now), db)
    ikey = make_idempotency_key(recording_id, pipeline_version)
    values = {
        "id": str(uuid4()),
        "source_id": rec.source_id,
        "recording_id": recording_id,
        "idempotency_key": ikey,
        "pipeline_version": pipeline_version,
        "status": "pending",
        "attempt_count": 0,
        "max_attempts": max(1, max_attempts),
        "cursor_us": 0,
        "available_at": ref_now,
        "created_at": ref_now,
        "updated_at": ref_now,
    }

    dialect = _dialect_name(db)
    if dialect == "postgresql":
        stmt = pg_insert(IndexJob).values(**values).on_conflict_do_nothing(index_elements=["idempotency_key"])
    else:
        stmt = sqlite_insert(IndexJob).values(**values).on_conflict_do_nothing(index_elements=["idempotency_key"])

    await db.execute(stmt)
    await db.commit()

    row = await db.scalar(select(IndexJob).where(IndexJob.idempotency_key == ikey))
    assert row is not None
    return row


async def claim_next_job(
    db: AsyncSession,
    worker_id: str,
    *,
    lease_seconds: int = 30,
    now: datetime | None = None,
) -> IndexJob | None:
    """Exhaust expired max-attempt jobs, then claim one due job via FOR UPDATE SKIP LOCKED on PostgreSQL."""
    ref_now = _bind_dt(_utcnow(now), db)

    # Transition expired running jobs that have already exhausted max_attempts to terminal 'failed'
    await db.execute(
        update(IndexJob)
        .where(
            IndexJob.status == "running",
            IndexJob.lease_expires_at.is_not(None),
            IndexJob.lease_expires_at <= ref_now,
            IndexJob.attempt_count >= IndexJob.max_attempts,
        )
        .values(
            status="failed",
            lease_owner=None,
            lease_token=None,
            lease_expires_at=None,
            error_code="lease_attempts_exhausted",
            error_message="Exceeded max_attempts after repeated lease expiry",
            completed_at=ref_now,
            updated_at=ref_now,
        )
    )

    stmt = (
        select(IndexJob)
        .where(
            IndexJob.attempt_count < IndexJob.max_attempts,
            or_(
                and_(IndexJob.status == "pending", IndexJob.available_at <= ref_now),
                and_(
                    IndexJob.status == "running",
                    IndexJob.lease_expires_at.is_not(None),
                    IndexJob.lease_expires_at <= ref_now,
                ),
            ),
        )
        .order_by(IndexJob.available_at.asc(), IndexJob.created_at.asc())
        .limit(1)
    )
    if _dialect_name(db) == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)

    job = await db.scalar(stmt)
    if job is None:
        await db.commit()
        return None

    token = str(uuid4())
    expires_at = ref_now + timedelta(seconds=lease_seconds)
    job.status = "running"
    job.attempt_count += 1
    job.lease_owner = worker_id
    job.lease_token = token
    job.lease_expires_at = expires_at
    job.updated_at = ref_now

    await db.commit()
    await db.refresh(job)
    return job


async def renew_lease(
    db: AsyncSession,
    job_id: str,
    lease_token: str,
    *,
    lease_seconds: int = 30,
    now: datetime | None = None,
) -> datetime:
    """Renew an active, unexpired lease; raises StaleLeaseError if expired or fenced."""
    ref_now = _bind_dt(_utcnow(now), db)
    new_expiry = ref_now + timedelta(seconds=lease_seconds)
    res = await db.execute(
        update(IndexJob)
        .where(_active_lease_predicate(job_id, lease_token, ref_now))
        .values(lease_expires_at=new_expiry, updated_at=ref_now)
    )
    if res.rowcount != 1:
        await db.rollback()
        raise StaleLeaseError(f"Lease expired or token rejected on renew for job {job_id}")
    await db.commit()
    return new_expiry


async def advance_cursor(
    db: AsyncSession,
    job_id: str,
    lease_token: str,
    new_cursor_us: int,
    *,
    work_fn: Callable[[AsyncSession], Awaitable[None]] | None = None,
    lease_seconds: int = 30,
    now: datetime | None = None,
) -> None:
    """Commit work and advance cursor_us atomically under active unexpired lease fencing."""
    if new_cursor_us < 0:
        raise ValueError(f"new_cursor_us must be >= 0, got {new_cursor_us}")
    ref_now = _bind_dt(_utcnow(now), db)
    new_expiry = ref_now + timedelta(seconds=lease_seconds)

    if work_fn is not None:
        await work_fn(db)

    res = await db.execute(
        update(IndexJob)
        .where(
            _active_lease_predicate(job_id, lease_token, ref_now),
            IndexJob.cursor_us <= new_cursor_us,
        )
        .values(cursor_us=new_cursor_us, lease_expires_at=new_expiry, updated_at=ref_now)
    )
    if res.rowcount != 1:
        await db.rollback()
        raise StaleLeaseError(f"Lease expired or token rejected on cursor advance for job {job_id}")
    await db.commit()


async def complete_job(
    db: AsyncSession,
    job_id: str,
    lease_token: str,
    *,
    final_cursor_us: int | None = None,
    status: str = "completed",
    error_code: str | None = None,
    error_message: str | None = None,
    now: datetime | None = None,
) -> IndexJob:
    """Mark a running job completed (or completed_partial) under active unexpired lease fencing."""
    if status not in ("completed", "completed_partial"):
        raise ValueError(f"Invalid completion status: {status!r}")
    ref_now = _bind_dt(_utcnow(now), db)
    values: dict = {
        "status": status,
        "lease_owner": None,
        "lease_token": None,
        "lease_expires_at": None,
        "error_code": error_code[:128] if error_code else None,
        "error_message": error_message[:500] if error_message else None,
        "completed_at": ref_now,
        "updated_at": ref_now,
    }
    if final_cursor_us is not None:
        values["cursor_us"] = final_cursor_us

    res = await db.execute(
        update(IndexJob)
        .where(_active_lease_predicate(job_id, lease_token, ref_now))
        .values(**values)
    )
    if res.rowcount != 1:
        await db.rollback()
        raise StaleLeaseError(f"Lease expired or token rejected on complete for job {job_id}")
    await db.commit()
    return await get_job(db, job_id)


async def fail_job(
    db: AsyncSession,
    job_id: str,
    lease_token: str,
    error_code: str,
    error_message: str = "",
    *,
    base_backoff_s: float = 2.0,
    now: datetime | None = None,
) -> IndexJob:
    """Record a bounded retry or terminal failure under active unexpired lease fencing."""
    ref_now = _bind_dt(_utcnow(now), db)
    job = await db.get(IndexJob, job_id)
    if job is None:
        raise JobNotFoundError(f"Index job {job_id} not found")

    exhausted = job.attempt_count >= job.max_attempts
    next_status = "failed" if exhausted else "pending"
    backoff_s = base_backoff_s * (2 ** max(0, job.attempt_count - 1))
    next_available = ref_now if exhausted else ref_now + timedelta(seconds=backoff_s)

    res = await db.execute(
        update(IndexJob)
        .where(_active_lease_predicate(job_id, lease_token, ref_now))
        .values(
            status=next_status,
            available_at=next_available,
            lease_owner=None,
            lease_token=None,
            lease_expires_at=None,
            error_code=error_code[:128],
            error_message=error_message[:500],
            completed_at=ref_now if exhausted else None,
            updated_at=ref_now,
        )
    )
    if res.rowcount != 1:
        await db.rollback()
        raise StaleLeaseError(f"Lease expired or token rejected on fail for job {job_id}")
    await db.commit()
    return await get_job(db, job_id)


async def cancel_job(
    db: AsyncSession,
    job_id: str,
    *,
    now: datetime | None = None,
) -> IndexJob:
    """Idempotently cancel an IndexJob, fencing any active lease holder."""
    ref_now = _bind_dt(_utcnow(now), db)
    job = await get_job(db, job_id)
    if job.status in ("completed", "completed_partial", "cancelled"):
        return job

    await db.execute(
        update(IndexJob)
        .where(IndexJob.id == job_id, IndexJob.status.notin_(["completed", "completed_partial", "cancelled"]))
        .values(
            status="cancelled",
            lease_owner=None,
            lease_token=None,
            lease_expires_at=None,
            completed_at=ref_now,
            updated_at=ref_now,
        )
    )
    await db.commit()
    return await get_job(db, job_id)
