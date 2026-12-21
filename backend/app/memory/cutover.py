"""E.4 / OP.5 index version registry, resumable backfill planner, and atomic cutover/rollback."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.database.models import (
    IndexCutoverAudit,
    IndexJob,
    IndexVersion,
    Recording,
    VideoSource,
)
from backend.app.jobs.repository import enqueue_index_job
from backend.app.media.coverage import query_source_coverage
from backend.app.media.playback import validate_playable_recording
from backend.app.memory.semantic_encoder import EncoderMetadata
from backend.app.memory.vector_store import register_embedding_model


class CutoverError(RuntimeError):
    """Base error for index version registration, readiness, activation, and rollback."""


class StaleCutoverError(CutoverError):
    """Raised when concurrent activation or rollback changes the active version first."""


@dataclass(frozen=True, slots=True)
class PinnedIndexSnapshot:
    """Immutable version snapshot pinned by F.4 search jobs at submission time."""

    index_version: str
    model_key: str
    checkpoint_digest: str
    dimension: int
    preprocess_revision: str
    tokenizer_revision: str
    normalization: str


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


async def register_index_version(
    db: AsyncSession,
    *,
    index_version: str,
    meta: EncoderMetadata,
    sampling_config: dict[str, Any],
    make_active: bool = False,
) -> IndexVersion:
    """Register or verify an immutable IndexVersion tied to exact encoder and sampling provenance."""
    if not index_version or not index_version.strip():
        raise ValueError("index_version must be non-empty")

    await register_embedding_model(db, meta, active=make_active)

    existing = await db.get(IndexVersion, index_version)
    if existing is not None:
        for field, val in (
            ("model_key", meta.model_key),
            ("checkpoint_digest", meta.checkpoint_digest),
            ("dimension", meta.dimension),
            ("preprocess_revision", meta.preprocess_revision),
            ("tokenizer_revision", meta.tokenizer_revision),
            ("normalization", meta.normalization),
            ("sampling_config_json", sampling_config),
        ):
            if getattr(existing, field) != val:
                raise CutoverError(
                    f"IndexVersion {index_version!r} conflict on {field}: {getattr(existing, field)!r} != {val!r}"
                )
        return existing

    status = "candidate"
    activated_at = None
    if make_active:
        cur_active = await db.scalar(select(IndexVersion).where(IndexVersion.status == "active").limit(1))
        if cur_active is not None and cur_active.index_version != index_version:
            raise CutoverError(
                f"Cannot register {index_version!r} as active while {cur_active.index_version!r} is active; "
                "use activate_index_version() for cutover."
            )
        status = "active"
        activated_at = _bind_dt(_utcnow(), db)

    row = IndexVersion(
        index_version=index_version,
        model_key=meta.model_key,
        checkpoint_digest=meta.checkpoint_digest,
        dimension=meta.dimension,
        preprocess_revision=meta.preprocess_revision,
        tokenizer_revision=meta.tokenizer_revision,
        normalization=meta.normalization,
        sampling_config_json=sampling_config,
        status=status,
        activated_at=activated_at,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def pin_active_index_version(db: AsyncSession) -> PinnedIndexSnapshot:
    """Resolve and pin the single active IndexVersion for consistent search reads."""
    row = await db.scalar(select(IndexVersion).where(IndexVersion.status == "active").limit(1))
    if row is None:
        raise CutoverError("No active IndexVersion is configured")
    return PinnedIndexSnapshot(
        index_version=row.index_version,
        model_key=row.model_key,
        checkpoint_digest=row.checkpoint_digest,
        dimension=row.dimension,
        preprocess_revision=row.preprocess_revision,
        tokenizer_revision=row.tokenizer_revision,
        normalization=row.normalization,
    )


async def plan_or_run_backfill(
    db: AsyncSession,
    *,
    index_version: str,
    source_ids: Sequence[str] | None = None,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
    recordings_dir: Path | None = None,
    dry_run: bool = True,
    max_attempts: int = 3,
) -> dict[str, Any]:
    """Select approved finalized recordings for backfill and optionally enqueue idempotent B.5 jobs."""
    stmt = select(Recording).order_by(Recording.capture_start.asc(), Recording.id.asc())
    if source_ids:
        stmt = stmt.where(Recording.source_id.in_(list(source_ids)))
    if start_utc is not None:
        stmt = stmt.where(Recording.capture_end > _bind_dt(start_utc, db))
    if end_utc is not None:
        stmt = stmt.where(Recording.capture_start < _bind_dt(end_utc, db))

    recordings = (await db.execute(stmt)).scalars().all()
    selected: list[dict[str, Any]] = []
    already_indexed: list[dict[str, Any]] = []
    completed_partial: list[dict[str, Any]] = []
    missing_media: list[dict[str, Any]] = []
    unavailable: list[dict[str, Any]] = []
    enqueued_job_ids: list[str] = []

    for rec in recordings:
        if rec.status != "ready" or rec.capture_end is None or rec.duration_us <= 0:
            unavailable.append({"recording_id": rec.id, "source_id": rec.source_id, "status": rec.status})
            continue
        try:
            validate_playable_recording(rec, recordings_dir=recordings_dir)
        except HTTPException as exc:
            if exc.status_code == 404:
                missing_media.append(
                    {"recording_id": rec.id, "source_id": rec.source_id, "reason": str(exc.detail)}
                )
            else:
                unavailable.append(
                    {
                        "recording_id": rec.id,
                        "source_id": rec.source_id,
                        "status": rec.status,
                        "reason": str(exc.detail),
                    }
                )
            continue
        except (FileNotFoundError, ValueError) as exc:
            missing_media.append(
                {"recording_id": rec.id, "source_id": rec.source_id, "reason": str(exc)}
            )
            continue

        existing_job = await db.scalar(
            select(IndexJob).where(
                IndexJob.recording_id == rec.id,
                IndexJob.pipeline_version == index_version,
            )
        )
        if existing_job is not None:
            if existing_job.status == "completed":
                already_indexed.append({"recording_id": rec.id, "job_id": existing_job.id})
                continue
            if existing_job.status == "completed_partial":
                completed_partial.append(
                    {
                        "recording_id": rec.id,
                        "job_id": existing_job.id,
                        "error_code": existing_job.error_code,
                        "error_message": existing_job.error_message,
                    }
                )
                continue

        selected.append({"recording_id": rec.id, "source_id": rec.source_id, "duration_us": rec.duration_us})
        if not dry_run:
            job = await enqueue_index_job(
                db,
                rec.id,
                pipeline_version=index_version,
                max_attempts=max_attempts,
            )
            enqueued_job_ids.append(job.id)

    return {
        "index_version": index_version,
        "dry_run": dry_run,
        "total_scanned": len(recordings),
        "selected": selected,
        "already_indexed": already_indexed,
        "completed_partial": completed_partial,
        "missing_media": missing_media,
        "unavailable": unavailable,
        "enqueued_job_ids": enqueued_job_ids,
    }


async def check_candidate_readiness(
    db: AsyncSession,
    *,
    index_version: str,
    source_ids: Sequence[str] | None = None,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
) -> dict[str, Any]:
    """Verify candidate version has complete coverage and zero partial/failed jobs in scope."""
    ver = await db.get(IndexVersion, index_version)
    if ver is None:
        return {"ready": False, "reasons": [f"Unknown IndexVersion {index_version!r}"], "coverage_by_source": {}}
    if ver.status == "retired":
        return {"ready": False, "reasons": [f"IndexVersion {index_version!r} is retired"], "coverage_by_source": {}}

    reasons: list[str] = []
    job_stmt = select(IndexJob).where(IndexJob.pipeline_version == index_version)
    if source_ids:
        job_stmt = job_stmt.where(IndexJob.source_id.in_(list(source_ids)))
    jobs = (await db.execute(job_stmt)).scalars().all()

    completed_jobs = [j for j in jobs if j.status == "completed"]
    partial_jobs = [j for j in jobs if j.status == "completed_partial"]
    unfinished_jobs = [j for j in jobs if j.status in ("pending", "running", "failed")]

    if not completed_jobs:
        reasons.append(f"No completed IndexJob rows found for {index_version!r}")
    for pj in partial_jobs:
        reasons.append(
            f"Incomplete completed_partial job {pj.id} (recording={pj.recording_id}): {pj.error_message or pj.error_code}"
        )
    for uj in unfinished_jobs:
        reasons.append(f"Unfinished job {uj.id} in status={uj.status!r} (recording={uj.recording_id})")

    target_sources = list(source_ids) if source_ids else list((await db.execute(select(VideoSource.id))).scalars().all())
    coverage_by_source: dict[str, Any] = {}
    for sid in target_sources:
        rec_bounds = (
            await db.execute(
                select(Recording.capture_start, Recording.capture_end).where(
                    Recording.source_id == sid,
                    Recording.status == "ready",
                    Recording.capture_end.is_not(None),
                    Recording.duration_us > 0,
                )
            )
        ).all()
        if not rec_bounds:
            continue
        win_start = start_utc or min(r[0] for r in rec_bounds)
        win_end = end_utc or max(r[1] for r in rec_bounds)
        cov = await query_source_coverage(db, sid, win_start, win_end, index_version=index_version)
        coverage_by_source[sid] = cov
        if cov["gaps"]:
            reasons.append(f"Source {sid} has {len(cov['gaps'])} coverage gap(s) for {index_version!r}")
        if cov["indexed_seconds"] < cov["recorded_seconds"]:
            reasons.append(
                f"Source {sid} indexed_seconds ({cov['indexed_seconds']}) < recorded_seconds ({cov['recorded_seconds']})"
            )

    return {
        "index_version": index_version,
        "ready": len(reasons) == 0,
        "reasons": reasons,
        "completed_jobs": len(completed_jobs),
        "partial_jobs": [
            {"job_id": j.id, "recording_id": j.recording_id, "error_code": j.error_code, "error_message": j.error_message}
            for j in partial_jobs
        ],
        "coverage_by_source": coverage_by_source,
    }


async def activate_index_version(
    db: AsyncSession,
    *,
    target_version: str,
    expected_active_version: str | None = None,
    reason: str = "",
) -> IndexVersion:
    """Atomically promote a globally ready candidate IndexVersion to active, preserving the prior version.

    Global activation always validates readiness across the full archive corpus (every VideoSource
    with ready, positive-duration recordings and all IndexJob rows for target_version). Narrowing
    filters (source_ids, start_utc, end_utc) are intentionally not accepted here.
    """
    readiness = await check_candidate_readiness(db, index_version=target_version)
    if not readiness["ready"]:
        raise CutoverError("Candidate not ready for activation: " + "; ".join(readiness["reasons"]))

    stmt = select(IndexVersion).order_by(IndexVersion.index_version.asc())
    if _dialect_name(db) == "postgresql":
        stmt = stmt.with_for_update()
    versions = (await db.execute(stmt)).scalars().all()
    by_key = {v.index_version: v for v in versions}

    target = by_key.get(target_version)
    if target is None:
        raise CutoverError(f"Unknown IndexVersion {target_version!r}")

    cur_active = next((v for v in versions if v.status == "active"), None)
    cur_active_key = cur_active.index_version if cur_active is not None else None
    if expected_active_version is not None and cur_active_key != expected_active_version:
        await db.rollback()
        raise StaleCutoverError(
            f"Expected active version {expected_active_version!r}, found {cur_active_key!r}"
        )
    if cur_active_key == target_version:
        return target

    now = _bind_dt(_utcnow(), db)
    if cur_active is not None:
        cur_active.status = "previous"
        await db.flush()
    target.status = "active"
    target.previous_version = cur_active_key
    target.activated_at = now

    db.add(
        IndexCutoverAudit(
            action="activate",
            from_version=cur_active_key,
            to_version=target_version,
            reason=reason[:256],
            checks_json={
                "completed_jobs": readiness["completed_jobs"],
                "sources_checked": list(readiness["coverage_by_source"].keys()),
            },
        )
    )
    await db.commit()
    await db.refresh(target)
    return target


async def rollback_index_version(
    db: AsyncSession,
    *,
    expected_active_version: str | None = None,
    reason: str = "",
) -> IndexVersion:
    """Atomically roll back the active IndexVersion to its preserved previous_version."""
    stmt = select(IndexVersion).order_by(IndexVersion.index_version.asc())
    if _dialect_name(db) == "postgresql":
        stmt = stmt.with_for_update()
    versions = (await db.execute(stmt)).scalars().all()
    by_key = {v.index_version: v for v in versions}

    cur_active = next((v for v in versions if v.status == "active"), None)
    if cur_active is None:
        await db.rollback()
        raise CutoverError("No active IndexVersion to roll back")
    if expected_active_version is not None and cur_active.index_version != expected_active_version:
        await db.rollback()
        raise StaleCutoverError(
            f"Expected active version {expected_active_version!r}, found {cur_active.index_version!r}"
        )
    if not cur_active.previous_version or cur_active.previous_version not in by_key:
        await db.rollback()
        raise CutoverError(f"Active version {cur_active.index_version!r} has no preserved previous_version")

    prev = by_key[cur_active.previous_version]
    now = _bind_dt(_utcnow(), db)
    from_key = cur_active.index_version
    cur_active.status = "candidate"
    cur_active.rolled_back_at = now
    await db.flush()
    prev.status = "active"
    prev.activated_at = now

    db.add(
        IndexCutoverAudit(
            action="rollback",
            from_version=from_key,
            to_version=prev.index_version,
            reason=reason[:256],
            checks_json={"restored_model_key": prev.model_key, "restored_digest": prev.checkpoint_digest},
        )
    )
    await db.commit()
    await db.refresh(prev)
    return prev


def snapshot_to_dict(snap: PinnedIndexSnapshot) -> dict[str, Any]:
    """Serialize a PinnedIndexSnapshot for search job persistence."""
    return asdict(snap)
